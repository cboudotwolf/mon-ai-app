from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator
from src.core.config import get_settings

settings = get_settings()


def setup_metrics(app: FastAPI) -> None:
    Instrumentator().instrument(app).expose(app, endpoint=settings.prometheus_metrics_path)
