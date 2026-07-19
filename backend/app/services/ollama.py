from __future__ import annotations

import json
from typing import Any

import httpx

from backend.app.config import Settings
from backend.app.errors import AppError


class OllamaClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.ollama_base_url,
            timeout=httpx.Timeout(120.0, connect=5.0),
            trust_env=False,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def list_models(self) -> list[dict[str, Any]]:
        try:
            response = await self._client.get("/api/tags")
            response.raise_for_status()
            return list(response.json().get("models", []))
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(503, "ollama_unavailable", "The local Ollama service is unavailable") from exc

    async def model_info(self, model: str) -> dict[str, Any]:
        try:
            response = await self._client.post("/api/show", json={"model": model})
            if response.status_code in {400, 404}:
                raise AppError(503, "model_missing", f"The local model '{model}' is not installed")
            response.raise_for_status()
            data = response.json()
            models = await self.list_models()
            match = next(
                (
                    item
                    for item in models
                    if item.get("name") == model or item.get("model") == model
                ),
                {},
            )
            data["digest"] = match.get("digest", data.get("digest", model))
            return data
        except AppError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(503, "ollama_unavailable", "The local Ollama service is unavailable") from exc

    async def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = await self._client.post(
                "/api/embed",
                json={
                    "model": model or self.settings.embedding_model,
                    "input": texts,
                    "truncate": False,
                },
            )
            if response.status_code in {400, 404}:
                raise AppError(503, "model_missing", "The configured embedding model is not installed")
            response.raise_for_status()
            embeddings = response.json().get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(texts):
                raise ValueError("Ollama returned an invalid embeddings response")
            return embeddings
        except AppError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(503, "embedding_failed", "Local embedding generation failed") from exc

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        output_schema: dict[str, Any] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model or self.settings.llm_model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.settings.context_size,
                "temperature": self.settings.generation_temperature,
                "num_predict": max_tokens or self.settings.generation_max_tokens,
            },
        }
        if output_schema is not None:
            payload["format"] = output_schema
        try:
            response = await self._client.post("/api/chat", json=payload)
            if response.status_code in {400, 404}:
                raise AppError(503, "model_missing", "The configured generator model is not installed")
            response.raise_for_status()
            content = response.json().get("message", {}).get("content")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Ollama returned an empty chat response")
            return content.strip()
        except AppError:
            raise
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            raise AppError(503, "generation_failed", "Local answer generation failed") from exc
