from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sqlalchemy import select

from backend.app.config import Settings
from backend.app.database import Database, IndexMetadata
from backend.app.errors import AppError
from backend.app.services.ai import AIClient


@dataclass(frozen=True)
class VectorChunk:
    document_id: str
    document_name: str
    knowledge_base_id: str
    file_hash: str
    page_number: int
    chunk_index: int
    text: str
    vector: list[float]


@dataclass(frozen=True)
class SearchResult:
    source_id: str
    score: float
    document_id: str
    document_name: str
    page_number: int
    text: str


@dataclass(frozen=True)
class StoredEmbedding:
    vector: list[float]
    document_id: str
    document_name: str
    page_number: int
    chunk_index: int
    text: str


@dataclass(frozen=True)
class IndexFingerprint:
    model: str
    digest: str
    dimension: int
    chunking_version: str


class IndexCoordinator:
    def __init__(self, settings: Settings, database: Database, ai: AIClient, vectors: VectorStore):
        self.settings, self.database, self.ai, self.vectors = settings, database, ai, vectors
        self._lock = asyncio.Lock()
        self._cached: IndexFingerprint | None = None

    async def current_fingerprint(self) -> IndexFingerprint:
        identity = await self.ai.embedding_identity()
        raw = "|".join((identity.provider, identity.endpoint, identity.model, identity.revision))
        return IndexFingerprint(identity.model, hashlib.sha256(raw.encode()).hexdigest(), identity.dimension, self.settings.chunking_version)

    async def ensure_compatible(self) -> IndexFingerprint:
        async with self._lock:
            if self._cached is not None:
                return self._cached
            fingerprint = await self.current_fingerprint()
            with self.database.session_factory() as session:
                metadata = session.scalar(select(IndexMetadata).limit(1))
                actual = (fingerprint.model, fingerprint.digest, fingerprint.dimension, fingerprint.chunking_version)
                if metadata is None:
                    session.add(IndexMetadata(id=1, embedding_model=fingerprint.model, embedding_digest=fingerprint.digest, vector_dimension=fingerprint.dimension, chunking_version=fingerprint.chunking_version))
                    session.commit()
                elif (metadata.embedding_model, metadata.embedding_digest, metadata.vector_dimension, metadata.chunking_version) != actual:
                    identity = await self.ai.embedding_identity()
                    custom_legacy_chunking = any("RAG_CHUNK_" in warning for warning in self.settings.warnings)
                    legacy_is_proven = (
                        identity.provider == "ollama"
                        and not custom_legacy_chunking
                        and metadata.embedding_model == identity.model
                        and metadata.embedding_digest == identity.revision
                        and metadata.vector_dimension == identity.dimension
                        and metadata.chunking_version == self.settings.app.chunking.version
                        and self.settings.app.chunking.target_chars == 1500
                        and self.settings.app.chunking.max_chars == 2200
                        and self.settings.app.chunking.overlap_chars == 200
                    )
                    if legacy_is_proven:
                        metadata.embedding_digest = fingerprint.digest
                        metadata.chunking_version = fingerprint.chunking_version
                        session.commit()
                    else:
                        raise AppError(409, "index_incompatible", "The embedding model or chunking configuration changed. Run 'rag-assistant reindex'.", {"indexed_model": metadata.embedding_model, "configured_model": fingerprint.model})
            await self.vectors.ensure_collection(fingerprint.dimension)
            self._cached = fingerprint
            return fingerprint

    def invalidate_cache(self) -> None:
        self._cached = None


class VectorStore:
    collection_name = "document_chunks"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = QdrantClient(path=str(settings.vector_path))
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        await asyncio.to_thread(self.client.close)

    async def collection_exists(self) -> bool:
        return await asyncio.to_thread(self.client.collection_exists, self.collection_name)

    async def ensure_collection(self, dimension: int) -> None:
        async with self._lock:
            exists = await self.collection_exists()
            if not exists:
                await asyncio.to_thread(
                    self.client.create_collection,
                    collection_name=self.collection_name,
                    vectors_config=qmodels.VectorParams(
                        size=dimension,
                        distance=qmodels.Distance.COSINE,
                    ),
                )

    async def reset_collection(self, dimension: int | None = None) -> None:
        async with self._lock:
            if await self.collection_exists():
                await asyncio.to_thread(self.client.delete_collection, self.collection_name)
            if dimension:
                await asyncio.to_thread(
                    self.client.create_collection,
                    collection_name=self.collection_name,
                    vectors_config=qmodels.VectorParams(
                        size=dimension,
                        distance=qmodels.Distance.COSINE,
                    ),
                )

    @staticmethod
    def _point_id(chunk: VectorChunk) -> str:
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{chunk.document_id}:{chunk.page_number}:{chunk.chunk_index}",
            )
        )

    async def upsert(self, chunks: list[VectorChunk]) -> None:
        if not chunks:
            return
        points = [
            qmodels.PointStruct(
                id=self._point_id(chunk),
                vector=chunk.vector,
                payload={
                    "knowledge_base_id": chunk.knowledge_base_id,
                    "document_id": chunk.document_id,
                    "document_name": chunk.document_name,
                    "file_hash": chunk.file_hash,
                    "page_number": chunk.page_number,
                    "chunk_index": chunk.chunk_index,
                    "text": chunk.text,
                },
            )
            for chunk in chunks
        ]
        async with self._lock:
            try:
                await asyncio.to_thread(
                    self.client.upsert,
                    collection_name=self.collection_name,
                    points=points,
                    wait=True,
                )
            except ValueError as exc:
                raise AppError(
                    409,
                    "index_incompatible",
                    "Stored vector dimensions do not match the configured embedding model. "
                    "Stop the application and run 'Reset Local RAG Vector Index.cmd'.",
                ) from exc

    async def _delete_by_filter(self, key: str, value: str) -> None:
        if not await self.collection_exists():
            return
        selector = qmodels.FilterSelector(
            filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key=key,
                        match=qmodels.MatchValue(value=value),
                    )
                ]
            )
        )
        async with self._lock:
            await asyncio.to_thread(
                self.client.delete,
                collection_name=self.collection_name,
                points_selector=selector,
                wait=True,
            )

    async def delete_document(self, document_id: str) -> None:
        await self._delete_by_filter("document_id", document_id)

    async def delete_knowledge_base(self, knowledge_base_id: str) -> None:
        await self._delete_by_filter("knowledge_base_id", knowledge_base_id)

    async def embeddings_for_visualization(
        self,
        knowledge_base_id: str,
        ready_document_ids: list[str],
        limit: int,
    ) -> tuple[list[StoredEmbedding], int]:
        if not ready_document_ids or not await self.collection_exists():
            return [], 0
        query_filter = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="knowledge_base_id",
                    match=qmodels.MatchValue(value=knowledge_base_id),
                ),
                qmodels.FieldCondition(
                    key="document_id",
                    match=qmodels.MatchAny(any=ready_document_ids),
                ),
            ]
        )
        count_result = await asyncio.to_thread(
            self.client.count,
            collection_name=self.collection_name,
            count_filter=query_filter,
            exact=True,
        )
        records, _next_offset = await asyncio.to_thread(
            self.client.scroll,
            collection_name=self.collection_name,
            scroll_filter=query_filter,
            limit=limit,
            with_payload=True,
            with_vectors=True,
        )
        stored: list[StoredEmbedding] = []
        for record in records:
            payload: dict[str, Any] = record.payload or {}
            vector = record.vector
            if not isinstance(vector, list):
                continue
            stored.append(
                StoredEmbedding(
                    vector=[float(value) for value in vector],
                    document_id=str(payload.get("document_id", "")),
                    document_name=str(payload.get("document_name", "Unknown document")),
                    page_number=int(payload.get("page_number", 0)),
                    chunk_index=int(payload.get("chunk_index", 0)),
                    text=str(payload.get("text", "")),
                )
            )
        return stored, int(count_result.count)

    async def search(
        self,
        knowledge_base_id: str,
        vector: list[float],
        limit: int,
        score_threshold: float,
    ) -> list[SearchResult]:
        if not await self.collection_exists():
            return []
        query_filter = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="knowledge_base_id",
                    match=qmodels.MatchValue(value=knowledge_base_id),
                )
            ]
        )
        response = await asyncio.to_thread(
            self.client.query_points,
            collection_name=self.collection_name,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            score_threshold=score_threshold,
            with_payload=True,
        )
        results: list[SearchResult] = []
        for index, point in enumerate(response.points, start=1):
            payload: dict[str, Any] = point.payload or {}
            results.append(
                SearchResult(
                    source_id=f"S{index}",
                    score=float(point.score),
                    document_id=str(payload.get("document_id", "")),
                    document_name=str(payload.get("document_name", "Unknown document")),
                    page_number=int(payload.get("page_number", 0)),
                    text=str(payload.get("text", "")),
                )
            )
        return results
