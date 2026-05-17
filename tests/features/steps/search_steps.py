import pytest
from pytest_bdd import scenarios, given, when, then, parsers
from httpx import AsyncClient, ASGITransport
from unittest.mock import AsyncMock, MagicMock, patch
from src.api import create_app
from src.api.models import User, Document
from src.api.schemas import SearchRequest

pytest_plugins = ["tests.features.conftest"]

scenarios("search.feature")


@given("un service PostgreSQL opérationnel")
def postgres_operational(app_context):
    app_context["postgres_ready"] = True


@given("un service Redis opérationnel")
def redis_operational(app_context):
    app_context["redis_ready"] = True


@given("un circuit breaker en état CLOSED")
def circuit_breaker_closed(app_context):
    app_context["circuit_breaker_open"] = False


@given(parsers.parse("{count} utilisateurs avec username contenant \"{query}\""))
def seed_users(count, query, app_context, mock_db_session):
    users = []
    for i in range(count):
        user = MagicMock(spec=User)
        user.id = i + 1
        user.username = f"{query}_{i}"
        user.full_name = f"User {query} {i}"
        user.is_active = True
        user.documents = []
        users.append(user)
    app_context["seeded_users"] = users
    app_context["seeded_users_query"] = query


@given(parsers.parse("{count} documents avec titre contenant \"{query}\""))
def seed_documents(count, query, app_context, mock_db_session):
    docs = []
    for i in range(count):
        doc = MagicMock(spec=Document)
        doc.id = i + 1
        doc.title = f"Document {query} {i}"
        doc.created_at = MagicMock()
        doc.created_at.isoformat.return_value = "2024-01-01T00:00:00+00:00"
        docs.append(doc)
    app_context["seeded_documents"] = docs
    app_context["seeded_documents_query"] = query


@given(parsers.parse("un utilisateur avec id={user_id} et username \"{username}\""))
def seed_single_user(user_id, username, app_context, mock_db_session):
    user = MagicMock(spec=User)
    user.id = int(user_id)
    user.username = username
    user.full_name = "Test User"
    user.is_active = True
    user.documents = []
    app_context["seeded_single_user"] = user


@when(parsers.parse('je recherche "{query}" avec page={page} et page_size={page_size}'))
def search_query(query, page, page_size, app_context, client_sync):
    response = client_sync.get(
        "/api/v1/search",
        params={"q": query, "page": int(page), "page_size": int(page_size)},
    )
    app_context["last_response"] = response


@when('je recherche "" avec page=1 et page_size=10')
def search_empty_query(app_context, client_sync):
    response = client_sync.get(
        "/api/v1/search",
        params={"q": "", "page": 1, "page_size": 10},
    )
    app_context["last_response"] = response


@when(parsers.parse("je recherche une chaîne de {length} caractères avec page=1 et page_size=10"))
def search_long_query(length, app_context, client_sync):
    response = client_sync.get(
        "/api/v1/search",
        params={"q": "a" * int(length), "page": 1, "page_size": 10},
    )
    app_context["last_response"] = response


@when(parsers.parse("je récupère l'utilisateur avec id={user_id}"))
def get_user_by_id(user_id, app_context, client_sync):
    response = client_sync.get(f"/api/v1/users/{user_id}")
    app_context["last_response"] = response


@when(parsers.parse("j'exécute {count} recherches consécutives pour \"{query}\""))
def consecutive_searches(count, query, app_context, client_sync):
    latencies = []
    responses = []
    import time

    for _ in range(int(count)):
        start = time.monotonic()
        response = client_sync.get(
            "/api/v1/search",
            params={"q": query, "page": 1, "page_size": 10},
        )
        elapsed_ms = (time.monotonic() - start) * 1000
        latencies.append(elapsed_ms)
        responses.append(response)

    app_context["last_responses"] = responses
    app_context["latencies"] = latencies


@then(parsers.parse("le statut HTTP est {status:d}"))
def assert_status(status, app_context):
    response = app_context["last_response"]
    assert response.status_code == status


@then(parsers.parse("le statut HTTP de chaque requête est {status:d}"))
def assert_all_statuses(status, app_context):
    for response in app_context["last_responses"]:
        assert response.status_code == status


@then(parsers.parse('le champ "{field}" est égal à {expected}'))
def assert_field_equals(field, expected, app_context):
    data = app_context["last_response"].json()
    actual = data.get(field)
    assert str(actual) == expected


@then(parsers.parse('le champ "{field}" contient "{substring}"'))
def assert_field_contains(field, substring, app_context):
    data = app_context["last_response"].json()
    actual = str(data.get(field, ""))
    assert substring in actual


@then(parsers.parse('le champ "{field}" contient {count:d} éléments'))
def assert_field_count(field, count, app_context):
    data = app_context["last_response"].json()
    actual = data.get(field, [])
    assert len(actual) == count


@then(parsers.parse("le champ \"{field}\" est inférieur à {threshold:f}"))
def assert_field_less_than(field, threshold, app_context):
    data = app_context["last_response"].json()
    actual = data.get(field, 0)
    assert actual < threshold


@then(parsers.parse("le champ \"{field}\" est supérieur ou égal à {threshold:d}"))
def assert_field_greater_or_equal(field, threshold, app_context):
    data = app_context["last_response"].json()
    actual = data.get(field, 0)
    assert actual >= threshold


@then("la latence P50 est inférieure à 50ms")
def assert_p50_latency(app_context):
    latencies = sorted(app_context["latencies"])
    p50 = latencies[len(latencies) // 2]
    assert p50 < 50, f"P50 latency {p50:.0f}ms exceeds 50ms"


@then("la latence P95 est inférieure à 100ms")
def assert_p95_latency(app_context):
    latencies = sorted(app_context["latencies"])
    idx = int(len(latencies) * 0.95)
    p95 = latencies[min(idx, len(latencies) - 1)]
    assert p95 < 100, f"P95 latency {p95:.0f}ms exceeds 100ms"
