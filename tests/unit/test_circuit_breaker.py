import pytest
import asyncio
from src.core.circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerError


@pytest.fixture
def breaker():
    return CircuitBreaker(name="test", failure_threshold=3, recovery_timeout=1, success_threshold=2)


@pytest.mark.asyncio
async def test_circuit_starts_closed(breaker):
    assert breaker.state == CircuitState.CLOSED


@pytest.mark.asyncio
async def test_circuit_opens_after_failures(breaker):
    async def failing_func():
        raise ValueError("fail")

    for _ in range(3):
        try:
            await breaker.call(failing_func)
        except ValueError:
            pass

    assert breaker.state == CircuitState.OPEN


@pytest.mark.asyncio
async def test_circuit_rejects_when_open(breaker):
    async def failing_func():
        raise ValueError("fail")

    for _ in range(3):
        try:
            await breaker.call(failing_func)
        except ValueError:
            pass

    with pytest.raises(CircuitBreakerError):
        await breaker.call(failing_func)


@pytest.mark.asyncio
async def test_circuit_closes_after_successes(breaker):
    async def success_func():
        return "ok"

    result = await breaker.call(success_func)
    assert result == "ok"
    assert breaker.state == CircuitState.CLOSED


@pytest.mark.asyncio
async def test_circuit_manual_reset(breaker):
    breaker.reset()
    assert breaker.state == CircuitState.CLOSED
    assert breaker._failure_count == 0
