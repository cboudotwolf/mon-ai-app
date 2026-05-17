import re
import time
import logging
import redis.asyncio as redis
from src.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("monai.cache")

# SECURITY A03: restrict identifier characters to prevent Redis key injection
_IDENTIFIER_RE = re.compile(r"^[a-zA-Z0-9_\-:.]+$")

RATE_LIMITER_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local max_requests = tonumber(ARGV[3])

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)

if count < max_requests then
    redis.call('ZADD', key, now, tostring(now) .. ':' .. tostring(math.random(1000000)))
    redis.call('EXPIRE', key, window)
    return 1
else
    return 0
end
"""


class RateLimiter:
    def __init__(
        self,
        redis_url: str | None = None,
        max_requests: int | None = None,
        window_seconds: int | None = None,
    ) -> None:
        self.redis = redis.from_url(redis_url or settings.redis_url, decode_responses=True)
        self.max_requests = max_requests or settings.rate_limit_requests
        self.window_seconds = window_seconds or settings.rate_limit_window_seconds
        self._script = self.redis.register_script(RATE_LIMITER_SCRIPT)
        self._key_prefix = "rate_limit:"

    def _key(self, identifier: str) -> str:
        # SECURITY A03: validate identifier to prevent Redis key injection
        if not _IDENTIFIER_RE.match(identifier):
            raise ValueError(f"Invalid rate limit identifier: {identifier}")
        return f"{self._key_prefix}{identifier}"

    async def is_allowed(self, identifier: str) -> bool:
        now = time.time()
        result = await self._script(
            keys=[self._key(identifier)],
            args=[now, self.window_seconds, self.max_requests],
        )
        return bool(result)

    async def get_remaining(self, identifier: str) -> int:
        key = self._key(identifier)
        now = time.time()
        await self.redis.zremrangebyscore(key, 0, now - self.window_seconds)
        current_count = await self.redis.zcard(key)
        return max(0, self.max_requests - current_count)

    async def reset(self, identifier: str) -> None:
        await self.redis.delete(self._key(identifier))

    async def close(self) -> None:
        await self.redis.aclose()
