from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

from sqlalchemy import select

from backend.app.config import Settings
from backend.app.database import Database
from backend.app.errors import AppError
from backend.app.models import KnowledgeBase
from backend.app.schemas import ChatQuery
from backend.app.services.indexing import IndexCoordinator
from backend.app.services.ollama import OllamaClient
from backend.app.services.rag import RagService
from backend.app.services.vector_store import VectorStore


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    question: str
    answerable: bool
    expected_sources: set[tuple[str, int]]


def render_evaluation_report(
    result: dict,
    *,
    dataset_path: Path,
    knowledge_base: str,
) -> str:
    """Render a portable Markdown summary for a completed evaluation run."""
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    generation_failures = result.get("generation_failures", 0)
    metrics = [
        ("Retrieval page hit rate (top-k)", result["retrieval_page_hit_at_k"]),
        ("Citation precision", result["citation_precision"]),
        ("Citation recall", result["citation_recall"]),
        ("Answer-mode accuracy", result["mode_accuracy"]),
        ("Threshold classification F1", result["threshold_classification_f1"]),
    ]
    lines = [
        "# RAG Evaluation Report",
        "",
        f"Generated: {generated_at}",
        f"Knowledge base: `{knowledge_base}`",
        f"Dataset: `{dataset_path.as_posix()}`",
        f"Cases evaluated: {result['cases']}",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "| --- | ---: |",
        *[f"| {label} | {value:.1%} |" for label, value in metrics],
        f"| Generation failures | {generation_failures} |",
        f"| Configured similarity threshold | {result['configured_threshold']:.4f} |",
        f"| Recommended similarity threshold | {result['recommended_threshold']:.4f} |",
        "",
        "## Per-question results",
        "",
        "| Case | Answerable | Retrieval hit | Top score | Answer mode | Citations | Generation |",
        "| --- | :---: | :---: | ---: | --- | --- | --- |",
    ]
    for case in result["case_results"]:
        cited = ", ".join(f"{name} p. {page}" for name, page in case["cited_sources"]) or "None"
        hit = "Yes" if case["retrieval_hit"] else "No"
        answerable = "Yes" if case["answerable"] else "No"
        generation = (case.get("generation_error") or "Completed").replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {case['case']} | {answerable} | {hit} | {case['top_score']:.4f} | "
            f"{case['answer_mode']} | {cited} | {generation} |"
        )
    lines.extend(
        [
            "",
            "## How to interpret this",
            "",
            "- **Retrieval hit rate** checks whether a top-k retrieved chunk came from an expected document page.",
            "- **Citation precision and recall** compare cited pages with the expected pages for each case.",
            "- **Answer-mode accuracy** checks whether answerable questions receive a grounded or mixed answer, and unsupported questions receive a general or mixed answer.",
            "- **Generation failures** are malformed model responses after compact retries; they count as failed answer-mode and citation cases without stopping the evaluation.",
            "- **Recommended threshold** is the best F1 threshold for this dataset; validate it on another set before changing configuration.",
            "",
        ]
    )
    return "\n".join(lines)


def write_evaluation_report(
    result: dict,
    *,
    dataset_path: Path,
    knowledge_base: str,
    report_path: Path,
) -> Path:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        render_evaluation_report(
            result,
            dataset_path=dataset_path,
            knowledge_base=knowledge_base,
        ),
        encoding="utf-8",
    )
    return report_path


def write_evaluation_debug(rows: list[dict], debug_path: Path) -> Path:
    debug_path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    debug_path.write_text(f"{content}\n" if content else "", encoding="utf-8")
    return debug_path

def load_dataset(path: Path) -> list[EvaluationCase]:
    cases: list[EvaluationCase] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            sources = {
                (str(source["document"]), int(source["page"]))
                for source in item.get("expected_sources", [])
            }
            cases.append(
                EvaluationCase(
                    case_id=str(item["id"]),
                    question=str(item["question"]),
                    answerable=bool(item["answerable"]),
                    expected_sources=sources,
                )
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid evaluation JSONL at line {line_number}") from exc
    if not cases:
        raise ValueError("Evaluation dataset is empty")
    return cases


async def evaluate(
    settings: Settings,
    dataset_path: Path,
    knowledge_base: str,
    *,
    debug_rows: list[dict] | None = None,
) -> dict:
    settings.prepare_directories()
    database = Database(settings)
    database.create_schema()
    vectors = VectorStore(settings)
    ollama = OllamaClient(settings)
    coordinator = IndexCoordinator(settings, database, ollama, vectors)
    rag = RagService(settings, database, ollama, vectors, coordinator)
    cases = load_dataset(dataset_path)
    try:
        with database.session_factory() as session:
            kb = session.scalar(
                select(KnowledgeBase).where(
                    (KnowledgeBase.id == knowledge_base)
                    | (KnowledgeBase.name_normalized == knowledge_base.casefold())
                )
            )
        if kb is None:
            raise AppError(404, "knowledge_base_not_found", "Evaluation knowledge base not found")
        await coordinator.ensure_compatible()

        retrieval_rows: list[dict] = []
        citation_precisions: list[float] = []
        citation_recalls: list[float] = []
        correct_modes = 0
        generation_failures = 0
        for case in cases:
            debug_record: dict | None = None
            if debug_rows is not None:
                debug_record = {
                    "case": case.case_id,
                    "question": case.question,
                    "answerable": case.answerable,
                    "expected_sources": [
                        {"document": document, "page": page}
                        for document, page in sorted(case.expected_sources)
                    ],
                }
                debug_rows.append(debug_record)
            instruction = (
                "Instruct: Given a technical question, retrieve passages that answer it.\n"
                f"Query: {case.question}"
            )
            vector = (await ollama.embed([instruction]))[0]
            results = await vectors.search(kb.id, vector, settings.retrieval_limit, -1.0)
            retrieved = {(item.document_name, item.page_number) for item in results}
            hit = bool(case.expected_sources & retrieved) if case.answerable else False
            top_score = results[0].score if results else -1.0
            retrieval_rows.append(
                {
                    "case": case.case_id,
                    "answerable": case.answerable,
                    "hit": hit,
                    "top_score": top_score,
                }
            )
            if debug_record is not None:
                debug_record["retrieval"] = {
                    "hit": hit,
                    "top_score": top_score,
                    "sources": [
                        {
                            "source_id": source.source_id,
                            "score": source.score,
                            "document_name": source.document_name,
                            "page_number": source.page_number,
                            "text": source.text,
                        }
                        for source in results
                    ],
                }

            try:
                response = await rag.answer(
                    ChatQuery(knowledge_base_id=kb.id, question=case.question, history=[]),
                    debug=debug_record,
                )
            except AppError as exc:
                if exc.code != "invalid_model_response":
                    raise
                generation_failures += 1
                if case.answerable:
                    citation_precisions.append(0.0)
                    citation_recalls.append(0.0)
                retrieval_rows[-1].update(
                    answer_mode="generation_failed",
                    cited_sources=[],
                    generation_error=exc.message,
                )
                if debug_record is not None:
                    debug_record["final"] = {
                        "answer_mode": "generation_failed",
                        "cited_sources": [],
                        "generation_error": exc.message,
                    }
                continue

            cited = {
                (citation.document_name, citation.page_number)
                for block in response.grounded_blocks
                for citation in block.citations
            }
            if cited:
                citation_precisions.append(len(cited & case.expected_sources) / len(cited))
            elif case.answerable:
                citation_precisions.append(0.0)
            if case.expected_sources:
                citation_recalls.append(len(cited & case.expected_sources) / len(case.expected_sources))
            mode_ok = (
                response.mode in {"grounded", "mixed"}
                if case.answerable
                else response.mode in {"general", "mixed"}
            )
            correct_modes += int(mode_ok)
            retrieval_rows[-1].update(
                answer_mode=response.mode,
                cited_sources=sorted(cited),
                generation_error=None,
            )
            if debug_record is not None:
                debug_record["final"] = {
                    "answer_mode": response.mode,
                    "cited_sources": [
                        {"document": document, "page": page}
                        for document, page in sorted(cited)
                    ],
                    "generation_error": None,
                }

        thresholds = sorted({round(row["top_score"], 4) for row in retrieval_rows})
        best_threshold = settings.relevance_threshold
        best_f1 = -1.0
        for threshold in thresholds:
            tp = fp = fn = 0
            for row in retrieval_rows:
                predicted = row["top_score"] >= threshold
                if predicted and row["answerable"]:
                    tp += 1
                elif predicted:
                    fp += 1
                elif row["answerable"]:
                    fn += 1
            precision = tp / (tp + fp) if tp + fp else 0
            recall = tp / (tp + fn) if tp + fn else 0
            f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
            if f1 > best_f1 or (f1 == best_f1 and threshold > best_threshold):
                best_f1 = f1
                best_threshold = threshold

        answerable = [row for row in retrieval_rows if row["answerable"]]
        return {
            "cases": len(cases),
            "retrieval_page_hit_at_k": sum(row["hit"] for row in answerable) / len(answerable),
            "citation_precision": mean(citation_precisions) if citation_precisions else 0,
            "citation_recall": mean(citation_recalls) if citation_recalls else 0,
            "mode_accuracy": correct_modes / len(cases),
            "generation_failures": generation_failures,
            "configured_threshold": settings.relevance_threshold,
            "recommended_threshold": best_threshold,
            "threshold_classification_f1": best_f1,
            "case_results": [
                {
                    "case": row["case"],
                    "answerable": row["answerable"],
                    "retrieval_hit": row["hit"],
                    "top_score": row["top_score"],
                    "answer_mode": row["answer_mode"],
                    "cited_sources": row["cited_sources"],
                    "generation_error": row["generation_error"],
                }
                for row in retrieval_rows
            ],
        }
    finally:
        await vectors.close()
        await ollama.close()
        database.close()