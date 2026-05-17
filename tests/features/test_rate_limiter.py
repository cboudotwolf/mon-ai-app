import pytest
from src.cache.rate_limiter import RateLimiter


@pytest.mark.asyncio
async def test_rate_limiter_allows_within_limit():
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    try:
        for _ in range(5):
            assert await limiter.is_allowed("test_user") is True
    finally:
        await limiter.close()


@pytest.mark.asyncio
async def test_rate_limiter_blocks_over_limit():
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    try:
        assert await limiter.is_allowed("test_user_2") is True
        assert await limiter.is_allowed("test_user_2") is True
        assert await limiter.is_allowed("test_user_2") is False
    finally:
        await limiter.close()


@pytest.mark.asyncio
async def test_rate_limiter_rejects_injection_chars():
    # SECURITY A03: identifiers with special chars must be rejected
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    try:
        for malicious_id in ["user/../admin", "user:delete:*", "user\nadmin", "user\r\n"]:
            with pytest.raises(ValueError, match="Invalid rate limit identifier"):
                await limiter.is_allowed(malicious_id)
    finally:
        await limiter.close()


@pytest.mark.asyncio
async def test_rate_limiter_accepts_valid_chars():
    # SECURITY A03: valid identifiers must work
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    try:
        for valid_id in ["user-123", "user_abc", "user:session:1", "user.name"]:
            result = await limiter.is_allowed(valid_id)
            assert result is True
    finally:
        await limiter.close()
