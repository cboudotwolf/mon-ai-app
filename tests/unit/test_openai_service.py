"""Unit tests for src/api/services/openai_service.py

Uses ``respx`` to mock httpx calls – no real OpenAI API calls are made.
The circuit breaker is reset between tests via the ``reset_cb`` fixture.
"""
import json
import pytest
import respx
import httpx

from src.api.services.openai_service import (
    ChatService,
    EmbeddingService,
    _openai_cb,
)
from src.core.circuit_breaker import CircuitBreakerError, CircuitState


@pytest.fixture(autouse=True)
def reset_cb():
    """Reset the shared circuit breaker before every test."""
    _openai_cb.reset()
    yield
    _openai_cb.reset()


# ---------------------------------------------------------------------------
# ChatService.complete
# ---------------------------------------------------------------------------

CHAT_RESPONSE = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "model": "gpt-4o-mini",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Hello, world!"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
}


@pytest.mark.asyncio
@respx.mock
async def test_chat_complete_success():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=CHAT_RESPONSE)
    )
    service = ChatService()
    result = await service.complete(messages=[{"role": "user", "content": "Hi"}])
    assert result["choices"][0]["message"]["content"] == "Hello, world!"
    assert result["usage"]["total_tokens"] == 15


@pytest.mark.asyncio
@respx.mock
async def test_chat_complete_http_error_increments_cb():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(500, json={"error": "Internal Server Error"})
    )
    service = ChatService()
    with pytest.raises(httpx.HTTPStatusError):
        await service.complete(messages=[{"role": "user", "content": "Hi"}])
    assert _openai_cb._failure_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_chat_complete_trips_circuit_breaker():
    """After failure_threshold consecutive failures, breaker should OPEN."""
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(500, json={"error": "Server error"})
    )
    service = ChatService()
    for _ in range(_openai_cb.failure_threshold):
        with pytest.raises(Exception):
            await service.complete(messages=[{"role": "user", "content": "Hi"}])

    assert _openai_cb.state == CircuitState.OPEN


@pytest.mark.asyncio
async def test_chat_complete_raises_when_cb_open():
    """When the CB is OPEN, calls should be rejected immediately."""
    # Force the CB open by directly setting state (unit test isolation)
    _openai_cb._state = CircuitState.OPEN
    _openai_cb._last_failure_time = 1e15  # far future → won't auto-recover

    service = ChatService()
    with pytest.raises(CircuitBreakerError):
        await service.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
@respx.mock
async def test_chat_complete_success_resets_failure_count():
    """A successful call in CLOSED state should reset the failure count."""
    _openai_cb._failure_count = 2  # some prior failures
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=CHAT_RESPONSE)
    )
    service = ChatService()
    await service.complete(messages=[{"role": "user", "content": "Hi"}])
    assert _openai_cb._failure_count == 0


# ---------------------------------------------------------------------------
# ChatService.stream
# ---------------------------------------------------------------------------

SSE_LINES = "\n".join([
    "data: " + json.dumps({"choices": [{"delta": {"content": "Hello"}}]}),
    "data: " + json.dumps({"choices": [{"delta": {"content": " world"}}]}),
    "data: [DONE]",
])


@pytest.mark.asyncio
@respx.mock
async def test_chat_stream_yields_chunks():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, text=SSE_LINES)
    )
    service = ChatService()
    chunks = []
    async for chunk in service.stream(messages=[{"role": "user", "content": "Hi"}]):
        chunks.append(chunk)
    assert chunks == ["Hello", " world"]


@pytest.mark.asyncio
@respx.mock
async def test_chat_stream_skips_empty_delta():
    sse = "data: " + json.dumps({"choices": [{"delta": {}}]}) + "\ndata: [DONE]"
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, text=sse)
    )
    service = ChatService()
    chunks = [c async for c in service.stream(messages=[{"role": "user", "content": "Hi"}])]
    assert chunks == []


# ---------------------------------------------------------------------------
# EmbeddingService
# ---------------------------------------------------------------------------

EMBED_RESPONSE = {
    "data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}],
    "model": "text-embedding-3-small",
    "usage": {"prompt_tokens": 4, "total_tokens": 4},
}


@pytest.mark.asyncio
@respx.mock
async def test_embed_returns_vector():
    respx.post("https://api.openai.com/v1/embeddings").mock(
        return_value=httpx.Response(200, json=EMBED_RESPONSE)
    )
    service = EmbeddingService()
    vector = await service.embed("test text")
    assert vector == [0.1, 0.2, 0.3]


@pytest.mark.asyncio
@respx.mock
async def test_embed_batch_preserves_order():
    batch_response = {
        "data": [
            {"index": 1, "embedding": [0.4, 0.5]},
            {"index": 0, "embedding": [0.1, 0.2]},
        ],
        "model": "text-embedding-3-small",
        "usage": {"prompt_tokens": 8, "total_tokens": 8},
    }
    respx.post("https://api.openai.com/v1/embeddings").mock(
        return_value=httpx.Response(200, json=batch_response)
    )
    service = EmbeddingService()
    vectors = await service.embed_batch(["first", "second"])
    # Must be sorted by index: [0.1, 0.2] first, [0.4, 0.5] second
    assert vectors[0] == [0.1, 0.2]
    assert vectors[1] == [0.4, 0.5]


@pytest.mark.asyncio
@respx.mock
async def test_embed_timeout_raises():
    respx.post("https://api.openai.com/v1/embeddings").mock(
        side_effect=httpx.TimeoutException("timeout")
    )
    service = EmbeddingService()
    with pytest.raises(httpx.TimeoutException):
        await service.embed("test")
