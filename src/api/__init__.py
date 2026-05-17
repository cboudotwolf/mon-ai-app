from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from src.core.config import get_settings
from src.core.database import init_db, close_db
from src.observability.tracer import setup_tracing
from src.observability.metrics import setup_metrics
from src.api.routers import health_router
from src.api.routers.search import router as search_router
from src.api.routers.chat import router as chat_router
from src.cache.response_cache import ResponseCache

_response_cache: ResponseCache | None = None


def get_response_cache() -> ResponseCache:
    global _response_cache
    if _response_cache is None:
        _response_cache = ResponseCache(default_ttl=300)
    return _response_cache


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    setup_tracing()
    yield
    await close_db()
    global _response_cache
    if _response_cache:
        await _response_cache.close()
        _response_cache = None


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if settings.debug else None,  # SECURITY: disable Swagger in production
        redoc_url="/redoc" if settings.debug else None,  # SECURITY: disable ReDoc in production
    )

    # SECURITY A01: restrict CORS to explicit origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    setup_metrics(app)

    app.include_router(health_router, prefix="/api/v1")
    app.include_router(search_router, prefix="/api/v1")
    app.include_router(chat_router, prefix="/api/v1")

    return app
