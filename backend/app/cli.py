from __future__ import annotations

import argparse
import asyncio
import json
import shutil
from datetime import datetime
from pathlib import Path

import uvicorn
from sqlalchemy import delete, select, update

from backend.app.config import Settings, load_settings
from backend.app.database import Database, Document, DocumentStatus, IndexMetadata
from backend.app.evaluation import evaluate, write_evaluation_debug, write_evaluation_report
from backend.app.services.ai import AIClient
from backend.app.services.documents import IngestionManager
from backend.app.services.vector_store import IndexCoordinator, VectorStore


async def reindex(settings: Settings) -> None:
    settings.prepare_directories()
    database = Database(settings)
    database.create_schema()
    vectors = VectorStore(settings)
    ollama = AIClient(settings)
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


async def reset_index(settings: Settings) -> None:
    """Remove stored vectors without embedding any documents."""
    settings.prepare_directories()
    database = Database(settings)
    database.create_schema()
    vectors = VectorStore(settings)
    vectors_closed = False
    try:
        vector_path = settings.vector_path.resolve()
        data_path = settings.data_dir.resolve()
        try:
            relative_vector_path = vector_path.relative_to(data_path)
        except ValueError as exc:
            raise RuntimeError("Vector storage must be inside the configured data directory") from exc
        if relative_vector_path == Path("."):
            raise RuntimeError("Refusing to remove the configured data directory")

        # Qdrant Local may silently leave collection files behind on Windows when
        # delete_collection runs while its SQLite handle is open. Close the client
        # first, then remove only the dedicated vector-storage directory.
        await vectors.close()
        vectors_closed = True
        for attempt in range(3):
            try:
                if vector_path.exists():
                    await asyncio.to_thread(shutil.rmtree, vector_path)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.25)
        if vector_path.exists():
            raise RuntimeError(f"Vector storage could not be removed: {vector_path}")

        with database.session_factory() as session:
            session.execute(delete(IndexMetadata))
            result = session.execute(
                update(Document)
                .where(Document.status != DocumentStatus.DELETING.value)
                .values(
                    status=DocumentStatus.UNINDEXED.value,
                    error_message=None,
                )
            )
            document_count = int(result.rowcount or 0)
            session.commit()
        print(
            "Vector index reset successfully. "
            f"{document_count} stored document(s) are now unindexed."
        )
    finally:
        if not vectors_closed:
            await vectors.close()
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
    subparsers.add_parser(
        "reset-index",
        help="Delete all vectors and leave stored documents available for selective indexing",
    )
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
    settings = load_settings()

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
    elif args.command == "reset-index":
        asyncio.run(reset_index(settings))
    elif args.command == "config":
        print(json.dumps(settings.sanitized(), indent=2))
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
