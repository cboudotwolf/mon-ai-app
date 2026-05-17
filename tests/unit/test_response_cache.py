import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.cache.response_cache import ResponseCache, cached


@pytest.fixture
def mock_redis():
    with patch("src.cache.response_cache.redis.from_url") as mock:
        redis_mock = MagicMock()
        redis_mock.get = AsyncMock(return_value=None)
        redis_mock.set = AsyncMock()
        redis_mock.delete = AsyncMock(return_value=1)
        redis_mock.scan = AsyncMock(return_value=(0, []))
        redis_mock.aclose = AsyncMock()
        mock.return_value = redis_mock
        yield redis_mock


@pytest.fixture
def cache(mock_redis):
    return ResponseCache(default_ttl=300)


@pytest.mark.asyncio
async def test_cache_set_and_get(cache, mock_redis):
    mock_redis.get = AsyncMock(return_value='{"key": "value"}')

    await cache.set("test_key", {"key": "value"}, ttl=60)
    result = await cache.get("test_key")

    assert result == {"key": "value"}


@pytest.mark.asyncio
async def test_cache_returns_none_on_miss(cache, mock_redis):
    mock_redis.get = AsyncMock(return_value=None)

    result = await cache.get("nonexistent")
    assert result is None


@pytest.mark.asyncio
async def test_cache_handles_invalid_json(cache, mock_redis):
    mock_redis.get = AsyncMock(return_value="not valid json{{{")

    result = await cache.get("bad_json")
    assert result is None


@pytest.mark.asyncio
async def test_cache_key_deterministic(cache):
    key1 = cache._make_key("func", "arg1", kw="val")
    key2 = cache._make_key("func", "arg1", kw="val")
    assert key1 == key2


@pytest.mark.asyncio
async def test_cache_key_different_for_different_args(cache):
    key1 = cache._make_key("func", "arg1")
    key2 = cache._make_key("func", "arg2")
    assert key1 != key2


@pytest.mark.asyncio
async def test_cached_decorator_hit(cache):
    call_count = 0

    @cached(ttl=60, key_prefix="test")
    async def expensive_func(x):
        nonlocal call_count
        call_count += 1
        return x * 2

    cache.get = AsyncMock(return_value=10)

    result = await expensive_func(5, _cache=cache)
    assert result == 10
    assert call_count == 0  # Function was not called due to cache hit


@pytest.mark.asyncio
async def test_cached_decorator_miss(cache):
    call_count = 0

    @cached(ttl=60, key_prefix="test")
    async def expensive_func(x):
        nonlocal call_count
        call_count += 1
        return x * 2

    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()

    result = await expensive_func(5, _cache=cache)
    assert result == 10
    assert call_count == 1  # Function was called
