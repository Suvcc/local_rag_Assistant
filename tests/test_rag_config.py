from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from backend.app.config import ChunkingConfig, endpoint_location, load_settings

EXAMPLES = Path("config")


def config_copy(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    target.mkdir()
    for name in ("app", "models", "prompts"):
        shutil.copyfile(EXAMPLES / f"{name}.example.toml", target / f"{name}.example.toml")
    return target


def test_loads_three_examples_and_redacts_secrets(tmp_path: Path, monkeypatch) -> None:
    root = config_copy(tmp_path)
    monkeypatch.setenv("RAG_GENERATION_API_KEY", "secret-value")
    settings = load_settings(root)
    assert settings.retrieval_limit == 10
    assert set(settings.config_sources) == {"app", "models", "prompts"}
    assert "secret-value" not in str(settings.sanitized())


def test_personal_file_overrides_its_example(tmp_path: Path) -> None:
    root = config_copy(tmp_path)
    text = (root / "app.example.toml").read_text(encoding="utf-8").replace("top_k = 10", "top_k = 4")
    (root / "app.toml").write_text(text, encoding="utf-8")
    assert load_settings(root).retrieval_limit == 4


@pytest.mark.parametrize("name, old, new", [
    ("app", "top_k = 10", "top_k = 0"),
    ("app", "max_chars = 2200", "max_chars = 1000"),
    ("prompts", "answer_system = \"\"\"", "answer_system = \"\"\"   \"\"\"\n#"),
    ("models", "timeout_seconds = 120", "unknown = true\ntimeout_seconds = 120"),
])
def test_rejects_invalid_and_unknown_values(tmp_path: Path, name: str, old: str, new: str) -> None:
    root = config_copy(tmp_path)
    source = root / f"{name}.example.toml"
    source.write_text(source.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(root)


def test_requires_https_for_external_endpoints(tmp_path: Path) -> None:
    root = config_copy(tmp_path)
    source = root / "models.example.toml"
    source.write_text(
        """[generation]
provider = "openai_compatible"
base_url = "http://models.example/v1"
model = "test-chat"
structured_output = "json_schema"
timeout_seconds = 120

[embedding]
provider = "ollama"
base_url = "http://127.0.0.1:11434"
model = "test-embedding"
revision = ""
timeout_seconds = 120
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_settings(root)


def test_reports_legacy_environment_keys(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAG_RETRIEVAL_LIMIT", "3")
    settings = load_settings(config_copy(tmp_path))
    assert settings.retrieval_limit == 10
    assert any("RAG_RETRIEVAL_LIMIT" in warning for warning in settings.warnings)


def test_chunk_fingerprint_covers_all_values() -> None:
    baseline = ChunkingConfig().fingerprint()
    assert ChunkingConfig(target_chars=1600).fingerprint() != baseline
    assert ChunkingConfig(max_chars=2300).fingerprint() != baseline
    assert ChunkingConfig(overlap_chars=150).fingerprint() != baseline
    assert endpoint_location("http://127.0.0.1:8080/v1") == "local"
    assert endpoint_location("https://api.openai.com/v1") == "external"
