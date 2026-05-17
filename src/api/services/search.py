import asyncio
import logging
import time
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
import httpx
from src.api.models import User, Document
from src.api.schemas import SearchRequest, SearchResponse, UserBase, DocumentSummary
from src.core.circuit_breaker import CircuitBreaker, CircuitBreakerError
from src.cache.response_cache import ResponseCache, cached

logger = logging.getLogger("monai.services")


class UserService:
    def __init__(self, db: AsyncSession, cache: ResponseCache | None = None) -> None:
        self.db = db
        self.cache = cache
        self._external_cb = CircuitBreaker(name="external_api", failure_threshold=3, recovery_timeout=30)

    async def get_user_by_id(self, user_id: int) -> User | None:
        # OPTIM 2: selectinload eager-loads documents in one query (no N+1)
        stmt = select(User).where(User.id == user_id).options(selectinload(User.documents), selectinload(User.tags))
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def search(self, request: SearchRequest) -> SearchResponse:
        start = time.monotonic()
        cache_key = f"search:{request.q}:{request.page}:{request.page_size}"

        # OPTIM 1: Check cache first
        if self.cache:
            cached_data = await self.cache.get(cache_key)
            if cached_data is not None:
                response = SearchResponse(**cached_data)
                response.cache_hit = True
                response.latency_ms = (time.monotonic() - start) * 1000
                return response

        # OPTIM 3: Parallelize independent queries with asyncio.gather()
        users_task = self._search_users(request.q, request.page, request.page_size)
        docs_task = self._search_documents(request.q, request.page, request.page_size)
        enrichment_task = self._enrich_with_external_data(request.q)

        users, docs, enrichment = await asyncio.gather(users_task, docs_task, enrichment_task, return_exceptions=True)

        if isinstance(enrichment, Exception):
            logger.warning("External enrichment failed, returning partial results: %s", enrichment)
            enrichment = {}

        user_list = users if isinstance(users, list) else []
        doc_list = docs if isinstance(docs, list) else []

        total = len(user_list) + len(doc_list)

        # OPTIM 4: Selective serialization - only needed fields
        user_dicts = [UserBase.model_validate(u).model_dump() for u in user_list]
        doc_dicts = [DocumentSummary.model_validate(d).model_dump() for d in doc_list]

        result_data = {
            "query": request.q,
            "total": total,
            "users": user_dicts,
            "documents": doc_dicts,
            "cache_hit": False,
            "latency_ms": 0.0,
        }

        # OPTIM 1: Cache the result
        if self.cache:
            await self.cache.set(cache_key, result_data, ttl=60)

        response = SearchResponse(**result_data)
        response.latency_ms = (time.monotonic() - start) * 1000
        return response

    async def _search_users(self, query: str, page: int, page_size: int) -> list[User]:
        # OPTIM 2: Single query with index-backed WHERE + LIMIT/OFFSET
        offset = (page - 1) * page_size
        stmt = (
            select(User)
            .where(User.username.ilike(f"%{query}%") | User.full_name.ilike(f"%{query}%"))
            .where(User.is_active == True)
            .offset(offset)
            .limit(page_size)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _search_documents(self, query: str, page: int, page_size: int) -> list[Document]:
        offset = (page - 1) * page_size
        stmt = (
            select(Document)
            .where(Document.title.ilike(f"%{query}%"))
            .offset(offset)
            .limit(page_size)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _enrich_with_external_data(self, query: str) -> dict[str, Any]:
        # OPTIM 5: Circuit breaker + timeout on external service
        async def _call_external():
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"https://external-api.example.com/enrich?q={query}")
                resp.raise_for_status()
                return resp.json()

        try:
            return await self._external_cb.call(_call_external)
        except CircuitBreakerError:
            logger.warning("External API circuit breaker OPEN, skipping enrichment")
            return {"fallback": True}
        except httpx.TimeoutException:
            logger.warning("External API timeout")
            return {}
        except httpx.HTTPError as e:
            logger.warning("External API error: %s", e)
            return {}
