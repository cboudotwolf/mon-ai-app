"""Unit tests for src/cache/semantic.py

Tests cover:
- _cosine_similarity (pure function)
- SemanticCache.get: cache hit above threshold, miss below threshold
- SemanticCache.set: pipeline called with correct keys/TTL
- SemanticCache.clear: all prefixed keys deleted
- Graceful degradation when embedding raises CircuitBreakerError
"""
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch, call

from src.cache.semantic import SemanticCache, OpenAISemanticCache, _cosine_similarity
from src.core.circuit_breaker import CircuitBreakerError


# ---------------------------------------------------------------------------
# Pure function: _cosine_similarity
# ---------------------------------------------------------------------------

def test_cosine_similarity_identical_vectors():
    v = [1.0, 0.0, 0.0]
    assert _cosine_similarity(v, v) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors():
    assert _cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_similarity_opposite_vectors():
    assert _cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)


def test_cosine_similarity_zero_vector_returns_zero():
    assert _cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_cosine_similarity_empty_returns_zero():
    assert _cosine_similarity([], []) == 0.0


def test_cosine_similarity_mismatched_length_returns_zero():
    assert _cosine_similarity([1.0, 2.0], [1.0]) == 0.0


def test_cosine_similarity_high_dimensional():
    a = [0.1] * 1536  # typical OpenAI embedding dimension
    b = [0.1] * 1536
    assert _cosine_similarity(a, b) == pytest.approx(1.0, abs=1e-6)


# ---------------------------------------------------------------------------
# SemanticCache concrete subclass for testing
# ---------------------------------------------------------------------------

class FakeSemanticCache(SemanticCache):
    """Subclass that allows injecting a fixed embedding."""

    def __init__(self, embedding: list[float], **kwargs):
        super().__init__(**kwargs)
        self._fixed_embedding = embedding

    async def _get_embedding(self, text: str) -> list[float]:
        return self._fixed_embedding


def make_cache(embedding: list[float], redis_mock: AsyncMock) -> FakeSemanticCache:
    cache = FakeSemanticCache.__new__(FakeSemanticCache)
    cache._fixed_embedding = embedding
    cache.ttl = 3600
    cache.threshold = 0.85
    cache._index_prefix = "semantic_cache:"
    cache._embedding_prefix = "semantic_emb:"
    cache.redis = redis_mock
    return cache


# ---------------------------------------------------------------------------
# SemanticCache.get
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_cache_hit_above_threshold():
    """When stored embedding is identical to query embedding, returns value."""
    embedding = [1.0, 0.0, 0.0]
    stored_value = {"answer": "42"}

    redis_mock = AsyncMock()
    # SCAN returns one key then stops (cursor=0)
    redis_mock.scan.side_effect = [
        (0, ["semantic_emb:abc123"]),
    ]
    redis_mock.get.side_effect = [
        json.dumps(embedding),          # get the stored embedding
        json.dumps(stored_value),       # get the stored value
    ]

    cache = make_cache(embedding, redis_mock)
    result = await cache.get("test query")

    assert result == stored_value


@pytest.mark.asyncio
async def test_get_cache_miss_below_threshold():
    """When cosine similarity is below threshold, returns None."""
    query_embedding = [1.0, 0.0, 0.0]
    stored_embedding = [0.0, 1.0, 0.0]  # orthogonal → similarity = 0.0

    redis_mock = AsyncMock()
    redis_mock.scan.side_effect = [
        (0, ["semantic_emb:xyz"]),
    ]
    redis_mock.get.return_value = json.dumps(stored_embedding)

    cache = make_cache(query_embedding, redis_mock)
    result = await cache.get("test query")

    assert result is None


@pytest.mark.asyncio
async def test_get_skips_invalid_json():
    """Malformed JSON from Redis is discarded and does not crash."""
    redis_mock = AsyncMock()
    redis_mock.scan.side_effect = [(0, ["semantic_emb:bad"])]
    redis_mock.get.return_value = "NOT_VALID_JSON{{{"

    cache = make_cache([1.0, 0.0], redis_mock)
    result = await cache.get("test query")

    assert result is None


@pytest.mark.asyncio
async def test_get_skips_non_list_embedding():
    """An embedding stored as a dict (wrong type) is silently skipped."""
    redis_mock = AsyncMock()
    redis_mock.scan.side_effect = [(0, ["semantic_emb:bad"])]
    redis_mock.get.return_value = json.dumps({"oops": "not a list"})

    cache = make_cache([1.0, 0.0], redis_mock)
    result = await cache.get("test query")

    assert result is None


@pytest.mark.asyncio
async def test_get_handles_empty_key_list():
    """An empty scan result returns None without errors."""
    redis_mock = AsyncMock()
    redis_mock.scan.side_effect = [(0, [])]

    cache = make_cache([1.0, 0.0], redis_mock)
    result = await cache.get("test query")

    assert result is None


# ---------------------------------------------------------------------------
# SemanticCache.set
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_set_writes_two_keys_via_pipeline():
    """set() should write the value and the embedding via a Redis pipeline."""
    embedding = [0.1, 0.2, 0.3]
    value = {"result": "hello"}

    pipeline_mock = MagicMock()
    pipeline_mock.execute = AsyncMock()
    redis_mock = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipeline_mock)

    cache = make_cache(embedding, redis_mock)
    await cache.set("my query", value)

    # Verify pipeline.set was called twice
    assert pipeline_mock.set.call_count == 2
    
    # Check the first call was for the index key
    args, kwargs = pipeline_mock.set.call_args_list[0]
    assert args[0].startswith("semantic_cache:")
    assert args[1] == json.dumps(value)
    assert kwargs["ex"] == 3600

    pipeline_mock.execute.assert_called_once()


@pytest.mark.asyncio
async def test_set_uses_provided_embedding():
    """If embedding is provided, _get_embedding should NOT be called."""
    provided_embedding = [0.9, 0.1]

    pipeline_mock = MagicMock()
    pipeline_mock.execute = AsyncMock()
    redis_mock = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipeline_mock)

    was_called = False

    class TrackingCache(SemanticCache):
        async def _get_embedding(self, text: str) -> list[float]:
            nonlocal was_called
            was_called = True
            return [0.0, 0.0]

    cache = TrackingCache.__new__(TrackingCache)
    cache.ttl = 3600
    cache.threshold = 0.85
    cache._index_prefix = "semantic_cache:"
    cache._embedding_prefix = "semantic_emb:"
    cache.redis = redis_mock

    await cache.set("my query", {"x": 1}, embedding=provided_embedding)

    assert not was_called, "_get_embedding should not be called when embedding is provided"
    pipeline_mock.execute.assert_called_once()


# ---------------------------------------------------------------------------
# Graceful degradation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_returns_none_when_embedding_circuit_breaker_open():
    """If _get_embedding raises CircuitBreakerError, get() returns None gracefully."""
    redis_mock = AsyncMock()
    cache = make_cache([1.0], redis_mock)

    with patch.object(cache, "_get_embedding", side_effect=CircuitBreakerError("OPEN")):
        result = await cache.get("query")

    assert result is None
    redis_mock.scan.assert_not_called()  # should short-circuit before scanning


@pytest.mark.asyncio
async def test_set_skips_when_embedding_circuit_breaker_open():
    """If _get_embedding raises CircuitBreakerError, set() skips silently."""
    pipeline_mock = MagicMock()
    pipeline_mock.execute = AsyncMock()
    redis_mock = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipeline_mock)

    cache = make_cache([1.0], redis_mock)

    with patch.object(cache, "_get_embedding", side_effect=CircuitBreakerError("OPEN")):
        await cache.set("query", {"data": 123})

    pipeline_mock.execute.assert_not_called()  # nothing written to Redis


# ---------------------------------------------------------------------------
# SemanticCache.clear
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_clear_deletes_all_prefixed_keys():
    """clear() must delete both index and embedding keys."""
    redis_mock = AsyncMock()
    redis_mock.scan.side_effect = [
        (0, ["semantic_cache:aaa", "semantic_cache:bbb"]),  # index scan
        (0, ["semantic_emb:aaa", "semantic_emb:bbb"]),      # emb scan
    ]

    cache = make_cache([1.0], redis_mock)
    await cache.clear()

    redis_mock.delete.assert_any_call("semantic_cache:aaa", "semantic_cache:bbb")
    redis_mock.delete.assert_any_call("semantic_emb:aaa", "semantic_emb:bbb")


# ---------------------------------------------------------------------------
# OpenAISemanticCache
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_openai_semantic_cache_calls_embedding_service():
    """_get_embedding on OpenAISemanticCache should delegate to EmbeddingService."""
    expected_vector = [0.1, 0.2, 0.3]

    with patch(
        "src.api.services.openai_service.EmbeddingService",
        autospec=True,
    ) as MockEmbeddingService:
        instance = MockEmbeddingService.return_value
        instance.embed = AsyncMock(return_value=expected_vector)

        cache = OpenAISemanticCache.__new__(OpenAISemanticCache)
        result = await cache._get_embedding("hello world")

    assert result == expected_vector
