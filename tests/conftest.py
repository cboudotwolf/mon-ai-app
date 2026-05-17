"""Shared pytest fixtures and configuration for all test suites.

Fixtures defined here are auto-discovered by pytest and available in all
test modules without explicit import.

Key responsibilities:
- Override ``get_settings()`` cache so unit tests use predictable values
  without requiring a real ``.env`` file.
- Provide a ``anyio_backend`` fixture for ``pytest-anyio`` compatibility.
- Export reusable mock factories (Redis, circuit breaker).
"""
import pytest
from unittest.mock import AsyncMock, patch
from functools import lru_cache


# ---------------------------------------------------------------------------
# Settings override
# ---------------------------------------------------------------------------

TEST_SETTINGS_OVERRIDES = {
    "app_env": "development",
    "debug": True,
    "database_url": "postgresql+asyncpg://test:test@localhost:5432/testdb",
    "database_pool_size": 2,
    "database_max_overflow": 2,
    "redis_url": "redis://localhost:6379/15",
    "redis_max_connections": 5,
    "jwt_secret_key": "test-secret-key-minimum-32-characters-long",
    "jwt_algorithm": "HS256",  # simpler for tests (no RSA key pair needed)
    "jwt_expiration_minutes": 30,
    "otel_exporter_endpoint": "http://localhost:4317",
    "otel_service_name": "mon-ai-app-test",
    "prometheus_metrics_path": "/metrics",
    "rate_limit_requests": 1000,
    "rate_limit_window_seconds": 60,
    "circuit_breaker_failure_threshold": 5,
    "circuit_breaker_recovery_timeout": 30,
    "circuit_breaker_success_threshold": 2,
    "cors_allowed_origins": "http://localhost:3000",
    "cache_default_ttl": 60,
    "cache_search_ttl": 30,
    # OpenAI: fake key is acceptable in dev mode (assert_production_ready skips it)
    "openai_api_key": "sk-test-fake-key-for-unit-tests-only",
    "openai_chat_model": "gpt-4o-mini",
    "openai_embedding_model": "text-embedding-3-small",
    "openai_max_tokens": 256,
    "openai_temperature": 0.7,
    "openai_timeout_seconds": 5.0,
    "openai_base_url": "https://api.openai.com/v1",
}


@pytest.fixture(autouse=True, scope="session")
def override_settings():
    """Session-scoped fixture that patches ``get_settings`` for all tests.

    ``autouse=True`` means every test gets this automatically.
    ``scope="session"`` avoids re-patching for each test (performance).

    The ``lru_cache`` on ``get_settings`` is cleared before patching so the
    test override takes effect even if production code already called it.
    """
    from src.core.config import get_settings, Settings

    get_settings.cache_clear()

    test_settings = Settings.model_construct(**TEST_SETTINGS_OVERRIDES)

    with patch("src.core.config.get_settings", return_value=test_settings):
        # Also patch the module-level ``settings`` singletons that are
        # imported at module load time in several src modules.
        with patch("src.api.services.openai_service.settings", test_settings):
            with patch("src.cache.semantic.settings", test_settings):
                with patch("src.cache.rate_limiter.settings", test_settings):
                    with patch("src.cache.response_cache.settings", test_settings):
                        with patch("src.core.circuit_breaker.settings", test_settings):
                            yield test_settings

    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Reusable mock factories
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_redis() -> AsyncMock:
    """A fully mocked async Redis client."""
    redis = AsyncMock()
    redis.scan.return_value = (0, [])
    redis.get.return_value = None
    redis.set.return_value = True
    redis.delete.return_value = 1
    pipeline = AsyncMock()
    pipeline.set.return_value = None
    pipeline.execute.return_value = [True, True]
    redis.pipeline.return_value = pipeline
    return redis


@pytest.fixture
def mock_db_session() -> AsyncMock:
    """A fully mocked SQLAlchemy AsyncSession."""
    session = AsyncMock()
    session.execute.return_value = AsyncMock(
        scalar_one_or_none=lambda: None,
        scalars=lambda: AsyncMock(all=lambda: []),
    )
    return session
