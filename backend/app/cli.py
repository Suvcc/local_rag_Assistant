from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

import uvicorn
from sqlalchemy import delete, select, update

from backend.app.config import Settings
from backend.app.database import Database
from backend.app.evaluation import evaluate, write_evaluation_debug, write_evaluation_report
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


def debug_path_for(report_path: Path | None) -> Path:
    if report_path is not None:
        return report_path.with_suffix(".debug.jsonl")
    return Path("eval/reports") / f"evaluation-debug-{datetime.now():%Y%m%d-%H%M%S}.jsonl"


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
    evaluate_parser.add_argument("--report", type=Path, help="Write a Markdown report to this path")
    evaluate_parser.add_argument(
        "--debug",
        action="store_true",
        help="Write per-case retrieval and raw model traces as JSONL",
    )
    book_evaluation_parser = subparsers.add_parser(
        "evaluate-books", help="Evaluate the three book fixtures and write a Markdown report"
    )
    book_evaluation_parser.add_argument("--knowledge-base", default="Evaluation")
    book_evaluation_parser.add_argument("--report", type=Path)
    book_evaluation_parser.add_argument(
        "--debug",
        action="store_true",
        help="Write per-case retrieval and raw model traces as JSONL",
    )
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
        debug_rows: list[dict] | None = [] if args.debug else None
        result = asyncio.run(
            evaluate(
                settings,
                args.dataset,
                args.knowledge_base,
                debug_rows=debug_rows,
            )
        )
        if args.report:
            report_path = write_evaluation_report(
                result,
                dataset_path=args.dataset,
                knowledge_base=args.knowledge_base,
                report_path=args.report,
            )
            result["report_path"] = str(report_path)
        if debug_rows is not None:
            debug_path = write_evaluation_debug(debug_rows, debug_path_for(args.report))
            result["debug_path"] = str(debug_path)
        print(json.dumps(result, indent=2))
    elif args.command == "evaluate-books":
        dataset_path = Path("eval/book_questions.jsonl")
        report_path = args.report or Path("eval/reports") / (
            f"book-evaluation-{datetime.now():%Y%m%d-%H%M%S}.md"
        )
        debug_rows = [] if args.debug else None
        result = asyncio.run(
            evaluate(
                settings,
                dataset_path,
                args.knowledge_base,
                debug_rows=debug_rows,
            )
        )
        write_evaluation_report(
            result,
            dataset_path=dataset_path,
            knowledge_base=args.knowledge_base,
            report_path=report_path,
        )
        result["report_path"] = str(report_path)
        if debug_rows is not None:
            debug_path = write_evaluation_debug(debug_rows, debug_path_for(report_path))
            result["debug_path"] = str(debug_path)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()