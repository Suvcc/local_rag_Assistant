from __future__ import annotations

import ipaddress
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="RAG_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Local RAG Technical Knowledge Assistant"
    environment: str = "production"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    data_dir: Path = Path("data")
    frontend_dist: Path = Path("frontend/dist")
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3.5:9b"
    embedding_model: str = "qwen3-embedding:0.6b"
    context_size: int = Field(default=8192, ge=2048, le=32768)
    generation_max_tokens: int = Field(default=800, ge=128, le=4096)
    generation_temperature: float = Field(default=0.1, ge=0, le=2)
    retrieval_limit: int = Field(default=10, ge=1, le=30)
    relevance_threshold: float = Field(default=0.30, ge=-1, le=1)
    visualization_max_points: int = Field(default=750, ge=50, le=2000)
    max_upload_mb: int = Field(default=100, ge=1, le=2048)
    max_upload_batch: int = Field(default=10, ge=1, le=50)
    embedding_batch_size: int = Field(default=16, ge=1, le=128)
    chunk_target_chars: int = Field(default=1500, ge=300, le=10000)
    chunk_max_chars: int = Field(default=2200, ge=500, le=20000)
    chunk_overlap_chars: int = Field(default=200, ge=0, le=2000)
    chunking_version: str = "page-blocks-v1"
    log_max_bytes: int = 5_000_000
    log_backup_count: int = 3

    @field_validator("host")
    @classmethod
    def validate_loopback_host(cls, value: str) -> str:
        try:
            address = ipaddress.ip_address(value)
        except ValueError as exc:
            raise ValueError("RAG_HOST must be a loopback IP address") from exc
        if not address.is_loopback:
            raise ValueError("RAG_HOST must remain loopback-only until authentication is added")
        return value

    @field_validator("ollama_base_url")
    @classmethod
    def validate_local_ollama(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("RAG_OLLAMA_BASE_URL must be a valid HTTP URL")
        if parsed.hostname == "localhost":
            return value.rstrip("/")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError as exc:
            raise ValueError("Ollama must use a loopback address in the local profile") from exc
        if not address.is_loopback:
            raise ValueError("Ollama must use a loopback address in the local profile")
        return value.rstrip("/")

    @field_validator("chunk_max_chars")
    @classmethod
    def validate_chunk_sizes(cls, value: int, info) -> int:
        target = info.data.get("chunk_target_chars", 1500)
        if value < target:
            raise ValueError("chunk_max_chars must be at least chunk_target_chars")
        return value

    @property
    def database_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def vector_path(self) -> Path:
        return self.data_dir / "qdrant"

    @property
    def pdf_path(self) -> Path:
        return self.data_dir / "pdfs"

    @property
    def temp_path(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "logs" / "app.log"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def prepare_directories(self) -> None:
        self.data_dir = self.data_dir.resolve()
        self.frontend_dist = self.frontend_dist.resolve()
        for path in (self.data_dir, self.vector_path, self.pdf_path, self.temp_path, self.log_path.parent):
            path.mkdir(parents=True, exist_ok=True)
