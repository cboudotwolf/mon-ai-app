import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport, Client, Transport
from src.api import create_app
from src.api.models import User, Document
from src.cache.response_cache import ResponseCache
from src.core.database import get_db
import asyncio


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def app_context():
    return {}


@pytest.fixture
def mock_db_session():
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    return session


@pytest.fixture
def mock_cache():
    cache = MagicMock(spec=ResponseCache)
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()
    cache.invalidate = AsyncMock(return_value=0)
    cache.close = AsyncMock()
    return cache


@pytest.fixture
def mock_db_dependency(mock_db_session):
    async def override_get_db():
        yield mock_db_session

    return override_get_db


@pytest.fixture
def client_sync(app, mock_db_session, mock_cache):
    app.dependency_overrides[get_db] = lambda: mock_db_session

    class MockTransport(Transport):
        def __init__(self, app):
            self.app = app
            self.async_transport = ASGITransport(app=app)

        def handle_request(self, request):
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(
                    self.async_transport.handle_async_request(request)
                )
            finally:
                loop.close()

    with Client(transport=MockTransport(app), base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


@pytest.fixture
def client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def sample_user():
    user = MagicMock(spec=User)
    user.id = 1
    user.email = "test@example.com"
    user.username = "testuser"
    user.full_name = "Test User"
    user.is_active = True
    user.created_at = MagicMock()
    user.created_at.isoformat.return_value = "2024-01-01T00:00:00+00:00"
    user.updated_at = MagicMock()
    user.updated_at.isoformat.return_value = "2024-01-01T00:00:00+00:00"
    user.documents = []
    user.tags = []
    return user


@pytest.fixture
def sample_document():
    doc = MagicMock(spec=Document)
    doc.id = 1
    doc.title = "Test Document"
    doc.content = "Test content"
    doc.owner_id = 1
    doc.created_at = MagicMock()
    doc.created_at.isoformat.return_value = "2024-01-01T00:00:00+00:00"
    return doc


@pytest.fixture
def search_request():
    from src.api.schemas import SearchRequest
    return SearchRequest(q="test", page=1, page_size=10, include_documents=False)
