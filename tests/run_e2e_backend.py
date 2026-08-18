"""Start the browser-test backend with an isolated editable TOML configuration."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    data_dir = project_root / "data" / "e2e"
    config_dir = data_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    app = (project_root / "config" / "app.example.toml").read_text(encoding="utf-8")
    app = app.replace('data_dir = "data"', f'data_dir = "{data_dir.as_posix()}"').replace("relevance_threshold = 0.30", "relevance_threshold = -1.0")
    (config_dir / "app.toml").write_text(app, encoding="utf-8")
    models = (project_root / "config" / "models.example.toml").read_text(encoding="utf-8").replace("127.0.0.1:11434", "127.0.0.1:11436")
    (config_dir / "models.toml").write_text(models, encoding="utf-8")
    (config_dir / "prompts.toml").write_text((project_root / "config" / "prompts.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    os.environ["RAG_CONFIG_DIR"] = str(config_dir)
    uvicorn.run(
        "backend.app.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=8000,
    )


if __name__ == "__main__":
    main()
