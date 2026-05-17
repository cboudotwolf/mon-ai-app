"""Chat business service.

Orchestration layer between the router and the OpenAI service.
Responsibilities:
  - Semantic cache lookup (before calling OpenAI)
  - Calling ``openai_service.ChatService``
  - Storing result in the semantic cache
  - Building the ``ChatResponse`` schema

The router stays thin: it only calls ``ChatBusinessService.chat()`` or
``ChatBusinessService.stream()``.
"""
import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import HTTPException, status

from src.api.schemas import ChatMessage, ChatRequest, ChatResponse
from src.api.services.openai_service import ChatService as LLMChatService
from src.cache.semantic import OpenAISemanticCache
from src.core.circuit_breaker import CircuitBreakerError

logger = logging.getLogger("monai.services.chat")


class ChatBusinessService:
    """Orchestrates semantic cache + OpenAI for chat completions."""

    def __init__(self, semantic_cache: OpenAISemanticCache | None = None) -> None:
        self._llm = LLMChatService()
        self._cache = semantic_cache  # None → caching disabled

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Non-streaming chat: check semantic cache, call OpenAI, store result.

        Raises:
            HTTPException 503: when the OpenAI circuit breaker is OPEN.
            HTTPException 502: on upstream HTTP errors.
            HTTPException 504: on timeout.
        """
        start = time.monotonic()

        # --- 1. Semantic cache lookup on the last user message ---
        last_user_msg = self._last_user_content(request.messages)
        cached = await self._cache_get(last_user_msg) if self._cache and last_user_msg else None

        if cached is not None:
            return ChatResponse(
                content=cached["content"],
                model=cached["model"],
                usage=cached.get("usage", {}),
                latency_ms=(time.monotonic() - start) * 1000,
                cache_hit=True,
            )

        # --- 2. Call OpenAI ---
        messages = [m.model_dump() for m in request.messages]
        try:
            data = await self._llm.complete(
                messages=messages,
                model=request.model,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        except CircuitBreakerError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service temporarily unavailable (circuit breaker open). Retry after 60s.",
            ) from None
        except Exception as exc:
            logger.error("OpenAI call failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI service error. Please try again.",
            ) from exc

        # --- 3. Extract content ---
        content = self._extract_content(data)
        model_used = data.get("model", request.model or "unknown")
        usage = data.get("usage", {})

        # --- 4. Store in semantic cache (fire-and-forget) ---
        if self._cache and last_user_msg:
            await self._cache_set(last_user_msg, content, model_used, usage)

        return ChatResponse(
            content=content,
            model=model_used,
            usage=usage,
            latency_ms=(time.monotonic() - start) * 1000,
            cache_hit=False,
        )

    async def stream(self, request: ChatRequest) -> AsyncGenerator[str, None]:
        """Streaming chat: yields SSE-formatted text chunks.

        Semantic cache is intentionally **skipped** for streaming requests —
        reconstructing a stream from a cached blob would defeat the purpose.

        Raises:
            HTTPException 503: circuit breaker OPEN.
        """
        messages = [m.model_dump() for m in request.messages]
        try:
            async for chunk in self._llm.stream(
                messages=messages,
                model=request.model,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            ):
                yield chunk
        except CircuitBreakerError:
            # We're inside a generator; raise will propagate to StreamingResponse
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service temporarily unavailable. Retry after 60s.",
            ) from None

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _last_user_content(messages: list[ChatMessage]) -> str | None:
        """Return the content of the last user-role message, or None."""
        for msg in reversed(messages):
            if msg.role == "user":
                return msg.content
        return None

    async def _cache_get(self, query: str) -> dict[str, Any] | None:
        try:
            return await self._cache.get(query)  # type: ignore[union-attr]
        except Exception as exc:
            logger.debug("Semantic cache GET failed (non-fatal): %s", exc)
            return None

    async def _cache_set(
        self, query: str, content: str, model: str, usage: dict[str, Any]
    ) -> None:
        try:
            await self._cache.set(query, {"content": content, "model": model, "usage": usage})  # type: ignore[union-attr]
        except Exception as exc:
            logger.debug("Semantic cache SET failed (non-fatal): %s", exc)

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise ValueError(f"Unexpected OpenAI response shape: {data!r}") from exc
