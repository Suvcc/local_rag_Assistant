import json
from pathlib import Path

from backend.app.evaluation import (
    render_evaluation_report,
    write_evaluation_debug,
    write_evaluation_report,
)


def sample_result() -> dict:
    return {
        "cases": 2,
        "retrieval_page_hit_at_k": 0.5,
        "citation_precision": 1.0,
        "citation_recall": 0.5,
        "mode_accuracy": 1.0,
        "generation_failures": 0,
        "configured_threshold": 0.3,
        "recommended_threshold": 0.42,
        "threshold_classification_f1": 0.8,
        "case_results": [
            {
                "case": "book-01",
                "answerable": True,
                "retrieval_hit": True,
                "top_score": 0.91,
                "answer_mode": "grounded",
                "cited_sources": [("book.pdf", 12)],
                "generation_error": None,
            },
            {
                "case": "book-02",
                "answerable": False,
                "retrieval_hit": False,
                "top_score": 0.14,
                "answer_mode": "general",
                "cited_sources": [],
                "generation_error": None,
            },
        ],
    }


def test_render_evaluation_report_includes_summary_and_case_details() -> None:
    report = render_evaluation_report(
        sample_result(),
        dataset_path=Path("eval/book_questions.jsonl"),
        knowledge_base="Evaluation",
    )

    assert "# RAG Evaluation Report" in report
    assert "| Citation precision | 100.0% |" in report
    assert "| Generation failures | 0 |" in report
    assert "| book-01 | Yes | Yes | 0.9100 | grounded | book.pdf p. 12 | Completed |" in report
    assert "| book-02 | No | No | 0.1400 | general | None | Completed |" in report


def test_render_evaluation_report_marks_generation_failures() -> None:
    result = sample_result()
    result["generation_failures"] = 1
    result["case_results"][1].update(
        answer_mode="generation_failed",
        generation_error="The local model did not return a verifiable answer",
    )

    report = render_evaluation_report(
        result,
        dataset_path=Path("eval/book_questions.jsonl"),
        knowledge_base="Evaluation",
    )

    assert "| Generation failures | 1 |" in report
    assert "generation_failed | None | The local model did not return a verifiable answer |" in report


def test_write_evaluation_report_creates_parent_directory(tmp_path: Path) -> None:
    report_path = tmp_path / "reports" / "book-evaluation.md"

    write_evaluation_report(
        sample_result(),
        dataset_path=Path("eval/book_questions.jsonl"),
        knowledge_base="Evaluation",
        report_path=report_path,
    )

    assert report_path.is_file()
    assert "Cases evaluated: 2" in report_path.read_text(encoding="utf-8")


def test_write_evaluation_debug_preserves_raw_traces(tmp_path: Path) -> None:
    debug_path = tmp_path / "reports" / "book-evaluation.debug.jsonl"
    rows = [{"case": "book-01", "generation_attempts": [{"raw_output": "{bad"}]}]

    write_evaluation_debug(rows, debug_path)

    assert json.loads(debug_path.read_text(encoding="utf-8")) == rows[0]