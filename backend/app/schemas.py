from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Knowledge base name cannot be blank")
        return value


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_at: datetime
    updated_at: datetime
    document_count: int = 0
    ready_document_count: int = 0


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    knowledge_base_id: str
    original_name: str
    sha256: str
    size_bytes: int
    page_count: int
    status: Literal["unindexed", "queued", "processing", "ready", "failed", "deleting"]
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class UploadResponse(BaseModel):
    documents: list[DocumentOut]


class ChatHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000)


class ChatQuery(BaseModel):
    knowledge_base_id: str
    question: str = Field(min_length=1, max_length=4_000)
    history: list[ChatHistoryItem] = Field(default_factory=list, max_length=8)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be blank")
        return value


class Citation(BaseModel):
    document_id: str
    document_name: str
    page_number: int


class GroundedBlock(BaseModel):
    text: str
    citations: list[Citation]


class ChatResponse(BaseModel):
    mode: Literal["grounded", "mixed", "general"]
    standalone_query: str
    grounded_blocks: list[GroundedBlock]
    general_knowledge: str | None = None


class EmbeddingVisualizationPoint(BaseModel):
    x: float
    y: float
    document_id: str
    document_name: str
    page_number: int
    chunk_index: int
    text_preview: str


class EmbeddingVisualizationOut(BaseModel):
    projection: Literal["tsne", "linear"]
    total_points: int
    displayed_points: int
    sampled: bool
    original_dimensions: int
    perplexity: float | None
    points: list[EmbeddingVisualizationPoint]


class ComponentHealth(BaseModel):
    status: Literal["ok", "unavailable", "incompatible"]
    detail: str | None = None
    provider: Literal["ollama", "openai_compatible"] | None = None
    model: str | None = None
    location: Literal["local", "external"] | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: ComponentHealth
    vector_index: ComponentHealth
    generation: ComponentHealth
    embedding: ComponentHealth
