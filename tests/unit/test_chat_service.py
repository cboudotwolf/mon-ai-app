"""Unit tests for src/api/services/chat_service.py

All external dependencies (LLMChatService, OpenAISemanticCache) are mocked
so only the orchestration logic is tested here.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from src.api.schemas import ChatMessage, ChatRequest
from src.api.services.chat_service import ChatBusinessService
from src.core.circuit_breaker import CircuitBreakerError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_request(content: str = "Hello", stream: bool = False) -> ChatRequest:
    return ChatRequest(
        messages=[ChatMessage(role="user", content=content)],
        stream=stream,
    )


def make_openai_response(content: str = "Hi there!", model: str = "gpt-4o-mini") -> dict:
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 10, "total_tokens": 15},
    }


# ---------------------------------------------------------------------------
# Non-streaming: chat()
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_cache_miss_calls_openai_and_stores():
    """On cache miss: calls OpenAI, stores result, returns ChatResponse."""
    mock_cache = AsyncMock()
    mock_cache.get.return_value = None  # cache miss

    response_data = make_openai_response()

    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        return_value=response_data,
    ):
        service = ChatBusinessService(semantic_cache=mock_cache)
        result = await service.chat(make_request("Hello"))

    assert result.content == "Hi there!"
    assert result.model == "gpt-4o-mini"
    assert result.cache_hit is False
    assert result.latency_ms >= 0.0
    mock_cache.set.assert_called_once()


@pytest.mark.asyncio
async def test_chat_cache_hit_skips_openai():
    """On cache hit: returns cached data without calling OpenAI."""
    cached_data = {"content": "Cached response", "model": "gpt-4o-mini", "usage": {}}
    mock_cache = AsyncMock()
    mock_cache.get.return_value = cached_data

    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
    ) as mock_complete:
        service = ChatBusinessService(semantic_cache=mock_cache)
        result = await service.chat(make_request("Hello"))

    assert result.content == "Cached response"
    assert result.cache_hit is True
    mock_complete.assert_not_called()
    mock_cache.set.assert_not_called()


@pytest.mark.asyncio
async def test_chat_no_cache_still_works():
    """Without a semantic cache, chat should work normally."""
    response_data = make_openai_response("No cache response")

    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        return_value=response_data,
    ):
        service = ChatBusinessService(semantic_cache=None)
        result = await service.chat(make_request("Hello"))

    assert result.content == "No cache response"
    assert result.cache_hit is False


@pytest.mark.asyncio
async def test_chat_circuit_breaker_open_raises_503():
    """When circuit breaker is OPEN, raises HTTPException 503."""
    mock_cache = AsyncMock()
    mock_cache.get.return_value = None

    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        side_effect=CircuitBreakerError("Circuit breaker 'openai' is OPEN"),
    ):
        service = ChatBusinessService(semantic_cache=mock_cache)
        with pytest.raises(HTTPException) as exc_info:
            await service.chat(make_request("Hello"))

    assert exc_info.value.status_code == 503
    assert "circuit breaker" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_chat_openai_generic_error_raises_502():
    """On unexpected OpenAI errors, raises HTTPException 502."""
    mock_cache = AsyncMock()
    mock_cache.get.return_value = None

    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Unknown error"),
    ):
        service = ChatBusinessService(semantic_cache=mock_cache)
        with pytest.raises(HTTPException) as exc_info:
            await service.chat(make_request("Hello"))

    assert exc_info.value.status_code == 502


@pytest.mark.asyncio
async def test_chat_cache_get_failure_is_non_fatal():
    """If the semantic cache GET throws, the call continues without crashing."""
    mock_cache = AsyncMock()
    mock_cache.get.side_effect = ConnectionError("Redis unavailable")

    response_data = make_openai_response()
    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        return_value=response_data,
    ):
        service = ChatBusinessService(semantic_cache=mock_cache)
        result = await service.chat(make_request("Hello"))

    # Should degrade gracefully: no cache, but still a valid response
    assert result.content == "Hi there!"
    assert result.cache_hit is False


@pytest.mark.asyncio
async def test_chat_cache_set_failure_is_non_fatal():
    """If the semantic cache SET throws, the response is still returned."""
    mock_cache = AsyncMock()
    mock_cache.get.return_value = None
    mock_cache.set.side_effect = ConnectionError("Redis unavailable")

    response_data = make_openai_response()
    with patch(
        "src.api.services.chat_service.LLMChatService.complete",
        new_callable=AsyncMock,
        return_value=response_data,
    ):
        service = ChatBusinessService(semantic_cache=mock_cache)
        result = await service.chat(make_request("Hello"))

    assert result.content == "Hi there!"


# ---------------------------------------------------------------------------
# Streaming: stream()
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stream_yields_chunks():
    """stream() should forward all chunks from the LLM."""

    async def fake_stream(*args, **kwargs):
        for chunk in ["Hello", " ", "world"]:
            yield chunk

    with patch(
        "src.api.services.chat_service.LLMChatService.stream",
        return_value=fake_stream(),
    ):
        service = ChatBusinessService(semantic_cache=None)
        chunks = [c async for c in service.stream(make_request(stream=True))]

    assert chunks == ["Hello", " ", "world"]


@pytest.mark.asyncio
async def test_stream_circuit_breaker_raises_503():
    """When circuit breaker is OPEN during streaming, raises HTTPException 503."""

    async def failing_stream(*args, **kwargs):
        raise CircuitBreakerError("openai is OPEN")
        yield  # make it a generator

    with patch(
        "src.api.services.chat_service.LLMChatService.stream",
        return_value=failing_stream(),
    ):
        service = ChatBusinessService(semantic_cache=None)
        with pytest.raises(HTTPException) as exc_info:
            async for _ in service.stream(make_request(stream=True)):
                pass

    assert exc_info.value.status_code == 503


# ---------------------------------------------------------------------------
# _last_user_content helper
# ---------------------------------------------------------------------------

def test_last_user_content_returns_last_user_message():
    messages = [
        ChatMessage(role="system", content="You are helpful."),
        ChatMessage(role="user", content="First question"),
        ChatMessage(role="assistant", content="First answer"),
        ChatMessage(role="user", content="Second question"),
    ]
    result = ChatBusinessService._last_user_content(messages)
    assert result == "Second question"


def test_last_user_content_no_user_message_returns_none():
    messages = [ChatMessage(role="system", content="System prompt")]
    result = ChatBusinessService._last_user_content(messages)
    assert result is None


def test_extract_content_valid():
    data = {"choices": [{"message": {"content": "Hello"}}]}
    assert ChatBusinessService._extract_content(data) == "Hello"


def test_extract_content_invalid_raises():
    with pytest.raises(ValueError):
        ChatBusinessService._extract_content({"choices": []})
