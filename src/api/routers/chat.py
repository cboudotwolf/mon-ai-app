"""Chat router – zero business logic.

Routes:
    POST /api/v1/chat          → non-streaming JSON response
    POST /api/v1/chat/stream   → Server-Sent Events (text/event-stream)

Both endpoints:
  - require a valid JWT Bearer token (``get_current_user`` dependency)
  - enforce per-user rate limiting via ``RateLimiter`` (Redis sorted set)
  - delegate all logic to ``ChatBusinessService``

The rate limiter is a **router-level dependency** (not a global middleware)
so the identifier is the authenticated ``user_id`` from the JWT payload,
which is more precise than a client IP (handles NAT, proxies, etc.).
"""
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from src.api.schemas import ChatRequest, ChatResponse
from src.api.services.chat_service import ChatBusinessService
from src.auth.jwt import get_current_user
from src.cache.semantic import OpenAISemanticCache
from src.cache.rate_limiter import RateLimiter
from src.core.config import get_settings

router = APIRouter(tags=["chat"])
logger = logging.getLogger("monai.routers.chat")
settings = get_settings()

# Module-level singletons (shared across requests, thread-safe for async)
_rate_limiter: RateLimiter | None = None
_semantic_cache: OpenAISemanticCache | None = None


def _get_rate_limiter() -> RateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter


def _get_semantic_cache() -> OpenAISemanticCache | None:
    """Return the semantic cache, or None if the API key is not configured.

    In development without an OpenAI key the cache is simply disabled –
    no crash, no noise.
    """
    global _semantic_cache
    if not settings.openai_api_key:
        return None  # dev mode without real API key
    if _semantic_cache is None:
        _semantic_cache = OpenAISemanticCache(ttl=settings.cache_default_ttl)
    return _semantic_cache


async def _enforce_rate_limit(
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
    limiter: Annotated[RateLimiter, Depends(_get_rate_limiter)],
) -> dict[str, Any]:
    """Dependency that enforces per-user rate limiting.

    Uses ``sub`` claim (user id) as the rate-limit key so every
    authenticated user gets their own quota bucket.

    Raises:
        HTTPException 429: when the user exceeds the allowed request rate.
    """
    user_id = str(current_user.get("sub", "anonymous"))
    identifier = f"user:{user_id}:chat"

    allowed = await limiter.is_allowed(identifier)
    if not allowed:
        remaining = await limiter.get_remaining(identifier)
        logger.warning(  # SECURITY A09: no PII, only id
            "Rate limit exceeded for user %s (remaining=%d)", user_id, remaining
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Max {settings.rate_limit_requests} requests "
                   f"per {settings.rate_limit_window_seconds}s.",
            headers={"Retry-After": str(settings.rate_limit_window_seconds)},
        )

    return current_user


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat Completion",
    description=(
        "Send a conversation to the AI and receive a complete response. "
        "For real-time output use `POST /chat/stream`."
    ),
)
async def chat(
    request: ChatRequest,
    current_user: Annotated[dict[str, Any], Depends(_enforce_rate_limit)],
    semantic_cache: Annotated[OpenAISemanticCache | None, Depends(_get_semantic_cache)],
) -> ChatResponse:
    service = ChatBusinessService(semantic_cache=semantic_cache)
    return await service.chat(request)


@router.post(
    "/chat/stream",
    summary="Chat Completion (Streaming SSE)",
    description=(
        "Send a conversation and receive the response as a Server-Sent Events stream. "
        "Each event contains a text chunk. The stream ends with `data: [DONE]`."
    ),
    response_class=StreamingResponse,
)
async def chat_stream(
    request: ChatRequest,
    current_user: Annotated[dict[str, Any], Depends(_enforce_rate_limit)],
) -> StreamingResponse:
    """SSE streaming endpoint.

    Returns ``text/event-stream`` – the client reads ``data: <chunk>\\n\\n``
    events until it receives ``data: [DONE]\\n\\n``.
    """

    async def event_generator():
        try:
            service = ChatBusinessService(semantic_cache=None)  # no cache for streams
            async for chunk in service.stream(request):
                # SSE format: each chunk is a ``data: ...`` line
                yield f"data: {json.dumps({'content': chunk})}\n\n"
        except HTTPException as exc:
            # Surface the HTTPException as an SSE error event then close
            yield f"data: {json.dumps({'error': exc.detail, 'status': exc.status_code})}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable Nginx buffering for SSE
        },
    )
