"""Semantic cache backed by Redis with cosine-similarity lookup.

Architecture
------------
``SemanticCache`` stores (embedding, value) pairs in Redis.  On a GET, it
scans all stored embeddings, computes cosine similarity with the incoming
query, and returns the best match above ``threshold``.

``OpenAISemanticCache`` is the concrete implementation that uses
``EmbeddingService`` to generate vectors.  If the OpenAI circuit breaker is
OPEN, embedding calls raise ``CircuitBreakerError``; the cache falls back
gracefully (miss) rather than propagating the error.

Key schema (Redis)
------------------
``semantic_cache:<sha256>``   → JSON-encoded cached value  (TTL)
``semantic_emb:<sha256>``     → JSON-encoded embedding vector  (TTL)

Both keys share the same TTL so they expire together.

SECURITY A03: all JSON parsed from Redis is validated before use.
"""
import hashlib
import json
import logging
from typing import Any

import redis.asyncio as redis

from src.core.config import get_settings
from src.core.circuit_breaker import CircuitBreakerError

settings = get_settings()
logger = logging.getLogger("monai.cache.semantic")


class SemanticCache:
    """Abstract semantic cache – subclass must implement ``_get_embedding``."""

    def __init__(
        self,
        redis_url: str | None = None,
        ttl: int = 3600,
        threshold: float = 0.85,
    ) -> None:
        self.redis = redis.from_url(
            redis_url or settings.redis_url,
            decode_responses=True,
            max_connections=settings.redis_max_connections,
        )
        self.ttl = ttl
        self.threshold = threshold
        self._index_prefix = "semantic_cache:"
        self._embedding_prefix = "semantic_emb:"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def get(self, query: str) -> Any | None:
        """Return the cached value for *query* if a similar one exists.

        Returns ``None`` on cache miss or if embedding is unavailable.
        """
        query_emb = await self._get_embedding_safe(query)
        if query_emb is None:
            return None  # graceful degradation: no embedding → cache miss

        cursor = 0
        best_score = 0.0
        best_value: Any = None

        while True:
            cursor, keys = await self.redis.scan(
                cursor, match=f"{self._embedding_prefix}*", count=100
            )
            for key in keys:
                stored_emb_json = await self.redis.get(key)
                if not stored_emb_json:
                    continue
                stored_emb = self._safe_json_loads(stored_emb_json, key)
                if not isinstance(stored_emb, list):
                    continue
                score = _cosine_similarity(query_emb, stored_emb)
                if score >= self.threshold and score > best_score:
                    cache_key = key.replace(self._embedding_prefix, self._index_prefix, 1)
                    cached_value = await self.redis.get(cache_key)
                    if cached_value:
                        parsed = self._safe_json_loads(cached_value, cache_key)
                        if parsed is not None:
                            best_score = score
                            best_value = parsed
            if cursor == 0:
                break

        if best_value is not None:
            logger.debug("Semantic cache hit (score=%.3f)", best_score)
        return best_value

    async def set(self, query: str, value: Any, embedding: list[float] | None = None) -> None:
        """Store *value* in the semantic cache keyed by *query*'s embedding."""
        if embedding is None:
            embedding = await self._get_embedding_safe(query)
        if embedding is None:
            logger.warning("Semantic cache SET skipped – embedding unavailable")
            return  # graceful degradation: skip caching, don't crash

        key_hash = self._hash_key(query)
        index_key = f"{self._index_prefix}{key_hash}"
        emb_key = f"{self._embedding_prefix}{key_hash}"

        pipe = self.redis.pipeline()
        pipe.set(index_key, json.dumps(value), ex=self.ttl)
        pipe.set(emb_key, json.dumps(embedding), ex=self.ttl)
        await pipe.execute()

    async def clear(self) -> None:
        """Delete all semantic cache entries from Redis."""
        cursor = 0
        while True:
            cursor, index_keys = await self.redis.scan(
                cursor, match=f"{self._index_prefix}*", count=100
            )
            if index_keys:
                await self.redis.delete(*index_keys)
            cursor, emb_keys = await self.redis.scan(
                cursor, match=f"{self._embedding_prefix}*", count=100
            )
            if emb_keys:
                await self.redis.delete(*emb_keys)
            if cursor == 0:
                break
        logger.info("Semantic cache cleared")

    async def close(self) -> None:
        await self.redis.aclose()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _get_embedding(self, text: str) -> list[float]:
        """Must be overridden by subclasses."""
        raise NotImplementedError("Embedding provider must be implemented")

    async def _get_embedding_safe(self, text: str) -> list[float] | None:
        """Call ``_get_embedding`` with graceful fallback on circuit-breaker open."""
        try:
            return await self._get_embedding(text)
        except CircuitBreakerError:
            logger.warning("Semantic cache: embedding skipped (circuit breaker OPEN)")
            return None
        except Exception as exc:
            logger.warning("Semantic cache: embedding failed (%s), treating as miss", exc)
            return None

    @staticmethod
    def _hash_key(query: str) -> str:
        return hashlib.sha256(query.encode()).hexdigest()

    @staticmethod
    def _safe_json_loads(data: str, source: str) -> Any | None:
        # SECURITY A03: validate JSON from external store (Redis) before use
        try:
            return json.loads(data)
        except (json.JSONDecodeError, ValueError):
            logger.warning("Invalid JSON from %s, discarding", source)  # SECURITY A09
            return None


# ---------------------------------------------------------------------------
# Concrete implementation with OpenAI embeddings
# ---------------------------------------------------------------------------

class OpenAISemanticCache(SemanticCache):
    """Semantic cache that uses ``EmbeddingService`` to vectorise queries.

    Import is deferred to avoid circular imports between cache ↔ services.
    """

    async def _get_embedding(self, text: str) -> list[float]:
        # Deferred import: services → config (no cycle), but openai_service
        # imports circuit_breaker which imports config – all fine.
        from src.api.services.openai_service import EmbeddingService  # noqa: PLC0415

        return await EmbeddingService().embed(text)


# ---------------------------------------------------------------------------
# Pure-Python cosine similarity (no numpy dependency)
# ---------------------------------------------------------------------------

def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
