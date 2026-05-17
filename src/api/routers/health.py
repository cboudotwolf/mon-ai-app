import logging
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from src.core.database import get_db
from src.api.schemas import HealthResponse
from datetime import datetime, timezone

router = APIRouter()
logger = logging.getLogger("monai.health")


@router.get("/health", response_model=HealthResponse)
async def health_check(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    # SECURITY A03: use text() wrapper to prevent SQL injection via parameterized queries
    await db.execute(text("SELECT 1"))
    return HealthResponse(status="healthy", timestamp=datetime.now(timezone.utc))


@router.get("/")
async def root() -> dict[str, str]:
    return {"message": "mon-ai-app is running"}
