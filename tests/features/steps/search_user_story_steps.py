import pytest
import time
from pytest_bdd import scenarios, given, when, then, parsers
from httpx import Client
from unittest.mock import MagicMock, patch, AsyncMock
from src.api import create_app
from src.api.models import User, Document
from src.api.services.search import UserService
from src.core.circuit_breaker import CircuitBreaker, CircuitState
from src.core.database import get_db

pytest_plugins = ["tests.features.conftest"]

scenarios("search_user_story.feature")


# ─── GIVEN ───────────────────────────────────────────────────────────────────


@given("un service PostgreSQL opérationnel avec 3 utilisateurs \"alice\"")
def seed_alice_users(app_context, mock_db_session):
    users = []
    for i in range(3):
        user = MagicMock(spec=User)
        user.id = i + 1
        user.username = f"alice_{i}"
        user.full_name = f"Alice User {i}"
        user.is_active = True
        user.documents = []
        user.tags = []
        users.append(user)
    app_context["seeded_users"] = users
    app_context["search_query"] = "alice"
    mock_db_session.execute = AsyncMock()

    def mock_execute(stmt):
        result = MagicMock()
        result.scalars.return_value.all.return_value = users
        return result

    mock_db_session.execute.side_effect = mock_execute


@given("un service PostgreSQL opérationnel avec 2 utilisateurs \"degraded\"")
def seed_degraded_users(app_context, mock_db_session):
    users = []
    for i in range(2):
        user = MagicMock(spec=User)
        user.id = i + 10
        user.username = f"degraded_{i}"
        user.full_name = f"Degraded User {i}"
        user.is_active = True
        user.documents = []
        user.tags = []
        users.append(user)
    app_context["seeded_users"] = users
    app_context["search_query"] = "degraded"
    mock_db_session.execute = AsyncMock()

    def mock_execute(stmt):
        result = MagicMock()
        result.scalars.return_value.all.return_value = users
        return result

    mock_db_session.execute.side_effect = mock_execute


@given("un service Redis opérationnel")
def redis_operational(app_context, mock_cache):
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    app_context["cache_enabled"] = True


@given("un circuit breaker en état CLOSED")
def circuit_breaker_closed(app_context):
    cb = CircuitBreaker(name="external_api", failure_threshold=3, recovery_timeout=30)
    cb.reset()
    app_context["circuit_breaker"] = cb


@given("un service externe d'enrichissement disponible")
def external_service_available(app_context):
    async def success_enrichment(query):
        return {"enriched": True, "data": {"source": "external"}}

    app_context["external_service_func"] = success_enrichment
    app_context["external_service_available"] = True


@given("un service externe d'enrichissement indisponible")
def external_service_unavailable(app_context):
    async def failing_enrichment(query):
        raise ConnectionError("External service unreachable")

    app_context["external_service_func"] = failing_enrichment
    app_context["external_service_available"] = False


# ─── WHEN ────────────────────────────────────────────────────────────────────


@when(parsers.parse('je recherche "{query}" avec page={page} et page_size={page_size}'))
def execute_search(query, page, page_size, app_context, client_sync, mock_db_session, mock_cache):
    import asyncio
    from src.api.schemas import SearchRequest

    request = SearchRequest(q=query, page=int(page), page_size=int(page_size))
    cb = app_context.get("circuit_breaker")
    external_func = app_context.get("external_service_func")

    service = UserService(db=mock_db_session, cache=mock_cache)
    if cb:
        service._external_cb = cb

    if external_func:
        service._enrich_with_external_data = external_func

    start = time.monotonic()
    result = asyncio.get_event_loop().run_until_complete(service.search(request))
    elapsed_ms = (time.monotonic() - start) * 1000

    app_context["search_result"] = result
    app_context["search_latency_ms"] = elapsed_ms
    app_context["last_response_status"] = 200


@when(parsers.parse('je recherche une chaîne vide avec page={page} et page_size={page_size}'))
def execute_empty_search(page, page_size, app_context):
    from pydantic import ValidationError
    from src.api.schemas import SearchRequest

    try:
        SearchRequest(q="", page=int(page), page_size=int(page_size))
        app_context["validation_error"] = None
        app_context["last_response_status"] = 200
    except ValidationError as e:
        app_context["validation_error"] = e
        app_context["last_response_status"] = 422


@when(parsers.parse("je recherche une chaîne de {length} caractères avec page={page} et page_size={page_size}"))
def execute_long_search(length, page, page_size, app_context):
    from pydantic import ValidationError
    from src.api.schemas import SearchRequest

    try:
        SearchRequest(q="a" * int(length), page=int(page), page_size=int(page_size))
        app_context["validation_error"] = None
        app_context["last_response_status"] = 200
    except ValidationError as e:
        app_context["validation_error"] = e
        app_context["last_response_status"] = 422


@when(parsers.parse('je recherche "test" avec page={page} et page_size={page_size}'))
def execute_invalid_page_search(page, page_size, app_context):
    from pydantic import ValidationError
    from src.api.schemas import SearchRequest

    try:
        SearchRequest(q="test", page=int(page), page_size=int(page_size))
        app_context["validation_error"] = None
        app_context["last_response_status"] = 200
    except ValidationError as e:
        app_context["validation_error"] = e
        app_context["last_response_status"] = 422


# ─── THEN ────────────────────────────────────────────────────────────────────


@then(parsers.parse("le statut HTTP est {status:d}"))
def assert_http_status(status, app_context):
    assert app_context["last_response_status"] == status


@then(parsers.parse('le champ "{field}" est égal à {expected}'))
def assert_field_equals(field, expected, app_context):
    result = app_context["search_result"]
    actual = getattr(result, field)
    assert str(actual) == expected


@then(parsers.parse('le champ "{field}" contient "{substring}"'))
def assert_field_contains(substring, app_context):
    error = app_context.get("validation_error")
    assert error is not None
    error_str = str(error)
    assert substring in error_str


@then(parsers.parse('le champ "{field}" contient {count:d} éléments'))
def assert_field_count(field, count, app_context):
    result = app_context["search_result"]
    actual = getattr(result, field)
    assert len(actual) == count


@then(parsers.parse("le champ \"{field}\" est inférieur à {threshold:f}"))
def assert_field_less_than(field, threshold, app_context):
    result = app_context["search_result"]
    actual = getattr(result, field)
    assert actual < threshold


@then(parsers.parse("le champ \"{field}\" est supérieur ou égal à {threshold:d}"))
def assert_field_greater_or_equal(field, threshold, app_context):
    result = app_context["search_result"]
    actual = getattr(result, field)
    assert actual >= threshold


@then("le circuit breaker est en état OPEN")
def assert_circuit_open(app_context):
    cb = app_context.get("circuit_breaker")
    assert cb is not None
    assert cb.state == CircuitState.OPEN
