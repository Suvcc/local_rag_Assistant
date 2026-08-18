from __future__ import annotations

import asyncio
import logging
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from sqlalchemy import select, update

from backend.app.config import Settings
from backend.app.database import Database, Document, DocumentStatus
from backend.app.errors import AppError
from backend.app.services.ai import AIClient
from backend.app.services.vector_store import IndexCoordinator, VectorChunk, VectorStore


@dataclass(frozen=True)
class PdfInfo:
    page_count: int


@dataclass(frozen=True)
class TextChunk:
    page_number: int
    chunk_index: int
    text: str


def inspect_pdf(path: Path) -> PdfInfo:
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise AppError(400, "encrypted_pdf", "Password-protected PDFs are not supported")
            if document.page_count < 1:
                raise AppError(400, "empty_pdf", "The PDF does not contain any pages")
            return PdfInfo(page_count=document.page_count)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(400, "invalid_pdf", "The uploaded file is not a readable PDF") from exc


def _normalize_block(text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line)


def _split_page(text: str, settings: Settings) -> list[str]:
    target = settings.chunk_target_chars
    hard_max = settings.chunk_max_chars
    overlap = min(settings.chunk_overlap_chars, target // 2)
    if len(text) <= hard_max:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)
    separators = ("\n\n", ". ", "; ", ": ", " ")
    while start < length:
        if length - start <= hard_max:
            end = length
        else:
            preferred_end = min(start + target, length)
            lower_bound = start + max(target // 2, 1)
            end = -1
            window = text[lower_bound:preferred_end]
            for separator in separators:
                relative = window.rfind(separator)
                if relative >= 0:
                    candidate = lower_bound + relative + len(separator)
                    end = max(end, candidate)
            if end < lower_bound:
                extended_end = min(start + hard_max, length)
                extended = text[preferred_end:extended_end]
                boundary = extended.find(" ")
                end = preferred_end + boundary + 1 if boundary >= 0 else extended_end
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        next_start = max(end - overlap, start + 1)
        while next_start < end and not text[next_start].isspace():
            next_start += 1
        start = min(next_start, end)
    return chunks


def extract_chunks(path: Path, settings: Settings) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise AppError(400, "encrypted_pdf", "Password-protected PDFs are not supported")
            for page_index, page in enumerate(document):
                blocks = page.get_text("blocks", sort=True)
                paragraphs = [
                    normalized
                    for block in blocks
                    if len(block) >= 7 and block[6] == 0
                    if (normalized := _normalize_block(str(block[4])))
                ]
                page_text = "\n\n".join(paragraphs).strip()
                if not page_text:
                    continue
                for chunk_index, chunk in enumerate(_split_page(page_text, settings)):
                    chunks.append(
                        TextChunk(
                            page_number=page_index + 1,
                            chunk_index=chunk_index,
                            text=chunk,
                        )
                    )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(422, "pdf_extraction_failed", "Text extraction failed") from exc
    if not chunks:
        raise AppError(
            422,
            "no_extractable_text",
            "No extractable text was found. Image-only PDFs require OCR, which is outside v1.",
        )
    return chunks


logger = logging.getLogger(__name__)


class IngestionCancelled(Exception):
    pass


class IngestionManager:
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
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self._cancelled: set[str] = set()
        self._active_events: dict[str, asyncio.Event] = {}

    async def start(self) -> None:
        with self.database.session_factory() as session:
            session.execute(
                update(Document)
                .where(Document.status == DocumentStatus.PROCESSING.value)
                .values(status=DocumentStatus.QUEUED.value, error_message=None)
            )
            session.commit()
            queued = session.scalars(
                select(Document.id).where(Document.status == DocumentStatus.QUEUED.value)
            ).all()
            deleting = session.scalars(
                select(Document.id).where(Document.status == DocumentStatus.DELETING.value)
            ).all()
        for document_id in deleting:
            await self._delete_storage(document_id)
        for document_id in queued:
            self.enqueue(document_id)
        self._worker = asyncio.create_task(self._run(), name="pdf-ingestion-worker")

    async def stop(self) -> None:
        if self._worker is None:
            return
        self._worker.cancel()
        with suppress(asyncio.CancelledError):
            await self._worker
        self._worker = None

    def enqueue(self, document_id: str) -> None:
        self.queue.put_nowait(document_id)

    def enqueue_unindexed(self, knowledge_base_id: str) -> list[Document]:
        with self.database.session_factory() as session:
            documents = list(
                session.scalars(
                    select(Document).where(
                        Document.knowledge_base_id == knowledge_base_id,
                        Document.status == DocumentStatus.UNINDEXED.value,
                    )
                ).all()
            )
            for document in documents:
                document.status = DocumentStatus.QUEUED.value
                document.error_message = None
            session.commit()
        for document in documents:
            self.enqueue(document.id)
        return documents

    async def wait_until_idle(self) -> None:
        await self.queue.join()

    async def _run(self) -> None:
        while True:
            document_id = await self.queue.get()
            event = self._active_events.setdefault(document_id, asyncio.Event())
            try:
                await self._process(document_id)
            except IngestionCancelled:
                logger.info("ingestion_cancelled document_id=%s", document_id)
                await self.vectors.delete_document(document_id)
            except AppError as exc:
                logger.warning(
                    "ingestion_failed document_id=%s code=%s",
                    document_id,
                    exc.code,
                )
                self._mark_failed(document_id, exc.message)
                if exc.code != "index_incompatible":
                    await self._cleanup_failed_vectors(document_id)
            except Exception:
                logger.exception("ingestion_failed_unexpected document_id=%s", document_id)
                self._mark_failed(document_id, "Unexpected indexing failure")
                await self._cleanup_failed_vectors(document_id)
            finally:
                event.set()
                self._active_events.pop(document_id, None)
                self.queue.task_done()

    def _mark_failed(self, document_id: str, message: str) -> None:
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is not None and document.status != DocumentStatus.DELETING.value:
                document.status = DocumentStatus.FAILED.value
                document.error_message = message
                session.commit()

    async def _cleanup_failed_vectors(self, document_id: str) -> None:
        try:
            await self.vectors.delete_document(document_id)
        except Exception:
            logger.exception("ingestion_cleanup_failed document_id=%s", document_id)

    def _check_cancelled(self, document_id: str) -> None:
        if document_id in self._cancelled:
            raise IngestionCancelled
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is None or document.status == DocumentStatus.DELETING.value:
                raise IngestionCancelled

    def resolve_document_path(self, stored_path: str) -> Path:
        path = (self.settings.data_dir / stored_path).resolve()
        try:
            path.relative_to(self.settings.data_dir)
        except ValueError as exc:
            raise AppError(500, "invalid_storage_path", "Stored document path is unsafe") from exc
        return path

    async def _process(self, document_id: str) -> None:
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is None or document.status != DocumentStatus.QUEUED.value:
                return
            document.status = DocumentStatus.PROCESSING.value
            document.error_message = None
            session.commit()
            stored_path = document.stored_path
            original_name = document.original_name
            kb_id = document.knowledge_base_id
            file_hash = document.sha256

        self._check_cancelled(document_id)
        await self.coordinator.ensure_compatible()
        chunks = await asyncio.to_thread(
            extract_chunks,
            self.resolve_document_path(stored_path),
            self.settings,
        )
        self._check_cancelled(document_id)

        for offset in range(0, len(chunks), self.settings.embedding_batch_size):
            self._check_cancelled(document_id)
            batch = chunks[offset : offset + self.settings.embedding_batch_size]
            embeddings = await self.ollama.embed([chunk.text for chunk in batch])
            vector_chunks = [
                VectorChunk(
                    document_id=document_id,
                    document_name=original_name,
                    knowledge_base_id=kb_id,
                    file_hash=file_hash,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    text=chunk.text,
                    vector=embedding,
                )
                for chunk, embedding in zip(batch, embeddings, strict=True)
            ]
            await self.vectors.upsert(vector_chunks)

        self._check_cancelled(document_id)
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is None or document.status == DocumentStatus.DELETING.value:
                raise IngestionCancelled
            document.status = DocumentStatus.READY.value
            document.error_message = None
            session.commit()
        logger.info("ingestion_completed document_id=%s chunks=%s", document_id, len(chunks))

    async def delete_document(self, document_id: str) -> bool:
        self._cancelled.add(document_id)
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is None:
                self._cancelled.discard(document_id)
                return False
            document.status = DocumentStatus.DELETING.value
            session.commit()
        event = self._active_events.get(document_id)
        if event is not None:
            await event.wait()
        try:
            await self._delete_storage(document_id)
        finally:
            self._cancelled.discard(document_id)
        return True

    async def _delete_storage(self, document_id: str) -> None:
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is None:
                return
            stored_path = document.stored_path
        await self.vectors.delete_document(document_id)
        path = self.resolve_document_path(stored_path)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise AppError(500, "file_delete_failed", "The stored PDF could not be deleted") from exc
        with self.database.session_factory() as session:
            document = session.get(Document, document_id)
            if document is not None:
                session.delete(document)
                session.commit()
