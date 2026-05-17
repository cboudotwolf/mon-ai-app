from sqlalchemy.ext.asyncio import AsyncSession
from src.api.services.search import UserService
from src.api.services.chat_service import ChatBusinessService
from src.api.services.openai_service import ChatService, EmbeddingService


class BaseService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db


__all__ = [
    "BaseService",
    "UserService",
    "ChatBusinessService",
    "ChatService",
    "EmbeddingService",
]
