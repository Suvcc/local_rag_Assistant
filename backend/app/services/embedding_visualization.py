from __future__ import annotations

import numpy as np

from backend.app.errors import AppError
from backend.app.schemas import EmbeddingVisualizationOut, EmbeddingVisualizationPoint
from backend.app.services.vector_store import StoredEmbedding


def _normalize_coordinates(coordinates: np.ndarray) -> np.ndarray:
    minimum = coordinates.min(axis=0)
    span = np.ptp(coordinates, axis=0)
    span[span == 0] = 1
    return ((coordinates - minimum) / span) * 2 - 1


def project_embeddings(
    records: list[StoredEmbedding],
    *,
    total_points: int,
) -> EmbeddingVisualizationOut:
    if not records:
        return EmbeddingVisualizationOut(
            projection="linear",
            total_points=total_points,
            displayed_points=0,
            sampled=False,
            original_dimensions=0,
            perplexity=None,
            points=[],
        )

    dimensions = {len(record.vector) for record in records}
    if len(dimensions) != 1 or 0 in dimensions:
        raise AppError(
            500,
            "invalid_vector_dimensions",
            "Stored embeddings have inconsistent dimensions",
        )

    vectors = np.asarray([record.vector for record in records], dtype=np.float32)
    perplexity: float | None = None
    if len(records) == 1:
        coordinates = np.asarray([[0.0, 0.0]], dtype=np.float32)
        projection = "linear"
    elif len(records) == 2:
        coordinates = np.asarray([[-1.0, 0.0], [1.0, 0.0]], dtype=np.float32)
        projection = "linear"
    else:
        from sklearn.manifold import TSNE

        perplexity = min(30.0, max(2.0, (len(records) - 1) / 3))
        coordinates = TSNE(
            n_components=2,
            metric="cosine",
            perplexity=perplexity,
            learning_rate="auto",
            init="random",
            max_iter=1000,
            random_state=42,
        ).fit_transform(vectors)
        coordinates = _normalize_coordinates(coordinates)
        projection = "tsne"

    points = [
        EmbeddingVisualizationPoint(
            x=round(float(coordinates[index, 0]), 6),
            y=round(float(coordinates[index, 1]), 6),
            document_id=record.document_id,
            document_name=record.document_name,
            page_number=record.page_number,
            chunk_index=record.chunk_index,
            text_preview=" ".join(record.text.split())[:300],
        )
        for index, record in enumerate(records)
    ]
    return EmbeddingVisualizationOut(
        projection=projection,
        total_points=total_points,
        displayed_points=len(points),
        sampled=total_points > len(points),
        original_dimensions=next(iter(dimensions)),
        perplexity=round(perplexity, 2) if perplexity is not None else None,
        points=points,
    )
