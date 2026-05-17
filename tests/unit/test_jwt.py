import pytest
from datetime import datetime, timedelta, timezone
import jwt
from src.auth.jwt import create_access_token, decode_token
from fastapi import HTTPException


def test_create_and_decode_token():
    payload = {"sub": "user123", "role": "admin"}
    token = create_access_token(payload)
    decoded = decode_token(token)
    assert decoded["sub"] == "user123"
    assert decoded["role"] == "admin"


def test_decode_invalid_token():
    with pytest.raises(HTTPException) as exc_info:
        decode_token("invalid.token.here")
    assert exc_info.value.status_code == 401


def test_token_contains_required_claims():
    # SECURITY A07: tokens must have exp, iat, nbf
    token = create_access_token({"sub": "user"})
    decoded = jwt.decode(token, options={"verify_signature": False})
    assert "exp" in decoded
    assert "iat" in decoded
    assert "nbf" in decoded


def test_expired_token_rejected():
    # SECURITY A07: expired tokens must fail
    payload = {"sub": "user"}
    token = create_access_token(payload, expires_delta=timedelta(seconds=-1))
    with pytest.raises(HTTPException, match="Token expired"):
        decode_token(token)


def test_nbf_future_token_rejected():
    # SECURITY A07: tokens with future nbf must fail
    from src.auth.jwt import settings
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    token = jwt.encode({"sub": "user", "exp": future + timedelta(hours=1), "iat": future, "nbf": future}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(HTTPException, match="not yet valid"):
        decode_token(token)


def test_error_message_no_leak():
    # SECURITY A07: error messages must not reveal why token failed
    with pytest.raises(HTTPException) as exc_info:
        decode_token("invalid.token.here")
    assert "expired" not in exc_info.value.detail.lower()
    assert exc_info.value.detail == "Invalid token"
