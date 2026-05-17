import pytest
from pydantic import ValidationError
from src.core.config import get_settings


@pytest.fixture
def settings():
    return get_settings()


def test_settings_loads(settings):
    assert settings.app_name is not None
    assert settings.database_url is not None
    assert settings.redis_url is not None
    assert settings.jwt_secret_key is not None


def test_settings_rejects_unknown_fields(monkeypatch):
    # SECURITY A05: extra="forbid" must reject unknown env vars
    monkeypatch.setenv("UNKNOWN_FIELD", "value")
    with pytest.raises(ValidationError):
        from src.core.config import Settings
        Settings()


def test_jwt_secret_key_minimum_length(monkeypatch):
    # SECURITY A02: key must be >= 32 chars
    monkeypatch.setenv("JWT_SECRET_KEY", "short")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/d")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    from src.core.config import Settings
    with pytest.raises(ValidationError, match="at least 32"):
        Settings()


def test_cors_origins_empty_by_default(settings):
    assert settings.cors_allowed_origins == []


def test_cors_origins_parsed(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://a.com, https://b.com")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 32)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/d")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    from src.core.config import Settings
    s = Settings()
    assert s.cors_allowed_origins == ["https://a.com", "https://b.com"]
