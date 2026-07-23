from __future__ import annotations

import pytest

from backend.app.errors import AppError
from backend.app.services.embedding_visualization import project_embeddings
from backend.app.services.vector_store import StoredEmbedding


def make_record(index: int, vector: list[float]) -> StoredEmbedding:
    return StoredEmbedding(
        vector=vector,
        document_id=f"document-{index % 2}",
        document_name=f"manual-{index % 2}.pdf",
        page_number=index + 1,
        chunk_index=index,
        text=f"  Technical   chunk {index} with normalized preview text.  ",
    )


def test_projects_embeddings_with_deterministic_cosine_tsne() -> None:
    records = [
        make_record(0, [1.0, 0.0, 0.1, 0.0]),
        make_record(1, [0.9, 0.1, 0.0, 0.0]),
        make_record(2, [0.8, 0.2, 0.1, 0.0]),
        make_record(3, [0.0, 0.1, 0.9, 0.2]),
        make_record(4, [0.1, 0.0, 1.0, 0.1]),
        make_record(5, [0.0, 0.2, 0.8, 0.2]),
    ]

    first = project_embeddings(records, total_points=10)
    second = project_embeddings(records, total_points=10)

    assert first.projection == "tsne"
    assert first.displayed_points == 6
    assert first.total_points == 10
    assert first.sampled is True
    assert first.original_dimensions == 4
    assert first.perplexity == pytest.approx(2.0)
    assert first.points == second.points
    assert all(-1.0 <= point.x <= 1.0 for point in first.points)
    assert all(-1.0 <= point.y <= 1.0 for point in first.points)
    assert first.points[0].text_preview == (
        "Technical chunk 0 with normalized preview text."
    )


def test_rejects_inconsistent_stored_vector_dimensions() -> None:
    records = [
        make_record(0, [1.0, 0.0]),
        make_record(1, [1.0, 0.0, 0.0]),
    ]

    with pytest.raises(AppError) as error:
        project_embeddings(records, total_points=2)

    assert error.value.code == "invalid_vector_dimensions"
