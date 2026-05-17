from pydantic import BaseModel, Field
from datetime import datetime, timezone
from typing import Any, Literal


class HealthResponse(BaseModel):
    status: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    version: str = "0.1.0"


class ErrorResponse(BaseModel):
    detail: str
    status_code: int


class UserBase(BaseModel):
    id: int
    username: str
    full_name: str | None = None
    is_active: bool


class UserDetail(UserBase):
    created_at: datetime


class UserWithDocuments(UserDetail):
    documents: list[dict[str, Any]] = Field(default_factory=list)


class DocumentSummary(BaseModel):
    id: int
    title: str
    created_at: datetime


class SearchResponse(BaseModel):
    query: str
    total: int
    users: list[UserBase] = Field(default_factory=list)
    documents: list[DocumentSummary] = Field(default_factory=list)
    cache_hit: bool = False
    latency_ms: float = 0.0


class SearchRequest(BaseModel):
    q: str = Field(min_length=1, max_length=200)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    include_documents: bool = False


# ---------------------------------------------------------------------------
# Chat schemas
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    """Single chat message in OpenAI format.

    ``role`` is validated as a Literal to prevent injection of arbitrary
    role values towards the OpenAI API (SECURITY A03).
    """

    role: Literal["system", "user", "assistant"] = "user"
    content: str = Field(min_length=1, max_length=8192)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(
        min_length=1,
        max_length=50,  # hard cap to avoid prompt-stuffing abuse
        description="Conversation history in OpenAI message format",
    )
    model: str | None = Field(
        default=None,
        description="Override default model (e.g. gpt-4o). Null = use server default.",
    )
    max_tokens: int | None = Field(default=None, ge=1, le=4096)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    stream: bool = Field(
        default=False,
        description="If true, the endpoint returns a Server-Sent Events stream.",
    )


class ChatResponse(BaseModel):
    """Non-streaming chat response."""

    content: str
    model: str
    usage: dict[str, int] = Field(default_factory=dict)
    latency_ms: float = 0.0
    cache_hit: bool = False
