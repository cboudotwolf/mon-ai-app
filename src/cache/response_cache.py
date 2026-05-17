import json
import hashlib
import logging
from functools import wraps
from typing import Any, Callable
import redis.asyncio as redis
from src.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("monai.cache")


class ResponseCache:
    def __init__(self, redis_url: str | None = None, default_ttl: int = 300) -> None:
        self.redis = redis.from_url(redis_url or settings.redis_url, decode_responses=True)
        self.default_ttl = default_ttl
        self._prefix = "response_cache:"

    def _make_key(self, func_name: str, *args: Any, **kwargs: Any) -> str:
        raw = f"{func_name}:{args}:{sorted(kwargs.items())}"
        digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
        return f"{self._prefix}{digest}"

    async def get(self, key: str) -> Any | None:
        data = await self.redis.get(key)
        if data is None:
            return None
        try:
            return json.loads(data)
        except (json.JSONDecodeError, ValueError):
            await self.redis.delete(key)
            return None

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        effective_ttl = ttl or self.default_ttl
        await self.redis.set(key, json.dumps(value), ex=effective_ttl)

    async def invalidate(self, pattern: str) -> int:
        cursor = 0
        deleted = 0
        while True:
            cursor, keys = await self.redis.scan(cursor, match=f"{self._prefix}{pattern}*", count=100)
            if keys:
                deleted += await self.redis.delete(*keys)
            if cursor == 0:
                break
        logger.info("Invalidated %d cache entries matching '%s'", deleted, pattern)
        return deleted

    async def close(self) -> None:
        await self.redis.aclose()


def cached(ttl: int | None = None, key_prefix: str = ""):
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            cache: ResponseCache = kwargs.pop("_cache", None)
            if cache is None:
                return await func(*args, **kwargs)

            cache_key = cache._make_key(key_prefix or func.__name__, *args, **kwargs)
            cached_result = await cache.get(cache_key)
            if cached_result is not None:
                logger.debug("Cache hit for %s", cache_key)
                return cached_result

            result = await func(*args, **kwargs)
            await cache.set(cache_key, result, ttl)
            return result

        return wrapper

    return decorator
