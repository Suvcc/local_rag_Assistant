from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from backend.app.config import Settings, load_settings
from backend.app.services.ai import EmbeddingIdentity


class FakeOllama:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def close(self) -> None:
        return None

    async def list_models(self) -> list[dict[str, Any]]:
        return [
            {"name": self.settings.llm_model, "digest": "generator-test-digest"},
            {"name": self.settings.embedding_model, "digest": "embedding-test-digest"},
        ]

    async def generation_health(self) -> None:
        return None

    async def embedding_health(self) -> None:
        return None

    async def embedding_identity(self) -> EmbeddingIdentity:
        return EmbeddingIdentity("ollama", "http://127.0.0.1:11434", self.settings.embedding_model, "embedding-test-digest", 8)

    async def model_info(self, model: str) -> dict[str, Any]:
        digest = "embedding-test-digest" if model == self.settings.embedding_model else "generator-test-digest"
        return {"digest": digest, "details": {"parameter_size": "test"}}

    @staticmethod
    def _vector(text: str) -> list[float]:
        lowered = text.casefold()
        terms = ["ground", "voltage", "backup", "network", "temperature", "filter", "safety"]
        vector = [float(lowered.count(term)) for term in terms]
        vector.append(float(int(hashlib.sha256(text.encode()).hexdigest()[:4], 16) % 13) / 100)
        if not any(vector):
            vector[-1] = 0.01
        return vector

    async def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        output_schema: dict[str, Any] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> str:
        if output_schema is None:
            content = messages[-1]["content"]
            marker = "Current question:"
            return content.split(marker, 1)[-1].strip() if marker in content else content[:160]
        return json.dumps(
            {
                "mode": "grounded",
                "grounded_blocks": [
                    {"text": "The grounding resistance target is 5 ohms or less.", "source_ids": ["S1"]}
                ],
                "general_knowledge": None,
            }
        )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    base = load_settings()
    server = base.app.server.model_copy(update={"data_dir": tmp_path / "data", "frontend_dist": tmp_path / "dist"})
    app = base.app.model_copy(update={
        "server": server,
        "retrieval": base.app.retrieval.model_copy(update={"relevance_threshold": -1}),
        "chunking": base.app.chunking.model_copy(update={"target_chars": 500, "max_chars": 800, "overlap_chars": 80}),
    })
    return base.model_copy(update={"app": app})


@pytest.fixture
def pdf_bytes() -> bytes:
    document = pymupdf.open()
    first = document.new_page()
    first.insert_text((72, 72), "Protective grounding resistance shall be 5 ohms or less.")
    second = document.new_page()
    second.insert_text((72, 72), "Voltage-rated gloves are inspected before every use.")
    content = document.tobytes()
    document.close()
    return content

