import pytest
from pydantic import ValidationError

from backend.app.services.rag import ANSWER_SCHEMA, GENERATED_ANSWER_ADAPTER, RagService
from backend.app.services.vector_store import SearchResult


def test_answer_schema_rejects_general_answer_with_citations() -> None:
    with pytest.raises(ValidationError):
        GENERATED_ANSWER_ADAPTER.validate_python(
            {
                "mode": "general",
                "grounded_blocks": [{"text": "A cited claim", "source_ids": ["S1"]}],
                "general_knowledge": "An unsupported explanation.",
            }
        )


def test_answer_schema_accepts_a_grounded_answer() -> None:
    answer = GENERATED_ANSWER_ADAPTER.validate_python(
        {
            "mode": "grounded",
            "grounded_blocks": [{"text": "A cited claim", "source_ids": ["S1"]}],
            "general_knowledge": None,
        }
    )

    assert answer.mode == "grounded"


def test_answer_json_schema_is_openai_structured_output_compatible() -> None:
    assert ANSWER_SCHEMA["type"] == "object"
    assert "oneOf" not in ANSWER_SCHEMA
    assert "anyOf" not in ANSWER_SCHEMA
    assert ANSWER_SCHEMA["additionalProperties"] is False
    assert set(ANSWER_SCHEMA["required"]) == {"mode", "grounded_blocks", "general_knowledge"}
    assert ANSWER_SCHEMA["$defs"]["GeneratedBlock"]["additionalProperties"] is False
    assert set(ANSWER_SCHEMA["$defs"]["GeneratedBlock"]["required"]) == {"text", "source_ids"}


class StubOllama:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.calls: list[dict] = []

    async def chat(self, _messages, **kwargs) -> str:
        self.calls.append(kwargs)
        if metadata := kwargs.get("response_metadata"):
            metadata["finish_reason"] = "stop"
        return self.responses.pop(0)


async def test_generate_retries_with_compact_output_after_invalid_json() -> None:
    ollama = StubOllama(
        [
            '{"mode": "grounded", "grounded_blocks": [{"text": "cut off',
            '{"mode":"grounded","grounded_blocks":[{"text":"Short answer.","source_ids":["S1"]}],"general_knowledge":null}',
        ]
    )
    service = object.__new__(RagService)
    service.ollama = ollama
    prompts = type("Prompts", (), {"answer_system": "Answer from sources.", "repair_instruction": "Repair JSON."})()
    service.settings = type("Settings", (), {"generation_max_tokens": 1600, "prompts": prompts})()
    sources = [
        SearchResult(
            source_id="S1",
            score=0.8,
            document_id="document-id",
            document_name="book.pdf",
            page_number=1,
            text="A supporting passage.",
        )
    ]
    debug: dict = {}

    answer = await service._generate("What does this say?", [], sources, debug=debug)

    assert answer.mode == "grounded"
    assert [call["max_tokens"] for call in ollama.calls] == [1600, 1600]
    assert len(debug["generation_attempts"]) == 2
    assert debug["generation_attempts"][0]["validation_error"]
    assert debug["generation_attempts"][1]["validation_error"] is None
    assert [attempt["finish_reason"] for attempt in debug["generation_attempts"]] == ["stop", "stop"]
    assert debug["generation_attempts"][1]["raw_output"].endswith("null}")
