from __future__ import annotations

import asyncio
from dataclasses import dataclass

from sqlalchemy import select

from backend.app.config import Settings
from backend.app.database import Database
from backend.app.errors import AppError
from backend.app.models import IndexMetadata
from backend.app.services.ollama import OllamaClient
from backend.app.services.vector_store import VectorStore


@dataclass(frozen=True)
class IndexFingerprint:
    model: str
    digest: str
    dimension: int
    chunking_version: str


class IndexCoordinator:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        ollama: OllamaClient,
        vectors: VectorStore,
    ) -> None:
        self.settings = settings
        self.database = database
        self.ollama = ollama
        self.vectors = vectors
        self._lock = asyncio.Lock()
        self._cached: IndexFingerprint | None = None

    async def current_fingerprint(self) -> IndexFingerprint:
        info = await self.ollama.model_info(self.settings.embedding_model)
        embeddings = await self.ollama.embed(["dimension probe"])
        if not embeddings or not embeddings[0]:
            raise AppError(503, "embedding_failed", "Embedding model returned no vector")
        return IndexFingerprint(
            model=self.settings.embedding_model,
            digest=str(info.get("digest") or self.settings.embedding_model),
            dimension=len(embeddings[0]),
            chunking_version=self.settings.chunking_version,
        )

    async def ensure_compatible(self) -> IndexFingerprint:
        async with self._lock:
            if self._cached is not None:
                return self._cached
            fingerprint = await self.current_fingerprint()
            with self.database.session_factory() as session:
                metadata = session.scalar(select(IndexMetadata).limit(1))
                if metadata is None:
                    metadata = IndexMetadata(
                        id=1,
                        embedding_model=fingerprint.model,
                        embedding_digest=fingerprint.digest,
                        vector_dimension=fingerprint.dimension,
                        chunking_version=fingerprint.chunking_version,
                    )
                    session.add(metadata)
                    session.commit()
                else:
                    expected = (
                        metadata.embedding_model,
                        metadata.embedding_digest,
                        metadata.vector_dimension,
                        metadata.chunking_version,
                    )
                    actual = (
                        fingerprint.model,
                        fingerprint.digest,
                        fingerprint.dimension,
                        fingerprint.chunking_version,
                    )
                    if expected != actual:
                        raise AppError(
                            409,
                            "index_incompatible",
                            "The embedding model or chunking configuration changed. Run 'rag-assistant reindex'.",
                            {
                                "indexed_model": metadata.embedding_model,
                                "configured_model": fingerprint.model,
                            },
                        )
            await self.vectors.ensure_collection(fingerprint.dimension)
            self._cached = fingerprint
            return fingerprint

    def invalidate_cache(self) -> None:
        self._cached = None

