from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["ollama", "openai_compatible"]
StructuredOutput = Literal["json_schema", "json_object", "prompt_only"]
LEGACY_ENV_KEYS = (
    "RAG_DATA_DIR", "RAG_HOST", "RAG_PORT", "RAG_OLLAMA_BASE_URL", "RAG_LLM_MODEL",
    "RAG_EMBEDDING_MODEL", "RAG_CONTEXT_SIZE", "RAG_GENERATION_MAX_TOKENS",
    "RAG_GENERATION_TEMPERATURE", "RAG_RETRIEVAL_LIMIT", "RAG_RELEVANCE_THRESHOLD",
    "RAG_VISUALIZATION_MAX_POINTS", "RAG_MAX_UPLOAD_MB", "RAG_MAX_UPLOAD_BATCH",
    "RAG_EMBEDDING_BATCH_SIZE", "RAG_CHUNK_TARGET_CHARS", "RAG_CHUNK_MAX_CHARS",
    "RAG_CHUNK_OVERLAP_CHARS", "RAG_CHUNKING_VERSION", "RAG_LOG_MAX_BYTES",
    "RAG_LOG_BACKUP_COUNT",
)


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ServerConfig(FrozenModel):
    app_name: str = "Local RAG Technical Knowledge Assistant"
    environment: str = "production"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    data_dir: Path = Path("data")
    frontend_dist: Path = Path("frontend/dist")

    @field_validator("host")
    @classmethod
    def loopback_only(cls, value: str) -> str:
        try:
            if not ipaddress.ip_address(value).is_loopback:
                raise ValueError
        except ValueError as exc:
            raise ValueError("server.host must be a loopback IP address") from exc
        return value


class UploadConfig(FrozenModel):
    max_file_mb: int = Field(default=100, ge=1, le=2048)
    max_batch: int = Field(default=10, ge=1, le=50)
    embedding_batch_size: int = Field(default=16, ge=1, le=128)


class RetrievalConfig(FrozenModel):
    top_k: int = Field(default=10, ge=1, le=30)
    relevance_threshold: float = Field(default=0.30, ge=-1, le=1)


class GenerationBehavior(FrozenModel):
    context_size: int = Field(default=8192, ge=2048, le=32768)
    max_output_tokens: int = Field(default=800, ge=128, le=4096)
    temperature: float = Field(default=0.1, ge=0, le=2)


class ChunkingConfig(FrozenModel):
    target_chars: int = Field(default=1500, ge=300, le=10000)
    max_chars: int = Field(default=2200, ge=500, le=20000)
    overlap_chars: int = Field(default=200, ge=0, le=2000)
    version: str = Field(default="page-blocks-v1", min_length=1, max_length=60)

    @model_validator(mode="after")
    def consistent_sizes(self) -> ChunkingConfig:
        if self.max_chars < self.target_chars:
            raise ValueError("chunking.max_chars must be at least target_chars")
        if self.overlap_chars >= self.target_chars:
            raise ValueError("chunking.overlap_chars must be smaller than target_chars")
        return self

    def fingerprint(self) -> str:
        raw = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return f"{self.version}:{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


class VisualizationConfig(FrozenModel):
    max_points: int = Field(default=750, ge=50, le=2000)


class LoggingConfig(FrozenModel):
    max_bytes: int = Field(default=5_000_000, ge=100_000)
    backup_count: int = Field(default=3, ge=1, le=20)


class AppFile(FrozenModel):
    server: ServerConfig
    upload: UploadConfig
    retrieval: RetrievalConfig
    generation: GenerationBehavior
    chunking: ChunkingConfig
    visualization: VisualizationConfig
    logging: LoggingConfig


def endpoint_location(base_url: str) -> Literal["local", "external"]:
    hostname = urlparse(base_url).hostname or ""
    if hostname == "localhost":
        return "local"
    try:
        return "local" if ipaddress.ip_address(hostname).is_loopback else "external"
    except ValueError:
        return "external"


def _validate_endpoint(value: str, provider: Provider) -> str:
    value = value.rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("base_url must be a valid HTTP URL")
    if endpoint_location(value) == "external" and parsed.scheme != "https":
        raise ValueError("remote model endpoints must use HTTPS")
    if provider == "openai_compatible" and not parsed.path.rstrip("/").endswith("/v1"):
        raise ValueError("OpenAI-compatible base_url must end with /v1")
    if provider == "ollama" and parsed.path.rstrip("/") not in {"", "/"}:
        raise ValueError("Ollama base_url must be the server root without /v1")
    return value


class GenerationModelConfig(FrozenModel):
    provider: Provider
    base_url: str
    model: str = Field(min_length=1)
    structured_output: StructuredOutput = "json_schema"
    timeout_seconds: float = Field(default=120, gt=0, le=600)

    @model_validator(mode="after")
    def valid_url(self) -> GenerationModelConfig:
        object.__setattr__(self, "base_url", _validate_endpoint(self.base_url, self.provider))
        return self


class EmbeddingModelConfig(FrozenModel):
    provider: Provider
    base_url: str
    model: str = Field(min_length=1)
    revision: str = ""
    timeout_seconds: float = Field(default=120, gt=0, le=600)

    @model_validator(mode="after")
    def valid_url(self) -> EmbeddingModelConfig:
        object.__setattr__(self, "base_url", _validate_endpoint(self.base_url, self.provider))
        return self


class ModelsFile(FrozenModel):
    generation: GenerationModelConfig
    embedding: EmbeddingModelConfig


class PromptConfig(FrozenModel):
    retrieval_instruction: str
    standalone_query_instruction: str
    answer_system: str
    repair_instruction: str

    @field_validator("*")
    @classmethod
    def nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("prompts cannot be blank")
        return value


class PromptsFile(FrozenModel):
    prompts: PromptConfig


class SecretEnvironment(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="RAG_", extra="ignore")
    config_dir: Path = Path("config")
    generation_api_key: SecretStr = SecretStr("")
    embedding_api_key: SecretStr = SecretStr("")


class Settings(FrozenModel):
    app: AppFile
    models: ModelsFile
    prompts: PromptConfig
    config_sources: dict[str, str]
    warnings: tuple[str, ...] = ()
    generation_api_key: SecretStr = SecretStr("")
    embedding_api_key: SecretStr = SecretStr("")

    @property
    def app_name(self): return self.app.server.app_name
    @property
    def environment(self): return self.app.server.environment
    @property
    def host(self): return self.app.server.host
    @property
    def port(self): return self.app.server.port
    @property
    def data_dir(self): return self.app.server.data_dir.resolve()
    @property
    def frontend_dist(self): return self.app.server.frontend_dist.resolve()
    @property
    def max_upload_mb(self): return self.app.upload.max_file_mb
    @property
    def max_upload_batch(self): return self.app.upload.max_batch
    @property
    def embedding_batch_size(self): return self.app.upload.embedding_batch_size
    @property
    def retrieval_limit(self): return self.app.retrieval.top_k
    @property
    def relevance_threshold(self): return self.app.retrieval.relevance_threshold
    @property
    def context_size(self): return self.app.generation.context_size
    @property
    def generation_max_tokens(self): return self.app.generation.max_output_tokens
    @property
    def generation_temperature(self): return self.app.generation.temperature
    @property
    def chunk_target_chars(self): return self.app.chunking.target_chars
    @property
    def chunk_max_chars(self): return self.app.chunking.max_chars
    @property
    def chunk_overlap_chars(self): return self.app.chunking.overlap_chars
    @property
    def chunking_version(self): return self.app.chunking.fingerprint()
    @property
    def visualization_max_points(self): return self.app.visualization.max_points
    @property
    def log_max_bytes(self): return self.app.logging.max_bytes
    @property
    def log_backup_count(self): return self.app.logging.backup_count
    @property
    def llm_model(self): return self.models.generation.model
    @property
    def embedding_model(self): return self.models.embedding.model
    @property
    def database_path(self): return self.data_dir / "app.db"
    @property
    def vector_path(self): return self.data_dir / "qdrant"
    @property
    def pdf_path(self): return self.data_dir / "pdfs"
    @property
    def temp_path(self): return self.data_dir / "tmp"
    @property
    def log_path(self): return self.data_dir / "logs" / "app.log"
    @property
    def max_upload_bytes(self): return self.max_upload_mb * 1024 * 1024

    def prepare_directories(self) -> None:
        for path in (self.data_dir, self.vector_path, self.pdf_path, self.temp_path, self.log_path.parent):
            path.mkdir(parents=True, exist_ok=True)

    def sanitized(self) -> dict:
        return {"sources": self.config_sources, "app": self.app.model_dump(mode="json"),
                "models": self.models.model_dump(mode="json"), "warnings": list(self.warnings)}


def _dotenv_keys(path: Path = Path(".env")) -> set[str]:
    if not path.is_file():
        return set()
    return {match.group(1).upper() for line in path.read_text(encoding="utf-8-sig").splitlines()
            if (match := re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line))}


def _read_toml(config_dir: Path, name: str, model_type):
    local, example = config_dir / f"{name}.toml", config_dir / f"{name}.example.toml"
    source = local if local.is_file() else example
    if not source.is_file():
        raise ValueError(f"Missing configuration file: {local} (and fallback {example})")
    try:
        with source.open("rb") as handle:
            return model_type.model_validate(tomllib.load(handle)), str(source.resolve())
    except Exception as exc:
        raise ValueError(f"Invalid configuration in {source}: {exc}") from exc


def load_settings(config_dir: Path | None = None) -> Settings:
    secrets = SecretEnvironment()
    root = (config_dir or secrets.config_dir).resolve()
    app, app_source = _read_toml(root, "app", AppFile)
    models, models_source = _read_toml(root, "models", ModelsFile)
    prompts, prompts_source = _read_toml(root, "prompts", PromptsFile)
    configured = {key.upper() for key in os.environ} | _dotenv_keys()
    warnings = tuple(f"{key} is deprecated and ignored; move it to the TOML configuration"
                     for key in LEGACY_ENV_KEYS if key in configured)
    for endpoint, key, label in ((models.generation, secrets.generation_api_key, "generation"),
                                 (models.embedding, secrets.embedding_api_key, "embedding")):
        if endpoint.provider == "openai_compatible" and endpoint_location(endpoint.base_url) == "external" and not key.get_secret_value():
            raise ValueError(f"RAG_{label.upper()}_API_KEY is required for an external endpoint")
    return Settings(app=app, models=models, prompts=prompts.prompts,
                    config_sources={"app": app_source, "models": models_source, "prompts": prompts_source},
                    warnings=warnings, generation_api_key=secrets.generation_api_key,
                    embedding_api_key=secrets.embedding_api_key)
