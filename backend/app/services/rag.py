from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError, model_validator
from sqlalchemy import func, select

from backend.app.config import Settings
from backend.app.database import Database, Document, DocumentStatus, KnowledgeBase
from backend.app.errors import AppError
from backend.app.schemas import ChatQuery, ChatResponse, Citation, GroundedBlock
from backend.app.services.ai import AIClient
from backend.app.services.vector_store import IndexCoordinator, SearchResult, VectorStore


class GeneratedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    source_ids: list[str]

    @model_validator(mode="after")
    def validate_content(self) -> GeneratedBlock:
        if not self.text.strip():
            raise ValueError("Grounded block text cannot be empty")
        if not self.source_ids:
            raise ValueError("Grounded block must contain at least one source ID")
        return self


class GeneratedAnswer(BaseModel):
    """OpenAI-compatible root object with mode-specific rules enforced locally."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["grounded", "mixed", "general"]
    grounded_blocks: list[GeneratedBlock]
    general_knowledge: str | None

    @model_validator(mode="after")
    def validate_mode(self) -> GeneratedAnswer:
        has_general_knowledge = bool(self.general_knowledge and self.general_knowledge.strip())
        if self.mode == "grounded" and (not self.grounded_blocks or self.general_knowledge is not None):
            raise ValueError("Grounded response has invalid sections")
        if self.mode == "mixed" and (not self.grounded_blocks or not has_general_knowledge):
            raise ValueError("Mixed response must include grounded blocks and general knowledge")
        if self.mode == "general" and (self.grounded_blocks or not has_general_knowledge):
            raise ValueError("General response must contain only general knowledge")
        return self


GENERATED_ANSWER_ADAPTER = TypeAdapter(GeneratedAnswer)
ANSWER_SCHEMA: dict[str, Any] = GENERATED_ANSWER_ADAPTER.json_schema()


class RagService:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        ollama: AIClient,
        vectors: VectorStore,
        coordinator: IndexCoordinator,
    ) -> None:
        self.settings = settings
        self.database = database
        self.ollama = ollama
        self.vectors = vectors
        self.coordinator = coordinator

    async def answer(
        self,
        query: ChatQuery,
        *,
        debug: dict[str, Any] | None = None,
    ) -> ChatResponse:
        with self.database.session_factory() as session:
            kb = session.get(KnowledgeBase, query.knowledge_base_id)
            if kb is None:
                raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")
            ready_count = session.scalar(
                select(func.count(Document.id)).where(
                    Document.knowledge_base_id == kb.id,
                    Document.status == DocumentStatus.READY.value,
                )
            )
        if not ready_count:
            raise AppError(409, "knowledge_base_empty", "No indexed documents are ready")

        await self.coordinator.ensure_compatible()
        standalone_query = await self._standalone_query(query)
        embedding_text = (
            f"Instruct: {self.settings.prompts.retrieval_instruction}\n"
            f"Query: {standalone_query}"
        )
        query_vector = (await self.ollama.embed([embedding_text]))[0]
        sources = await self.vectors.search(
            query.knowledge_base_id,
            query_vector,
            self.settings.retrieval_limit,
            self.settings.relevance_threshold,
        )
        if debug is not None:
            debug.update(
                standalone_query=standalone_query,
                retrieved_sources=[
                    {
                        "source_id": source.source_id,
                        "score": source.score,
                        "document_name": source.document_name,
                        "page_number": source.page_number,
                        "text": source.text,
                    }
                    for source in sources
                ],
            )
        generated = await self._generate(query.question, query.history, sources, debug=debug)
        return self._resolve(generated, standalone_query, sources)

    async def _standalone_query(self, query: ChatQuery) -> str:
        if not query.history:
            return query.question
        history = query.history[-8:]
        transcript = "\n".join(f"{item.role}: {item.content}" for item in history)
        prompt = (
            f"{self.settings.prompts.standalone_query_instruction}\n\n"
            f"Conversation:\n{transcript}\n\nCurrent question: {query.question}"
        )
        rewritten = await self.ollama.chat(
            [{"role": "user", "content": prompt}],
            max_tokens=160,
        )
        return rewritten.strip().strip('"')[:2000] or query.question

    async def _generate(
        self,
        question: str,
        history,
        sources: list[SearchResult],
        *,
        debug: dict[str, Any] | None = None,
    ) -> GeneratedAnswer:
        source_text = "\n\n".join(
            (
                f"[{source.source_id}] Document: {source.document_name}; "
                f"physical page: {source.page_number}\n{source.text}"
            )
            for source in sources
        ) or "No document sources passed the relevance threshold."
        history_text = "\n".join(
            f"{item.role}: {item.content}" for item in history[-8:]
        ) or "No previous conversation."
        system = (
            f"{self.settings.prompts.answer_system}\nReturn JSON matching this schema:\n"
            f"{json.dumps(ANSWER_SCHEMA, ensure_ascii=False)}"
        )
        user = (
            f"Conversation context:\n{history_text}\n\nQuestion:\n{question}\n\n"
            f"Retrieved sources:\n{source_text}"
        )
        last_error: Exception | None = None
        for attempt in range(3):
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            if attempt:
                messages.append(
                    {
                        "role": "user",
                        "content": self.settings.prompts.repair_instruction,
                    }
                )
            max_tokens = self.settings.generation_max_tokens
            attempt_debug: dict[str, Any] | None = None
            if debug is not None:
                attempt_debug = {
                    "attempt": attempt + 1,
                    "max_tokens": max_tokens,
                }
                debug.setdefault("generation_attempts", []).append(attempt_debug)
            chat_options: dict[str, Any] = {
                "output_schema": ANSWER_SCHEMA,
                "max_tokens": max_tokens,
            }
            if attempt_debug is not None:
                chat_options["response_metadata"] = attempt_debug
            raw = await self.ollama.chat(messages, **chat_options)
            if attempt_debug is not None:
                attempt_debug["raw_output"] = raw
            try:
                generated = GENERATED_ANSWER_ADAPTER.validate_json(raw)
                self._validate_generated(generated, sources)
                if attempt_debug is not None:
                    attempt_debug["validation_error"] = None
                return generated
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = exc
                if attempt_debug is not None:
                    attempt_debug["validation_error"] = str(exc)
        raise AppError(
            502,
            "invalid_model_response",
            "The local model did not return a verifiable answer",
        ) from last_error

    @staticmethod
    def _validate_generated(answer: GeneratedAnswer, sources: list[SearchResult]) -> None:
        if answer.mode not in {"grounded", "mixed", "general"}:
            raise ValueError("Invalid answer mode")
        allowed = {source.source_id for source in sources}
        for block in answer.grounded_blocks:
            if not block.source_ids or not set(block.source_ids).issubset(allowed):
                raise ValueError("Grounded block contains missing or unknown citations")
        if answer.mode == "grounded" and (not answer.grounded_blocks or answer.general_knowledge):
            raise ValueError("Grounded response has invalid sections")
        if answer.mode == "general" and answer.grounded_blocks:
            raise ValueError("General response cannot contain grounded blocks")
        if answer.mode in {"mixed", "general"} and not answer.general_knowledge:
            raise ValueError("Mixed/general response must include general knowledge")

    @staticmethod
    def _resolve(
        generated: GeneratedAnswer,
        standalone_query: str,
        sources: list[SearchResult],
    ) -> ChatResponse:
        source_map = {source.source_id: source for source in sources}
        blocks = [
            GroundedBlock(
                text=block.text,
                citations=[
                    Citation(
                        document_id=source_map[source_id].document_id,
                        document_name=source_map[source_id].document_name,
                        page_number=source_map[source_id].page_number,
                    )
                    for source_id in dict.fromkeys(block.source_ids)
                ],
            )
            for block in generated.grounded_blocks
        ]
        return ChatResponse(
            mode=generated.mode,
            standalone_query=standalone_query,
            grounded_blocks=blocks,
            general_knowledge=generated.general_knowledge,
        )
