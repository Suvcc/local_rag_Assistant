from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Depends, FastAPI, File, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.config import Settings, endpoint_location, load_settings
from backend.app.database import (
    Database,
    Document,
    DocumentStatus,
    IndexMetadata,
    KnowledgeBase,
    new_uuid,
)
from backend.app.errors import AppError, app_error_handler
from backend.app.schemas import (
    ChatQuery,
    ChatResponse,
    ComponentHealth,
    DocumentOut,
    EmbeddingVisualizationOut,
    HealthResponse,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    UploadResponse,
)
from backend.app.services.ai import AIClient
from backend.app.services.documents import IngestionManager, inspect_pdf
from backend.app.services.embedding_visualization import project_embeddings
from backend.app.services.rag import RagService
from backend.app.services.vector_store import IndexCoordinator, VectorStore

logger = logging.getLogger(__name__)


def configure_logging(settings: Settings) -> RotatingFileHandler:
    root = logging.getLogger()
    resolved = str(settings.log_path.resolve())
    for existing in root.handlers:
        if getattr(existing, "_rag_path", None) == resolved:
            existing._rag_users = getattr(existing, "_rag_users", 1) + 1
            return existing
    handler = RotatingFileHandler(settings.log_path, maxBytes=settings.log_max_bytes, backupCount=settings.log_backup_count, encoding="utf-8")
    handler._rag_path, handler._rag_users = resolved, 1
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return handler


def release_logging(handler: RotatingFileHandler) -> None:
    handler._rag_users -= 1
    if handler._rag_users <= 0:
        logging.getLogger().removeHandler(handler)
        handler.close()


def _document_out(document: Document) -> DocumentOut:
    return DocumentOut.model_validate(document)


def create_app(settings: Settings | None = None, ai: AIClient | None = None) -> FastAPI:
    config = settings or load_settings()
    config.prepare_directories()
    database = Database(config)
    database.create_schema()
    vectors = VectorStore(config)
    ai_client = ai or AIClient(config)
    coordinator = IndexCoordinator(config, database, ai_client, vectors)
    ingestion = IngestionManager(config, database, ai_client, vectors, coordinator)
    rag = RagService(config, database, ai_client, vectors, coordinator)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log_handler = configure_logging(config)
        app.state.settings = config
        app.state.database = database
        app.state.vectors = vectors
        app.state.ai = ai_client
        app.state.coordinator = coordinator
        app.state.ingestion = ingestion
        app.state.rag = rag
        await ingestion.start()
        try:
            yield
        finally:
            await ingestion.stop()
            await vectors.close()
            await ai_client.close()
            database.close()
            release_logging(log_handler)

    app = FastAPI(title=config.app_name, version="0.1.0", lifespan=lifespan)
    app.add_exception_handler(AppError, app_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "The request is invalid",
                "details": jsonable_encoder(exc.errors()),
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        if not request.url.path.startswith("/api/"):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": "not_found" if exc.status_code == 404 else "http_error",
                "message": "Not found" if exc.status_code == 404 else str(exc.detail),
            },
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_session(request: Request):
        with request.app.state.database.session_factory() as session:
            yield session

    @app.get("/api/knowledge-bases", response_model=list[KnowledgeBaseOut])
    def list_knowledge_bases(session: Session = Depends(get_session)) -> list[KnowledgeBaseOut]:
        rows = session.execute(
            select(
                KnowledgeBase,
                func.count(Document.id),
                func.sum(
                    func.iif(Document.status == DocumentStatus.READY.value, 1, 0)
                ),
            )
            .outerjoin(Document)
            .group_by(KnowledgeBase.id)
            .order_by(KnowledgeBase.created_at.asc())
        ).all()
        return [
            KnowledgeBaseOut(
                id=kb.id,
                name=kb.name,
                created_at=kb.created_at,
                updated_at=kb.updated_at,
                document_count=int(total or 0),
                ready_document_count=int(ready or 0),
            )
            for kb, total, ready in rows
        ]

    @app.post("/api/knowledge-bases", response_model=KnowledgeBaseOut, status_code=201)
    def create_knowledge_base(
        payload: KnowledgeBaseCreate,
        session: Session = Depends(get_session),
    ) -> KnowledgeBaseOut:
        knowledge_base = KnowledgeBase(
            name=payload.name,
            name_normalized=payload.name.casefold(),
        )
        session.add(knowledge_base)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise AppError(409, "knowledge_base_exists", "A knowledge base with that name exists") from exc
        session.refresh(knowledge_base)
        return KnowledgeBaseOut(
            id=knowledge_base.id,
            name=knowledge_base.name,
            created_at=knowledge_base.created_at,
            updated_at=knowledge_base.updated_at,
        )

    @app.delete("/api/knowledge-bases/{knowledge_base_id}", status_code=204)
    async def delete_knowledge_base(knowledge_base_id: str, request: Request):
        with database.session_factory() as session:
            kb = session.get(KnowledgeBase, knowledge_base_id)
            if kb is None:
                raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")
            document_ids = session.scalars(
                select(Document.id).where(Document.knowledge_base_id == knowledge_base_id)
            ).all()
        for document_id in document_ids:
            await request.app.state.ingestion.delete_document(document_id)
        await request.app.state.vectors.delete_knowledge_base(knowledge_base_id)
        kb_directory = config.pdf_path / knowledge_base_id
        if kb_directory.exists():
            await asyncio.to_thread(shutil.rmtree, kb_directory, True)
        with database.session_factory() as session:
            kb = session.get(KnowledgeBase, knowledge_base_id)
            if kb is not None:
                session.delete(kb)
                session.commit()
        return None

    @app.get(
        "/api/knowledge-bases/{knowledge_base_id}/documents",
        response_model=list[DocumentOut],
    )
    def list_documents(
        knowledge_base_id: str,
        session: Session = Depends(get_session),
    ) -> list[DocumentOut]:
        if session.get(KnowledgeBase, knowledge_base_id) is None:
            raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")
        documents = session.scalars(
            select(Document)
            .where(Document.knowledge_base_id == knowledge_base_id)
            .order_by(Document.created_at.desc())
        ).all()
        return [_document_out(document) for document in documents]

    @app.post(
        "/api/knowledge-bases/{knowledge_base_id}/index",
        response_model=UploadResponse,
        status_code=202,
    )
    async def index_knowledge_base_documents(
        knowledge_base_id: str,
        request: Request,
    ) -> UploadResponse:
        with database.session_factory() as session:
            if session.get(KnowledgeBase, knowledge_base_id) is None:
                raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")
        documents = request.app.state.ingestion.enqueue_unindexed(knowledge_base_id)
        return UploadResponse(documents=[_document_out(document) for document in documents])

    @app.get(
        "/api/knowledge-bases/{knowledge_base_id}/embedding-visualization",
        response_model=EmbeddingVisualizationOut,
    )
    async def embedding_visualization(
        knowledge_base_id: str,
        limit: int | None = Query(default=None, ge=10, le=2000),
    ) -> EmbeddingVisualizationOut:
        effective_limit = limit or min(500, config.visualization_max_points)
        if effective_limit > config.visualization_max_points:
            raise AppError(
                400,
                "visualization_limit_exceeded",
                f"Visualization is limited to {config.visualization_max_points} points",
            )
        with database.session_factory() as session:
            if session.get(KnowledgeBase, knowledge_base_id) is None:
                raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")
            ready_document_ids = list(
                session.scalars(
                    select(Document.id).where(
                        Document.knowledge_base_id == knowledge_base_id,
                        Document.status == DocumentStatus.READY.value,
                    )
                ).all()
            )
        records, total_points = await vectors.embeddings_for_visualization(
            knowledge_base_id,
            ready_document_ids,
            effective_limit,
        )
        return await asyncio.to_thread(
            project_embeddings,
            records,
            total_points=total_points,
        )

    async def _save_upload(upload: UploadFile, destination: Path) -> tuple[int, str]:
        digest = hashlib.sha256()
        size = 0
        with destination.open("xb") as output:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > config.max_upload_bytes:
                    raise AppError(
                        413,
                        "file_too_large",
                        f"PDFs are limited to {config.max_upload_mb} MB",
                    )
                digest.update(chunk)
                output.write(chunk)
        if size < 5:
            raise AppError(400, "invalid_pdf", "The uploaded file is empty")
        with destination.open("rb") as source:
            if source.read(5) != b"%PDF-":
                raise AppError(400, "invalid_pdf_signature", "The file does not have a PDF signature")
        return size, digest.hexdigest()

    @app.post(
        "/api/knowledge-bases/{knowledge_base_id}/documents",
        response_model=UploadResponse,
        status_code=202,
    )
    async def upload_documents(
        knowledge_base_id: str,
        request: Request,
        files: list[UploadFile] = File(...),
    ) -> UploadResponse:
        if not files or len(files) > config.max_upload_batch:
            raise AppError(
                400,
                "invalid_upload_batch",
                f"Upload between 1 and {config.max_upload_batch} PDFs at once",
            )
        with database.session_factory() as session:
            if session.get(KnowledgeBase, knowledge_base_id) is None:
                raise AppError(404, "knowledge_base_not_found", "Knowledge base not found")

        staged: list[tuple[Path, str, int, str, int]] = []
        temporary_paths: set[Path] = set()
        moved_paths: set[Path] = set()
        documents: list[Document] = []
        committed = False
        seen_hashes: set[str] = set()
        try:
            for upload in files:
                filename = Path(upload.filename or "").name
                if not filename.lower().endswith(".pdf"):
                    raise AppError(400, "unsupported_file_type", "Only PDF files are supported")
                if upload.content_type not in {"application/pdf", "application/octet-stream", None}:
                    raise AppError(400, "unsupported_media_type", "Only application/pdf uploads are accepted")
                temp_path = config.temp_path / f"{new_uuid()}.upload"
                temporary_paths.add(temp_path)
                size, file_hash = await _save_upload(upload, temp_path)
                info = await asyncio.to_thread(inspect_pdf, temp_path)
                if file_hash in seen_hashes:
                    raise AppError(409, "duplicate_document", "The upload batch contains a duplicate PDF")
                seen_hashes.add(file_hash)
                staged.append((temp_path, filename, size, file_hash, info.page_count))

            with database.session_factory() as session:
                existing = session.scalar(
                    select(Document.id).where(
                        Document.knowledge_base_id == knowledge_base_id,
                        Document.sha256.in_(seen_hashes),
                    ).limit(1)
                )
                if existing:
                    raise AppError(409, "duplicate_document", "This PDF already exists in the knowledge base")

                destination_dir = config.pdf_path / knowledge_base_id
                destination_dir.mkdir(parents=True, exist_ok=True)
                for temp_path, filename, size, file_hash, page_count in staged:
                    document_id = new_uuid()
                    relative_path = Path("pdfs") / knowledge_base_id / f"{document_id}.pdf"
                    destination = config.data_dir / relative_path
                    os.replace(temp_path, destination)
                    temporary_paths.discard(temp_path)
                    moved_paths.add(destination)
                    document = Document(
                        id=document_id,
                        knowledge_base_id=knowledge_base_id,
                        original_name=filename,
                        stored_path=relative_path.as_posix(),
                        sha256=file_hash,
                        size_bytes=size,
                        page_count=page_count,
                        status=DocumentStatus.QUEUED.value,
                    )
                    session.add(document)
                    documents.append(document)
                session.commit()
                committed = True
        except Exception:
            for temp_path in temporary_paths:
                temp_path.unlink(missing_ok=True)
            if not committed:
                for destination in moved_paths:
                    destination.unlink(missing_ok=True)
            raise
        for document in documents:
            request.app.state.ingestion.enqueue(document.id)
        return UploadResponse(documents=[_document_out(document) for document in documents])

    @app.get("/api/documents/{document_id}", response_model=DocumentOut)
    def get_document(document_id: str, session: Session = Depends(get_session)) -> DocumentOut:
        document = session.get(Document, document_id)
        if document is None:
            raise AppError(404, "document_not_found", "Document not found")
        return _document_out(document)

    @app.delete("/api/documents/{document_id}", status_code=204)
    async def delete_document(document_id: str, request: Request):
        deleted = await request.app.state.ingestion.delete_document(document_id)
        if not deleted:
            raise AppError(404, "document_not_found", "Document not found")
        return None

    @app.get("/api/documents/{document_id}/file")
    def get_document_file(document_id: str, session: Session = Depends(get_session)):
        document = session.get(Document, document_id)
        if document is None:
            raise AppError(404, "document_not_found", "Document not found")
        path = ingestion.resolve_document_path(document.stored_path)
        if not path.is_file():
            raise AppError(404, "document_file_missing", "Stored PDF file is missing")
        safe_name = re.sub(r"[\r\n\"]", "_", document.original_name)
        return FileResponse(
            path,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
        )

    @app.post("/api/chat/query", response_model=ChatResponse)
    async def chat_query(payload: ChatQuery, request: Request) -> ChatResponse:
        return await request.app.state.rag.answer(payload)

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        database_health = ComponentHealth(status="ok")
        vector_health = ComponentHealth(status="ok")
        generation_config = config.models.generation
        embedding_config = config.models.embedding
        generator_health = ComponentHealth(status="ok", provider=generation_config.provider, model=generation_config.model, location=endpoint_location(generation_config.base_url))
        embedding_health = ComponentHealth(status="ok", provider=embedding_config.provider, model=embedding_config.model, location=endpoint_location(embedding_config.base_url))
        embedding_available = False
        try:
            with database.session_factory() as session:
                session.execute(select(func.count(KnowledgeBase.id))).scalar_one()
        except Exception:
            database_health = ComponentHealth(status="unavailable", detail="SQLite unavailable")
        try:
            await vectors.collection_exists()
        except Exception:
            vector_health = ComponentHealth(status="unavailable", detail="Vector index unavailable")
        try:
            await ai_client.generation_health()
        except AppError as exc:
            generator_health = generator_health.model_copy(update={"status": "unavailable", "detail": exc.message})
        try:
            await ai_client.embedding_health()
            embedding_available = True
        except AppError as exc:
            embedding_health = embedding_health.model_copy(update={"status": "unavailable", "detail": exc.message})
        if embedding_available:
            try:
                await coordinator.ensure_compatible()
            except AppError as exc:
                if exc.code == "index_incompatible":
                    vector_health = ComponentHealth(
                        status="incompatible",
                        detail="Embedding fingerprint changed; reindex required",
                    )
                else:
                    embedding_health = ComponentHealth(status="unavailable", detail=exc.message)
            except Exception:
                embedding_health = ComponentHealth(
                    status="unavailable",
                    detail="Embedding compatibility check failed",
                )
        else:
            with database.session_factory() as session:
                metadata = session.scalar(select(IndexMetadata).limit(1))
            if metadata is not None and metadata.embedding_model != config.embedding_model:
                vector_health = ComponentHealth(
                    status="incompatible",
                    detail="Embedding model changed; reindex required",
                )
        components = [database_health, vector_health, generator_health, embedding_health]
        status = "ok" if all(component.status == "ok" for component in components) else "degraded"
        return HealthResponse(
            status=status,
            database=database_health,
            vector_index=vector_health,
            generation=generator_health,
            embedding=embedding_health,
        )

    frontend_dist = config.frontend_dist
    assets_path = frontend_dist / "assets"
    if assets_path.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_path), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def frontend(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"code": "not_found", "message": "Not found"})
        index = frontend_dist / "index.html"
        if index.is_file():
            return FileResponse(index)
        return JSONResponse(
            status_code=200,
            content={
                "name": config.app_name,
                "message": "Frontend is not built. Run the Vite development server or npm run build.",
            },
        )

    return app
