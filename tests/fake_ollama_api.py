"""Deterministic Ollama-compatible API used only for local browser smoke tests."""

from __future__ import annotations

import hashlib
import json

from fastapi import FastAPI

app = FastAPI()


def vector(text: str) -> list[float]:
    lowered = text.casefold()
    terms = ["ground", "voltage", "backup", "network", "temperature", "filter", "safety"]
    values = [float(lowered.count(term)) for term in terms]
    values.append(float(int(hashlib.sha256(text.encode()).hexdigest()[:4], 16) % 13) / 100)
    return values


@app.get("/api/tags")
def tags():
    return {
        "models": [
            {"name": "qwen3.5:9b", "digest": "browser-generator"},
            {"name": "qwen3-embedding:0.6b", "digest": "browser-embedding"},
        ]
    }


@app.post("/api/show")
def show(payload: dict):
    model = payload.get("model", "")
    digest = "browser-embedding" if "embedding" in model else "browser-generator"
    return {"digest": digest, "details": {"parameter_size": "test"}}


@app.post("/api/embed")
def embed(payload: dict):
    inputs = payload.get("input", [])
    if isinstance(inputs, str):
        inputs = [inputs]
    return {"model": payload.get("model"), "embeddings": [vector(item) for item in inputs]}


def chat_answer(payload: dict) -> str:
    messages = payload.get("messages", [])
    if "format" not in payload and "response_format" not in payload:
        content = messages[-1].get("content", "") if messages else ""
        marker = "Current question:"
        return content.split(marker, 1)[-1].strip() if marker in content else content[:160]
    return json.dumps(
        {
            "mode": "grounded",
            "grounded_blocks": [
                {
                    "text": "The manual states that protective grounding resistance must be 5 ohms or less.",
                    "source_ids": ["S1"],
                }
            ],
            "general_knowledge": None,
        }
    )


@app.post("/api/chat")
def chat(payload: dict):
    answer = chat_answer(payload)
    return {"message": {"role": "assistant", "content": answer}, "done": True}


@app.post("/v1/chat/completions")
def openai_chat(payload: dict):
    answer = chat_answer(payload)
    return {
        "id": "browser-chat",
        "object": "chat.completion",
        "created": 0,
        "model": payload.get("model", "browser-model"),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }
