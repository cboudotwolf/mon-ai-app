import pytest
from pytest_bdd import scenarios, given, when, then, parsers
from src.cache.rate_limiter import RateLimiter
import asyncio

pytest_plugins = ["tests.features.conftest"]

scenarios("rate_limiting.feature")


@given("un rate limiter configuré à {max_requests} requêtes par fenêtre de {window} secondes")
def rate_limiter_config(max_requests, window, app_context):
    limiter = RateLimiter(max_requests=int(max_requests), window_seconds=int(window))
    app_context["rate_limiter"] = limiter
    app_context["max_requests"] = int(max_requests)
    app_context["window_seconds"] = int(window)


@given(parsers.parse("l'identifiant \"{identifier}\""))
def set_identifier(identifier, app_context):
    app_context["current_identifier"] = identifier


@given(parsers.parse("{count} requêtes déjà envoyées pour \"{identifier}\""))
def seed_requests(count, identifier, app_context):
    limiter = app_context["rate_limiter"]
    for _ in range(int(count)):
        asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier))


@when(parsers.parse("j'envoie {count} requêtes successives pour \"{identifier}\""))
def send_requests(count, identifier, app_context):
    limiter = app_context["rate_limiter"]
    results = []
    for _ in range(int(count)):
        result = asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier))
        results.append(result)
    app_context["last_results"] = results
    app_context["current_identifier"] = identifier


@when(parsers.parse("j'envoie une requête supplémentaire pour \"{identifier}\""))
def send_additional_request(identifier, app_context):
    limiter = app_context["rate_limiter"]
    result = asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier))
    app_context["last_result"] = result


@when(parsers.parse('je tente de rate limiter l\'identifiant "{identifier}"'))
def attempt_rate_limit_invalid(identifier, app_context):
    limiter = app_context["rate_limiter"]
    try:
        asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier))
        app_context["last_error"] = None
    except ValueError as e:
        app_context["last_error"] = e


@when("la fenêtre de 60 secondes expire")
def expire_window(app_context):
    limiter = app_context["rate_limiter"]
    identifier = app_context["current_identifier"]
    asyncio.get_event_loop().run_until_complete(limiter.reset(identifier))


@when(parsers.parse("j'envoie {count_a} requêtes pour \"{identifier_a}\""))
def send_requests_a(count_a, identifier_a, app_context):
    limiter = app_context["rate_limiter"]
    results_a = []
    for _ in range(int(count_a)):
        result = asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier_a))
        results_a.append(result)
    app_context["results_a"] = results_a


@when(parsers.parse("j'envoie {count_b} requête pour \"{identifier_b}\""))
def send_requests_b(count_b, identifier_b, app_context):
    limiter = app_context["rate_limiter"]
    results_b = []
    for _ in range(int(count_b)):
        result = asyncio.get_event_loop().run_until_complete(limiter.is_allowed(identifier_b))
        results_b.append(result)
    app_context["results_b"] = results_b


@then("chaque requête est autorisée")
def assert_all_allowed(app_context):
    for result in app_context["last_results"]:
        assert result is True


@then("la requête est autorisée")
def assert_allowed(app_context):
    assert app_context["last_result"] is True


@then("la requête est refusée")
def assert_denied(app_context):
    assert app_context["last_result"] is False


@then("une erreur ValueError est levée")
def assert_value_error(app_context):
    assert app_context["last_error"] is not None
    assert isinstance(app_context["last_error"], ValueError)


@then(parsers.parse("le message contient \"{substring}\""))
def assert_error_message(substring, app_context):
    error = app_context.get("last_error")
    assert error is not None
    assert substring in str(error)


@then("le nombre de requêtes restantes est 0")
def assert_remaining_zero(app_context):
    limiter = app_context["rate_limiter"]
    identifier = app_context["current_identifier"]
    remaining = asyncio.get_event_loop().run_until_complete(limiter.get_remaining(identifier))
    assert remaining == 0


@then("le nombre de requêtes restantes est 4")
def assert_remaining_four(app_context):
    limiter = app_context["rate_limiter"]
    identifier = app_context["current_identifier"]
    remaining = asyncio.get_event_loop().run_until_complete(limiter.get_remaining(identifier))
    assert remaining == 4


@then("la requête pour \"user_a\" est refusée")
def assert_user_a_denied(app_context):
    assert app_context["results_a"][-1] is False


@then("la requête pour \"user_b\" est autorisée")
def assert_user_b_allowed(app_context):
    assert app_context["results_b"][-1] is True
