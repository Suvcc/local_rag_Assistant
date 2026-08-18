from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.app.config import load_settings
from backend.app.services.ai import AIClient


class FakeCompletions:
    def __init__(self): self.request = None
    async def create(self, **request):
        self.request = request
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content='{"ok":true}'))])


@pytest.mark.parametrize("provider", ["ollama", "openai_compatible"])
@pytest.mark.parametrize("mode, expected", [("json_schema", "json_schema"), ("json_object", "json_object"), ("prompt_only", None)])
async def test_generation_structured_modes_are_explicit(
    provider: str, mode: str, expected: str | None
) -> None:
    settings = load_settings()
    generation = settings.models.generation.model_copy(
        update={
            "provider": provider,
            "base_url": "http://127.0.0.1:11434" if provider == "ollama" else "https://api.openai.com/v1",
            "structured_output": mode,
        }
    )
    settings = settings.model_copy(update={"models": settings.models.model_copy(update={"generation": generation})})
    completions = FakeCompletions()
    client = object.__new__(AIClient)
    client.settings = settings
    client._generation = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    result = await client.generate([{"role": "user", "content": "test"}], output_schema={"type": "object"})
    assert result == '{"ok":true}'
    response_format = completions.request.get("response_format")
    assert (response_format or {}).get("type") == expected
    if provider == "openai_compatible":
        assert completions.request["max_completion_tokens"] == settings.generation_max_tokens
        assert "max_tokens" not in completions.request
        if mode == "json_schema":
            assert response_format["json_schema"]["strict"] is True
    else:
        assert completions.request["max_tokens"] == settings.generation_max_tokens
        assert "max_completion_tokens" not in completions.request
    assert "extra_body" not in completions.request


class FakeEmbeddings:
    async def create(self, **request):
        assert request == {"model": "embed-local", "input": ["one", "two"], "encoding_format": "float"}
        return SimpleNamespace(data=[SimpleNamespace(index=1, embedding=[0.0, 1.0]), SimpleNamespace(index=0, embedding=[1.0, 0.0])])


async def test_openai_compatible_embeddings_preserve_input_order() -> None:
    settings = load_settings()
    embedding = settings.models.embedding.model_copy(update={"provider": "openai_compatible", "base_url": "http://127.0.0.1:8081/v1", "model": "embed-local"})
    settings = settings.model_copy(update={"models": settings.models.model_copy(update={"embedding": embedding})})
    client = object.__new__(AIClient)
    client.settings = settings
    client._embedding = SimpleNamespace(embeddings=FakeEmbeddings())
    assert await client.embed(["one", "two"]) == [[1.0, 0.0], [0.0, 1.0]]
