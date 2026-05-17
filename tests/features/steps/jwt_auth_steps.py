import pytest
from datetime import datetime, timedelta, timezone
from pytest_bdd import scenarios, given, when, then, parsers
from src.auth.jwt import create_access_token, decode_token
from src.core.config import Settings
from fastapi import HTTPException
import jwt

pytest_plugins = ["tests.features.conftest"]

scenarios("jwt_auth.feature")


@given("une clé secrète JWT valide de 32 caractères minimum")
def valid_jwt_key(app_context):
    app_context["jwt_secret"] = "a" * 32


@given("un algorithme RS256 configuré")
def rs256_algorithm(app_context):
    app_context["jwt_algorithm"] = "RS256"


@when(parsers.parse('je crée un token avec payload {payload}'))
def create_token(payload, app_context):
    import ast
    payload_dict = ast.literal_eval(payload)
    token = create_access_token(payload_dict)
    app_context["token"] = token


@when(parsers.parse("je crée un token avec expires_delta={seconds} seconde"))
def create_expired_token(seconds, app_context):
    delta = timedelta(seconds=int(seconds))
    token = create_access_token({"sub": "user"}, expires_delta=delta)
    app_context["token"] = token


@when("je crée un token avec nbf dans 1 heure")
def create_future_nbf_token(app_context):
    from src.auth.jwt import settings
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=1)
    token = jwt.encode(
        {"sub": "user", "exp": future + timedelta(hours=2), "iat": now, "nbf": future},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    app_context["token"] = token


@when(parsers.parse('je décode le token "{token}"'))
def decode_token_step(token, app_context):
    try:
        decoded = decode_token(token)
        app_context["decoded"] = decoded
        app_context["decode_error"] = None
    except HTTPException as e:
        app_context["decoded"] = None
        app_context["decode_error"] = e


@when("je configure JWT_SECRET_KEY avec \"short\"")
def configure_short_key(app_context):
    app_context["short_key"] = "short"


@then("le token est une chaîne non vide")
def assert_token_not_empty(app_context):
    assert isinstance(app_context["token"], str)
    assert len(app_context["token"]) > 0


@then(parsers.parse('le champ "{field}" est égal à {expected}'))
def assert_decoded_field(field, expected, app_context):
    decoded = app_context["decoded"]
    assert decoded is not None
    assert str(decoded.get(field)) == expected


@then(parsers.parse('le champ "{field}" est présent'))
def assert_field_present(field, app_context):
    decoded = app_context["decoded"]
    assert decoded is not None
    assert field in decoded


@then(parsers.parse("le décodage du token lève HTTPException {status:d}"))
def assert_http_exception(status, app_context):
    error = app_context.get("decode_error")
    assert error is not None
    assert isinstance(error, HTTPException)
    assert error.status_code == status


@then(parsers.parse('le message est "{expected}"'))
def assert_error_message(expected, app_context):
    error = app_context.get("decode_error")
    assert error is not None
    assert error.detail == expected


@then("le message d'erreur ne contient pas \"expired\"")
def assert_no_expired_leak(app_context):
    error = app_context.get("decode_error")
    assert error is not None
    assert "expired" not in error.detail.lower()


@then("le message d'erreur ne contient pas \"signature\"")
def assert_no_signature_leak(app_context):
    error = app_context.get("decode_error")
    assert error is not None
    assert "signature" not in error.detail.lower()


@then("une erreur ValidationError est levée")
def assert_validation_error(app_context):
    from pydantic import ValidationError
    from src.core.config import Settings
    import os

    os.environ["JWT_SECRET_KEY"] = "short"
    os.environ["DATABASE_URL"] = "postgresql+asyncpg://u:p@h/d"
    os.environ["REDIS_URL"] = "redis://localhost:6379/0"

    try:
        Settings()
        assert False, "ValidationError should have been raised"
    except ValidationError as e:
        app_context["validation_error"] = e
    finally:
        del os.environ["JWT_SECRET_KEY"]


@then(parsers.parse('le message contient "{substring}"'))
def assert_validation_message(substring, app_context):
    error = app_context.get("validation_error")
    assert error is not None
    assert substring in str(error)
