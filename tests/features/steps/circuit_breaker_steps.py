import pytest
import asyncio
import time
from pytest_bdd import scenarios, given, when, then, parsers
from src.core.circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerError

pytest_plugins = ["tests.features.conftest"]

scenarios("circuit_breaker.feature")


@given(parsers.parse("un circuit breaker avec failure_threshold={threshold}"))
def circuit_breaker_config(threshold, app_context):
    cb = CircuitBreaker(
        name="test",
        failure_threshold=int(threshold),
        recovery_timeout=30,
        success_threshold=2,
    )
    app_context["circuit_breaker"] = cb


@given(parsers.parse("recovery_timeout={timeout} secondes"))
def set_recovery_timeout(timeout, app_context):
    cb = app_context["circuit_breaker"]
    cb.recovery_timeout = int(timeout)


@given(parsers.parse("success_threshold={threshold}"))
def set_success_threshold(threshold, app_context):
    cb = app_context["circuit_breaker"]
    cb.success_threshold = int(threshold)


@given("un service externe qui répond avec succès")
def successful_service(app_context):
    async def success_func():
        return "ok"

    app_context["external_service"] = success_func


@given("un service externe qui échoue systématiquement")
def failing_service(app_context):
    async def fail_func():
        raise ConnectionError("Service unavailable")

    app_context["external_service"] = fail_func


@given(parsers.parse("{count} appels échoués"))
def seed_failures(count, app_context):
    cb = app_context["circuit_breaker"]
    fail_func = app_context["external_service"]
    for _ in range(int(count)):
        try:
            asyncio.get_event_loop().run_until_complete(cb.call(fail_func))
        except Exception:
            pass


@given("le circuit en état OPEN")
def force_open_state(app_context):
    cb = app_context["circuit_breaker"]
    cb._state = CircuitState.OPEN
    cb._last_failure_time = time.monotonic()


@given("le circuit en état HALF_OPEN")
def force_half_open_state(app_context):
    cb = app_context["circuit_breaker"]
    cb._state = CircuitState.HALF_OPEN
    cb._success_count = 0


@when(parsers.parse("j'appelle le service {count} fois"))
def call_service(count, app_context):
    cb = app_context["circuit_breaker"]
    service = app_context["external_service"]
    results = []
    errors = []
    for _ in range(int(count)):
        try:
            result = asyncio.get_event_loop().run_until_complete(cb.call(service))
            results.append(result)
        except Exception as e:
            errors.append(e)
    app_context["last_results"] = results
    app_context["last_errors"] = errors


@when("j'appelle le service 1 fois")
def call_service_once(app_context):
    cb = app_context["circuit_breaker"]
    service = app_context["external_service"]
    try:
        result = asyncio.get_event_loop().run_until_complete(cb.call(service))
        app_context["last_result"] = result
        app_context["last_error"] = None
    except Exception as e:
        app_context["last_error"] = e


@when("j'appelle le service une 4ème fois")
def call_service_fourth(app_context):
    cb = app_context["circuit_breaker"]
    service = app_context["external_service"]
    try:
        result = asyncio.get_event_loop().run_until_complete(cb.call(service))
        app_context["last_result"] = result
        app_context["last_error"] = None
    except Exception as e:
        app_context["last_error"] = e


@when(parsers.parse("j'appelle le service {count} fois avec succès"))
def call_service_success(count, app_context):
    cb = app_context["circuit_breaker"]
    service = app_context["external_service"]
    for _ in range(int(count)):
        asyncio.get_event_loop().run_until_complete(cb.call(service))


@when("j'attends 30 secondes")
def wait_recovery(app_context):
    cb = app_context["circuit_breaker"]
    cb._last_failure_time = time.monotonic() - cb.recovery_timeout


@when("je réinitialise manuellement le circuit")
def reset_circuit(app_context):
    cb = app_context["circuit_breaker"]
    cb.reset()


@then(parsers.parse("le circuit est en état {state}"))
def assert_circuit_state(state, app_context):
    cb = app_context["circuit_breaker"]
    expected = CircuitState[state]
    assert cb.state == expected


@then(parsers.parse("le compteur d'échecs est {count:d}"))
def assert_failure_count(count, app_context):
    cb = app_context["circuit_breaker"]
    assert cb._failure_count == count


@then(parsers.parse("le compteur de succès est {count:d}"))
def assert_success_count(count, app_context):
    cb = app_context["circuit_breaker"]
    assert cb._success_count == count


@then("une erreur CircuitBreakerError est levée")
def assert_circuit_breaker_error(app_context):
    assert isinstance(app_context["last_error"], CircuitBreakerError)


@then(parsers.parse('le message contient "{substring}"'))
def assert_message_contains(substring, app_context):
    error = app_context.get("last_error")
    assert error is not None
    assert substring in str(error)


@then(parsers.parse('le résultat est "{expected}"'))
def assert_result(expected, app_context):
    assert app_context["last_result"] == expected
