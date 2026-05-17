"""OpenAI service layer.

All OpenAI API calls are isolated here. No other module imports httpx/openai
directly. Each external call:
  - goes through the dedicated ``openai`` CircuitBreaker
  - opens an OTLP span using the OpenTelemetry GenAI semantic conventions
  - has an explicit timeout (``openai_timeout_seconds``)

Architecture decisions
----------------------
* **ChatService** handles chat completions (blocking + SSE streaming).
* **EmbeddingService** handles text-embedding calls (used by SemanticCache).
* Both share the *same* circuit breaker instance so a cascade failure on
  the OpenAI endpoint trips the breaker once for the whole service.
* Streaming uses an ``AsyncGenerator[str, None]`` → the router can forward
  chunks via ``StreamingResponse`` without buffering the whole reply.
"""
import json
import logging
from collections.abc import AsyncGenerator
from typing import Any

import httpx
from opentelemetry import trace

from src.core.circuit_breaker import CircuitBreaker, CircuitBreakerError
from src.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("monai.services.openai")
tracer = trace.get_tracer("monai.openai")

# One shared breaker for the entire OpenAI API surface.
# failure_threshold=5  → trips after 5 consecutive errors
# recovery_timeout=60s → waits 1 min before HALF_OPEN probe
_openai_cb = CircuitBreaker(
    name="openai",
    failure_threshold=5,
    recovery_timeout=60,
    success_threshold=2,
)


def _headers() -> dict[str, str]:
    """Build request headers.

    SECURITY A02: the API key is read from settings at call time (not module
    load time) so hot-reloading secrets is possible without restarting.
    """
    return {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }


def _client() -> httpx.AsyncClient:
    """Return a fresh async client with the configured timeout."""
    return httpx.AsyncClient(
        base_url=settings.openai_base_url,
        timeout=settings.openai_timeout_seconds,
    )


# ---------------------------------------------------------------------------
# Chat Completion
# ---------------------------------------------------------------------------

class ChatService:
    """Handles OpenAI Chat Completions (blocking and streaming)."""

    async def complete(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        """Non-streaming chat completion.

        Returns the full OpenAI response dict.
        Raises ``CircuitBreakerError`` when the breaker is OPEN.
        Raises ``httpx.HTTPStatusError`` on 4xx/5xx from the API.
        """
        payload = self._build_payload(messages, model, max_tokens, temperature, stream=False)

        with tracer.start_as_current_span("llm.chat") as span:
            # gen_ai.* attributes follow the OTel Semantic Conventions for GenAI (1.26+)
            span.set_attribute("gen_ai.system", "openai")
            span.set_attribute("gen_ai.request.model", payload["model"])
            span.set_attribute("gen_ai.request.max_tokens", payload.get("max_tokens", 0))
            span.set_attribute("gen_ai.request.temperature", payload.get("temperature", 0.0))
            span.set_attribute("gen_ai.operation.name", "chat")

            async def _call() -> dict[str, Any]:
                async with _client() as client:
                    resp = await client.post(
                        "/chat/completions",
                        headers=_headers(),
                        json=payload,
                    )
                    resp.raise_for_status()
                    return resp.json()

            try:
                data: dict[str, Any] = await _openai_cb.call(_call)
            except CircuitBreakerError:
                span.set_attribute("gen_ai.error", "circuit_breaker_open")
                logger.warning("OpenAI circuit breaker OPEN – chat completion rejected")
                raise
            except httpx.HTTPStatusError as exc:
                span.set_attribute("gen_ai.error", f"http_{exc.response.status_code}")
                logger.error(  # SECURITY A09: no request body in log
                    "OpenAI HTTP error %s on chat completion", exc.response.status_code
                )
                raise
            except httpx.TimeoutException:
                span.set_attribute("gen_ai.error", "timeout")
                logger.warning("OpenAI chat completion timed out after %.1fs", settings.openai_timeout_seconds)
                raise

            usage = data.get("usage", {})
            span.set_attribute("gen_ai.usage.input_tokens", usage.get("prompt_tokens", 0))
            span.set_attribute("gen_ai.usage.output_tokens", usage.get("completion_tokens", 0))
            logger.debug(
                "OpenAI chat complete – model=%s tokens_in=%d tokens_out=%d",
                payload["model"],
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
            )
            return data

    async def stream(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncGenerator[str, None]:
        """Streaming chat completion → yields raw SSE text chunks.

        The circuit breaker wraps the *connection* step only; once the stream
        starts the breaker is no longer in play (correct behaviour: a healthy
        connection that starts streaming should not be killed mid-way).
        """
        payload = self._build_payload(messages, model, max_tokens, temperature, stream=True)

        with tracer.start_as_current_span("llm.chat.stream") as span:
            span.set_attribute("gen_ai.system", "openai")
            span.set_attribute("gen_ai.request.model", payload["model"])
            span.set_attribute("gen_ai.operation.name", "chat.stream")

            try:
                async with _client() as client:
                    async with client.stream(
                        "POST",
                        "/chat/completions",
                        headers=_headers(),
                        json=payload,
                    ) as response:
                        response.raise_for_status()
                        span.set_attribute("gen_ai.stream.started", True)
                        chunk_count = 0
                        async for line in response.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            raw = line[len("data: "):]
                            if raw.strip() == "[DONE]":
                                break
                            try:
                                chunk = json.loads(raw)
                                delta = chunk["choices"][0].get("delta", {})
                                content = delta.get("content", "")
                                if content:
                                    chunk_count += 1
                                    yield content
                            except (json.JSONDecodeError, KeyError, IndexError):
                                # Malformed SSE chunk – skip silently
                                continue
                        span.set_attribute("gen_ai.stream.chunks_yielded", chunk_count)
            except CircuitBreakerError:
                span.set_attribute("gen_ai.error", "circuit_breaker_open")
                raise
            except httpx.HTTPStatusError as exc:
                span.set_attribute("gen_ai.error", f"http_{exc.response.status_code}")
                raise
            except httpx.TimeoutException:
                span.set_attribute("gen_ai.error", "timeout")
                raise

    @staticmethod
    def _build_payload(
        messages: list[dict[str, str]],
        model: str | None,
        max_tokens: int | None,
        temperature: float | None,
        stream: bool,
    ) -> dict[str, Any]:
        return {
            "model": model or settings.openai_chat_model,
            "messages": messages,
            "max_tokens": max_tokens or settings.openai_max_tokens,
            "temperature": temperature if temperature is not None else settings.openai_temperature,
            "stream": stream,
        }


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

class EmbeddingService:
    """Handles OpenAI Embeddings API calls (used by SemanticCache)."""

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        """Return the embedding vector for *text*.

        Raises ``CircuitBreakerError`` when the breaker is OPEN.
        """
        effective_model = model or settings.openai_embedding_model

        with tracer.start_as_current_span("llm.embed") as span:
            span.set_attribute("gen_ai.system", "openai")
            span.set_attribute("gen_ai.request.model", effective_model)
            span.set_attribute("gen_ai.operation.name", "embed")
            # SECURITY A09: never log the input text (may contain PII)
            span.set_attribute("gen_ai.request.input_chars", len(text))

            async def _call() -> list[float]:
                async with _client() as client:
                    resp = await client.post(
                        "/embeddings",
                        headers=_headers(),
                        json={"model": effective_model, "input": text},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    return data["data"][0]["embedding"]

            try:
                vector: list[float] = await _openai_cb.call(_call)
            except CircuitBreakerError:
                span.set_attribute("gen_ai.error", "circuit_breaker_open")
                logger.warning("OpenAI circuit breaker OPEN – embedding rejected")
                raise
            except httpx.HTTPStatusError as exc:
                span.set_attribute("gen_ai.error", f"http_{exc.response.status_code}")
                logger.error("OpenAI HTTP error %s on embed", exc.response.status_code)
                raise
            except httpx.TimeoutException:
                span.set_attribute("gen_ai.error", "timeout")
                raise

            span.set_attribute("gen_ai.response.embedding_dim", len(vector))
            return vector

    async def embed_batch(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        """Embed multiple texts in a single API call (more efficient than N calls)."""
        effective_model = model or settings.openai_embedding_model

        with tracer.start_as_current_span("llm.embed.batch") as span:
            span.set_attribute("gen_ai.system", "openai")
            span.set_attribute("gen_ai.request.model", effective_model)
            span.set_attribute("gen_ai.operation.name", "embed.batch")
            span.set_attribute("gen_ai.request.batch_size", len(texts))

            async def _call() -> list[list[float]]:
                async with _client() as client:
                    resp = await client.post(
                        "/embeddings",
                        headers=_headers(),
                        json={"model": effective_model, "input": texts},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    # Sort by index to preserve input order
                    return [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]

            try:
                vectors: list[list[float]] = await _openai_cb.call(_call)
            except (CircuitBreakerError, httpx.HTTPStatusError, httpx.TimeoutException):
                span.set_attribute("gen_ai.error", "batch_failed")
                raise

            span.set_attribute("gen_ai.response.batch_size", len(vectors))
            return vectors
