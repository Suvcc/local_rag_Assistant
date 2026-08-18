from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from openai import APIStatusError, AsyncOpenAI

from backend.app.config import Settings
from backend.app.errors import AppError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmbeddingIdentity:
    provider: str
    endpoint: str
    model: str
    revision: str
    dimension: int


class AIClient:
    """Small explicit client for the two AI operations used by the application."""

    def __init__(self, settings: Settings):
        self.settings = settings
        generation = settings.models.generation
        embedding = settings.models.embedding
        self._generation_http = httpx.AsyncClient(
            base_url=generation.base_url, timeout=generation.timeout_seconds, trust_env=False
        )
        self._embedding_http = httpx.AsyncClient(
            base_url=embedding.base_url, timeout=embedding.timeout_seconds, trust_env=False
        )
        self._generation = AsyncOpenAI(
            base_url=self._openai_url(generation.base_url, generation.provider),
            api_key=settings.generation_api_key.get_secret_value() or "local-no-key",
            timeout=generation.timeout_seconds,
            http_client=httpx.AsyncClient(trust_env=False),
        )
        self._embedding = AsyncOpenAI(
            base_url=self._openai_url(embedding.base_url, embedding.provider),
            api_key=settings.embedding_api_key.get_secret_value() or "local-no-key",
            timeout=embedding.timeout_seconds,
            http_client=httpx.AsyncClient(trust_env=False),
        )

    @staticmethod
    def _openai_url(base_url: str, provider: str) -> str:
        return base_url if provider == "openai_compatible" else f"{base_url}/v1"

    async def close(self) -> None:
        await self._generation.close()
        await self._embedding.close()
        await self._generation_http.aclose()
        await self._embedding_http.aclose()

    async def _models(self, kind: str) -> list[dict[str, Any]]:
        config = self.settings.models.generation if kind == "generation" else self.settings.models.embedding
        client = self._generation_http if kind == "generation" else self._embedding_http
        try:
            if config.provider == "ollama":
                response = await client.get("/api/tags")
                response.raise_for_status()
                return list(response.json().get("models", []))
            sdk = self._generation if kind == "generation" else self._embedding
            page = await sdk.models.list()
            return [{"name": item.id, "model": item.id} for item in page.data]
        except (httpx.HTTPError, APIStatusError, ValueError) as exc:
            raise AppError(503, f"{kind}_unavailable", f"The {kind} provider is unavailable") from exc

    async def generation_health(self) -> None:
        models = await self._models("generation")
        configured = self.settings.models.generation.model
        if configured not in {str(item.get("name") or item.get("model")) for item in models}:
            raise AppError(503, "model_missing", f"Generation model '{configured}' is unavailable")

    async def embedding_health(self) -> None:
        models = await self._models("embedding")
        configured = self.settings.models.embedding.model
        if configured not in {str(item.get("name") or item.get("model")) for item in models}:
            raise AppError(503, "model_missing", f"Embedding model '{configured}' is unavailable")

    async def list_models(self) -> list[dict[str, Any]]:
        """Compatibility helper for older tests and tooling."""
        generation = await self._models("generation")
        embedding = await self._models("embedding")
        return generation + embedding

    async def model_info(self, model: str) -> dict[str, Any]:
        config = self.settings.models.embedding
        if config.provider != "ollama":
            return {"model": model, "digest": config.revision or model}
        try:
            response = await self._embedding_http.post("/api/show", json={"model": model})
            if response.status_code in {400, 404}:
                raise AppError(503, "model_missing", f"Embedding model '{model}' is unavailable")
            response.raise_for_status()
            data = response.json()
            models = await self._models("embedding")
            match = next((item for item in models if item.get("name") == model or item.get("model") == model), {})
            data["digest"] = match.get("digest", data.get("digest", model))
            return data
        except AppError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(503, "embedding_unavailable", "The embedding provider is unavailable") from exc

    async def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        config = self.settings.models.embedding
        try:
            if config.provider == "ollama":
                response = await self._embedding_http.post(
                    "/api/embed", json={"model": model or config.model, "input": texts, "truncate": False}
                )
                if response.status_code in {400, 404}:
                    raise AppError(503, "model_missing", "The embedding model is unavailable")
                response.raise_for_status()
                embeddings = response.json().get("embeddings")
            else:
                response = await self._embedding.embeddings.create(
                    model=model or config.model, input=texts, encoding_format="float"
                )
                embeddings = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
            if not isinstance(embeddings, list) or len(embeddings) != len(texts):
                raise ValueError("invalid embedding response")
            return embeddings
        except AppError:
            raise
        except (httpx.HTTPError, APIStatusError, ValueError) as exc:
            raise AppError(503, "embedding_failed", "Embedding generation failed") from exc

    async def embedding_identity(self) -> EmbeddingIdentity:
        config = self.settings.models.embedding
        vectors = await self.embed(["dimension probe"])
        info = await self.model_info(config.model)
        revision = str(info.get("digest") or config.revision or config.model)
        return EmbeddingIdentity(config.provider, config.base_url, config.model, revision, len(vectors[0]))

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        output_schema: dict[str, Any] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        response_metadata: dict[str, Any] | None = None,
    ) -> str:
        config = self.settings.models.generation
        request: dict[str, Any] = {
            "model": model or config.model,
            "messages": messages,
            "temperature": self.settings.generation_temperature,
        }
        output_limit = max_tokens or self.settings.generation_max_tokens
        if config.provider == "openai_compatible":
            request["max_completion_tokens"] = output_limit
        else:
            request["max_tokens"] = output_limit
        if output_schema is not None and config.structured_output == "json_schema":
            json_schema: dict[str, Any] = {"name": "rag_answer", "schema": output_schema}
            if config.provider == "openai_compatible":
                json_schema["strict"] = True
            request["response_format"] = {"type": "json_schema", "json_schema": json_schema}
        elif output_schema is not None and config.structured_output == "json_object":
            request["response_format"] = {"type": "json_object"}
        try:
            response = await self._generation.chat.completions.create(**request)
            if response_metadata is not None:
                response_metadata["finish_reason"] = response.choices[0].finish_reason if response.choices else None
            content = response.choices[0].message.content if response.choices else None
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty generation response")
            return content.strip()
        except APIStatusError as exc:
            error = getattr(exc, "body", None)
            logger.error(
                "generation_provider_rejected_request status=%s error=%s",
                exc.status_code,
                error if isinstance(error, dict) else str(exc),
            )
            raise AppError(503, "generation_failed", "Answer generation failed") from exc
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            logger.exception("generation_failed")
            raise AppError(503, "generation_failed", "Answer generation failed") from exc

    async def chat(self, messages: list[dict[str, str]], **options) -> str:
        return await self.generate(messages, **options)
