import pytest
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.ext.asyncio import AsyncSession
from src.api.services.search import UserService
from src.cache.response_cache import ResponseCache
from src.api.schemas import SearchRequest
from src.core.circuit_breaker import CircuitBreaker, CircuitBreakerError


@pytest.fixture
def mock_db():
    session = AsyncMock(spec=AsyncSession)
    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = []
    result_mock.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=result_mock)
    return session


@pytest.fixture
def mock_cache():
    cache = MagicMock(spec=ResponseCache)
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()
    return cache


@pytest.fixture
def service(mock_db, mock_cache):
    return UserService(db=mock_db, cache=mock_cache)


@pytest.mark.asyncio
async def test_search_uses_cache_when_hit(service, mock_cache):
    cached_data = {
        "query": "test",
        "total": 5,
        "users": [],
        "documents": [],
        "cache_hit": False,
        "latency_ms": 0.0,
    }
    mock_cache.get = AsyncMock(return_value=cached_data)

    request = SearchRequest(q="test")
    result = await service.search(request)

    assert result.cache_hit is True
    assert result.total == 5
    mock_cache.get.assert_called_once()


@pytest.mark.asyncio
async def test_search_caches_result_on_miss(service, mock_cache):
    mock_cache.get = AsyncMock(return_value=None)

    request = SearchRequest(q="new_query")
    await service.search(request)

    mock_cache.set.assert_called_once()


@pytest.mark.asyncio
async def test_search_parallelizes_queries(service, mock_db):
    request = SearchRequest(q="test")
    result = await service.search(request)

    # Verify both queries were executed
    assert mock_db.execute.call_count == 2  # users + documents


@pytest.mark.asyncio
async def test_search_handles_external_failure_gracefully(service, mock_db):
    # Circuit breaker OPEN
    service._external_cb._state = service._external_cb._state.__class__.OPEN
    service._external_cb._last_failure_time = time.monotonic()

    request = SearchRequest(q="test")
    result = await service.search(request)

    assert result is not None
    assert isinstance(result.total, int)


@pytest.mark.asyncio
async def test_search_returns_latency(service, mock_db):
    request = SearchRequest(q="test")
    result = await service.search(request)

    assert result.latency_ms >= 0


@pytest.mark.asyncio
async def test_get_user_by_id_returns_none(service, mock_db):
    user = await service.get_user_by_id(999)
    assert user is None


@pytest.mark.asyncio
async def test_selective_serialization_no_internal_fields(service, mock_db):
    request = SearchRequest(q="test")
    result = await service.search(request)

    result_dict = result.model_dump()
    assert "_sa_instance_state" not in str(result_dict)
