"""Exercise the 100-PDF / 10,000-page persistence target without external models."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path
from typing import Any

import pymupdf
from fastapi.testclient import TestClient

from backend.app.config import Settings, load_settings
from backend.app.main import create_app
from backend.app.services.ai import EmbeddingIdentity


class StressOllama:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def close(self) -> None:
        return None

    async def list_models(self) -> list[dict[str, Any]]:
        return [
            {"name": self.settings.llm_model, "digest": "stress-generator"},
            {"name": self.settings.embedding_model, "digest": "stress-embedding"},
        ]

    async def model_info(self, model: str) -> dict[str, Any]:
        return {"digest": "stress-embedding" if "embedding" in model else "stress-generator"}

    async def generation_health(self) -> None: return None
    async def embedding_health(self) -> None: return None
    async def embedding_identity(self) -> EmbeddingIdentity:
        return EmbeddingIdentity("ollama", "stress", self.settings.embedding_model, "stress-embedding", 8)

    async def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            vectors.append([max(byte / 255, 0.001) for byte in digest[:8]])
        return vectors

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        output_schema: dict[str, Any] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> str:
        if output_schema is None:
            return "standalone stress query"
        return json.dumps(
            {
                "mode": "grounded",
                "grounded_blocks": [{"text": "Stress source retrieved.", "source_ids": ["S1"]}],
                "general_knowledge": None,
            }
        )


def make_pdf(document_number: int, pages: int) -> bytes:
    document = pymupdf.open()
    for page_number in range(1, pages + 1):
        page = document.new_page()
        page.insert_text(
            (60, 72),
            (
                f"Stress manual {document_number}, physical page {page_number}. "
                f"Unique technical reference STRESS-{document_number:03d}-{page_number:03d}."
            ),
        )
    content = document.tobytes(garbage=3, deflate=True)
    document.close()
    return content


def run(document_count: int, pages_per_document: int) -> dict[str, float | int]:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="local-rag-stress-") as directory:
        base = load_settings()
        server = base.app.server.model_copy(update={"data_dir": Path(directory) / "data", "frontend_dist": Path(directory) / "dist"})
        app_config = base.app.model_copy(update={"server": server, "retrieval": base.app.retrieval.model_copy(update={"relevance_threshold": -1}), "upload": base.app.upload.model_copy(update={"max_batch": 10, "embedding_batch_size": 64})})
        settings = base.model_copy(update={"app": app_config})
        app = create_app(settings, StressOllama(settings))
        with TestClient(app) as client:
            kb = client.post("/api/knowledge-bases", json={"name": "Stress"}).json()
            for offset in range(0, document_count, settings.max_upload_batch):
                batch = []
                for number in range(offset, min(offset + settings.max_upload_batch, document_count)):
                    batch.append(
                        (
                            "files",
                            (
                                f"stress-{number:03d}.pdf",
                                make_pdf(number, pages_per_document),
                                "application/pdf",
                            ),
                        )
                    )
                response = client.post(
                    f"/api/knowledge-bases/{kb['id']}/documents",
                    files=batch,
                )
                response.raise_for_status()

            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                documents = client.get(
                    f"/api/knowledge-bases/{kb['id']}/documents"
                ).json()
                if len(documents) == document_count and all(
                    document["status"] in {"ready", "failed"} for document in documents
                ):
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError("Stress ingestion did not finish within five minutes")
            failures = [document for document in documents if document["status"] != "ready"]
            if failures:
                raise RuntimeError(f"{len(failures)} documents failed indexing")
            question = client.post(
                "/api/chat/query",
                json={
                    "knowledge_base_id": kb["id"],
                    "question": "Find a stress technical reference",
                    "history": [],
                },
            )
            question.raise_for_status()
            if not question.json()["grounded_blocks"][0]["citations"]:
                raise RuntimeError("Stress query did not return a citation")

    elapsed = time.monotonic() - started
    return {
        "documents": document_count,
        "pages": document_count * pages_per_document,
        "elapsed_seconds": round(elapsed, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--documents", type=int, default=100)
    parser.add_argument("--pages-per-document", type=int, default=100)
    args = parser.parse_args()
    print(json.dumps(run(args.documents, args.pages_per_document), indent=2))


if __name__ == "__main__":
    main()

