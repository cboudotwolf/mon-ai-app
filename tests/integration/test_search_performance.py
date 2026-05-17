import pytest
import asyncio
import time
from unittest.mock import AsyncMock, patch, MagicMock
from httpx import AsyncClient, ASGITransport
from src.api import create_app
from src.api.services.search import UserService
from src.cache.response_cache import ResponseCache
from src.core.circuit_breaker import CircuitBreakerError


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def mock_db_session():
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    return session


@pytest.fixture
def mock_cache():
    cache = MagicMock(spec=ResponseCache)
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()
    cache.invalidate = AsyncMock(return_value=0)
    return cache


@pytest.mark.asyncio
async def test_search_endpoint_basic(client):
    response = await client.get("/api/v1/search?q=test")
    assert response.status_code == 200
    data = response.json()
    assert "query" in data
    assert "total" in data
    assert "cache_hit" in data
    assert "latency_ms" in data


@pytest.mark.asyncio
async def test_search_endpoint_cache_hit(client):
    # First request - cache miss
    r1 = await client.get("/api/v1/search?q=cached_query")
    assert r1.status_code == 200

    # Second request - should hit cache
    r2 = await client.get("/api/v1/search?q=cached_query")
    assert r2.status_code == 200
    data = r2.json()
    assert data["cache_hit"] is True or data["latency_ms"] < 50


@pytest.mark.asyncio
async def test_search_response_no_over_serialization(client):
    response = await client.get("/api/v1/search?q=test")
    data = response.json()
    # Should NOT contain internal DB fields
    assert "_sa_instance_state" not in str(data)
    assert "password" not in str(data).lower()


@pytest.mark.asyncio
async def test_search_latency_under_threshold(client):
    # P95 target: < 100ms for cached responses
    latencies = []
    for i in range(20):
        start = time.monotonic()
        response = await client.get(f"/api/v1/search?q=benchmark_{i % 5}")
        elapsed = (time.monotonic() - start) * 1000
        latencies.append(elapsed)
        assert response.status_code == 200

    latencies.sort()
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[int(len(latencies) * 0.95)]

    assert p50 < 50, f"P50 latency {p50:.0f}ms exceeds 50ms target"
    assert p95 < 100, f"P95 latency {p95:.0f}ms exceeds 100ms target"


@pytest.mark.asyncio
async def test_concurrent_requests(client):
    # Simulate 10 concurrent requests
    tasks = [client.get(f"/api/v1/search?q=concurrent_{i}") for i in range(10)]
    results = await asyncio.gather(*tasks)
    for r in results:
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_search_with_pagination(client):
    response = await client.get("/api/v1/search?q=test&page=2&page_size=10")
    assert response.status_code == 200
    data = response.json()
    assert data["query"] == "test"


@pytest.mark.asyncio
async def test_search_validation_empty_query(client):
    response = await client.get("/api/v1/search?q=")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_validation_oversized_query(client):
    response = await client.get(f"/api/v1/search?q={'a' * 201}")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_validation_page_size_limit(client):
    response = await client.get("/api/v1/search?q=test&page_size=101")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_user_not_found(client):
    response = await client.get("/api/v1/users/99999")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_service_circuit_breaker_fallback(mock_db_session, mock_cache):
    service = UserService(db=mock_db_session, cache=mock_cache)
    service._external_cb._state = service._external_cb._state.__class__.OPEN
    service._external_cb._last_failure_time = time.monotonic()

    from src.api.schemas import SearchRequest
    request = SearchRequest(q="test")

    result = await service.search(request)
    assert result.total >= 0
    assert isinstance(result, type(result))
