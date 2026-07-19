from __future__ import annotations

import json
from dataclasses import dataclass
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
        for case in cases:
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
                {"case": case.case_id, "answerable": case.answerable, "hit": hit, "top_score": top_score}
            )

            response = await rag.answer(
                ChatQuery(knowledge_base_id=kb.id, question=case.question, history=[])
            )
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
            mode_ok = response.mode in {"grounded", "mixed"} if case.answerable else response.mode in {"general", "mixed"}
            correct_modes += int(mode_ok)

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
            "configured_threshold": settings.relevance_threshold,
            "recommended_threshold": best_threshold,
            "threshold_classification_f1": best_f1,
        }
    finally:
        await vectors.close()
        await ollama.close()
        database.close()

