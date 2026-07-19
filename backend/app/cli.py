from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import uvicorn
from sqlalchemy import delete, select, update

from backend.app.config import Settings
from backend.app.database import Database
from backend.app.evaluation import evaluate
from backend.app.models import Document, DocumentStatus, IndexMetadata
from backend.app.services.indexing import IndexCoordinator
from backend.app.services.ingestion import IngestionManager
from backend.app.services.ollama import OllamaClient
from backend.app.services.vector_store import VectorStore


async def reindex(settings: Settings) -> None:
    settings.prepare_directories()
    database = Database(settings)
    database.create_schema()
    vectors = VectorStore(settings)
    ollama = OllamaClient(settings)
    coordinator = IndexCoordinator(settings, database, ollama, vectors)
    manager = IngestionManager(settings, database, ollama, vectors, coordinator)
    try:
        fingerprint = await coordinator.current_fingerprint()
        await vectors.reset_collection(fingerprint.dimension)
        with database.session_factory() as session:
            session.execute(delete(IndexMetadata))
            session.execute(
                update(Document).values(
                    status=DocumentStatus.QUEUED.value,
                    error_message=None,
                )
            )
            session.commit()
        await manager.start()
        await manager.wait_until_idle()
        with database.session_factory() as session:
            failures = session.scalars(
                select(Document).where(Document.status == DocumentStatus.FAILED.value)
            ).all()
        if failures:
            names = ", ".join(document.original_name for document in failures)
            raise SystemExit(f"Reindex finished with failed documents: {names}")
        print("Reindex completed successfully.")
    finally:
        await manager.stop()
        await vectors.close()
        await ollama.close()
        database.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="rag-assistant")
    subparsers = parser.add_subparsers(dest="command", required=True)
    serve_parser = subparsers.add_parser("serve", help="Run the local web application")
    serve_parser.add_argument("--host", default=None)
    serve_parser.add_argument("--port", type=int, default=None)
    subparsers.add_parser("reindex", help="Rebuild all vectors with the configured embedding model")
    subparsers.add_parser("config", help="Print resolved non-secret configuration")
    evaluate_parser = subparsers.add_parser("evaluate", help="Run retrieval and citation evaluation")
    evaluate_parser.add_argument("--dataset", type=Path, default=Path("eval/questions.jsonl"))
    evaluate_parser.add_argument("--knowledge-base", required=True)
    args = parser.parse_args()
    settings = Settings()

    if args.command == "serve":
        uvicorn.run(
            "backend.app.main:create_app",
            host=args.host or settings.host,
            port=args.port or settings.port,
            factory=True,
            reload=False,
        )
    elif args.command == "reindex":
        asyncio.run(reindex(settings))
    elif args.command == "config":
        payload = settings.model_dump(mode="json")
        print(json.dumps(payload, indent=2))
    elif args.command == "evaluate":
        result = asyncio.run(evaluate(settings, args.dataset, args.knowledge_base))
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
