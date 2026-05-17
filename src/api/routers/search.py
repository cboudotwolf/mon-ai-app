import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_db
from src.api.schemas import SearchRequest, SearchResponse
from src.api.services.search import UserService
from src.cache.response_cache import ResponseCache

router = APIRouter()
logger = logging.getLogger("monai.routers.search")


def get_cache() -> ResponseCache:
    from src.api import get_response_cache
    return get_response_cache()


@router.get("/search", response_model=SearchResponse)
async def search(
    q: str = Query(min_length=1, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    include_documents: bool = False,
    db: AsyncSession = Depends(get_db),
    cache: ResponseCache = Depends(get_cache),
) -> SearchResponse:
    request = SearchRequest(q=q, page=page, page_size=page_size, include_documents=include_documents)
    service = UserService(db=db, cache=cache)
    return await service.search(request)


@router.get("/users/{user_id}")
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    cache: ResponseCache = Depends(get_cache),
) -> dict:
    service = UserService(db=db, cache=cache)
    user = await service.get_user_by_id(user_id)
    if user is None:
        from fastapi import HTTPException, status
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user.to_dict(include_docs=True)
