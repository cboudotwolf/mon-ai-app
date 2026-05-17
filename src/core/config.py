from pydantic_settings import BaseSettings
from pydantic import field_validator
from functools import lru_cache
import logging

logger = logging.getLogger("monai.config")


class Settings(BaseSettings):
    app_name: str = "mon-ai-app"
    app_env: str = "development"
    debug: bool = False

    database_url: str
    database_pool_size: int = 5
    database_max_overflow: int = 10

    redis_url: str
    redis_max_connections: int = 10

    jwt_secret_key: str
    jwt_algorithm: str = "RS256"  # SECURITY A02: RS256 preferred over HS256
    jwt_expiration_minutes: int = 30

    otel_exporter_endpoint: str = "http://jaeger:4317"
    otel_service_name: str = "mon-ai-app"

    prometheus_metrics_path: str = "/metrics"

    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60

    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_recovery_timeout: int = 30
    circuit_breaker_success_threshold: int = 3

    # SECURITY A01: explicit CORS origins
    cors_allowed_origins: str = ""

    # OPTIM 1: cache TTLs
    cache_default_ttl: int = 300
    cache_search_ttl: int = 60

    # OpenAI settings
    openai_api_key: str = ""  # SECURITY A02: empty in dev, required in production
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_max_tokens: int = 1024
    openai_temperature: float = 0.7
    openai_timeout_seconds: float = 30.0
    openai_base_url: str = "https://api.openai.com/v1"  # override for Azure or local proxies

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "forbid"}  # SECURITY A05: reject unknown vars

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_key_length(cls, v: str) -> str:
        # SECURITY A02: enforce minimum key length
        if len(v) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return v

    def assert_production_ready(self) -> None:
        """SECURITY A02: blocking assertion - call at startup in production.

        Ensures secrets are set before the app accepts traffic.
        Raises AssertionError (process crash) rather than a soft HTTP error
        so the missing config is immediately visible in container logs.
        """
        if self.app_env == "production":
            assert self.openai_api_key, (
                "OPENAI_API_KEY must be set in production. "
                "Set APP_ENV=development to bypass this check."
            )
            logger.info("Production readiness check passed")

    @field_validator("cors_allowed_origins")
    @classmethod
    def parse_cors_origins(cls, v: str) -> list[str]:
        if not v:
            return []
        return [origin.strip() for origin in v.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.assert_production_ready()
    return settings
