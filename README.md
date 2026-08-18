# Local RAG Technical Knowledge Assistant

A Windows-first technical knowledge application that turns PDF collections into searchable knowledge bases. It extracts page text, creates embeddings, retrieves relevant passages, and produces answers whose grounded paragraphs link back to the physical PDF pages.

The application can run fully locally with Ollama or llama.cpp, use OpenAI-compatible cloud APIs, or mix a local provider with a remote one. The interface always shows whether generation and embeddings are local or external.

## What the system does

1. A user creates a knowledge base and uploads PDFs.
2. The backend validates each PDF and extracts ordered text blocks page by page.
3. Text is split into overlapping chunks that never cross a physical page boundary.
4. The configured embedding provider converts chunks into vectors stored in local Qdrant storage.
5. A question is rewritten as a standalone retrieval query and embedded.
6. Similar chunks are retrieved only from the selected knowledge base.
7. The generation provider returns validated JSON containing grounded, mixed, or general content.
8. Grounded paragraphs receive citations only after their source IDs are checked against retrieved chunks.

V1 includes multiple knowledge bases, background indexing, deletion and restart recovery, session-only chat, citations, an internal PDF viewer, embedding visualization, evaluation tools, and offline packaging. OCR, agents, reranking, authentication, and non-PDF ingestion are outside V1.

## Technology

- FastAPI, Python 3.12, SQLAlchemy, and SQLite.
- Qdrant embedded local mode for vectors.
- PyMuPDF for PDF validation and page-preserving extraction.
- React, TypeScript, Vite, React Query, and React-PDF.
- Ollama native APIs or OpenAI-compatible chat and embedding APIs.

## Quick start

Requirements are a prepared `.venv`, a built frontend, and accessible configured models.

```powershell
Copy-Item .env.example .env
Copy-Item config/app.example.toml config/app.toml
Copy-Item config/models.example.toml config/models.toml
Copy-Item config/prompts.example.toml config/prompts.toml
notepad config/models.toml
```

The repository already works from the tracked examples when personal TOML files are absent. Personal files are ignored by Git, so edits survive pulls.

For the default Ollama profile, install the two model tags shown in `config/models.toml` and start Ollama. Then double-click `Start Local RAG.cmd` or run:

```powershell
.\scripts\start.ps1
```

Open `http://127.0.0.1:8000`. For backend-only troubleshooting, use `Start Backend.cmd`.

Print the resolved, secret-free configuration with:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

## Configuration

Configuration loads once at backend startup. Restart after every edit.

### `config/app.toml`

Controls paths, server port, upload limits, embedding batch size, retrieval top-k and threshold, answer limits, chunking, visualization, and logging.

Changing retrieval, generation, upload, logging, or visualization settings needs only a restart. Changing any chunking value requires reindexing.

### `config/models.toml`

Contains independent `[generation]` and `[embedding]` blocks. Each block supports:

- `provider = "ollama"` with a server-root URL such as `http://127.0.0.1:11434`.
- `provider = "openai_compatible"` with a URL ending in `/v1`.

Generation also selects `structured_output`:

- `json_schema` for providers supporting standard schema-constrained output.
- `json_object` for providers supporting JSON mode.
- `prompt_only` for minimal compatible servers.

All modes still validate the response and citations. `json_object` is a practical llama.cpp fallback if its schema behavior differs from the standard OpenAI shape.

Changing only generation does not require reindexing. Changing the embedding provider, endpoint, model, revision, dimension, or chunking requires:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

### `config/prompts.toml`

Contains the retrieval, follow-up rewrite, answer-system, and invalid-response repair instructions. Dynamic questions, history, sources, source IDs, and the JSON schema stay in Python.

`Modelfile.rag` is separate: it configures an Ollama model itself, while `prompts.toml` configures application requests.

### `.env`

`.env` contains only configuration discovery and secrets:

```env
RAG_CONFIG_DIR=config
RAG_GENERATION_API_KEY=
RAG_EMBEDDING_API_KEY=
```

Keys may remain empty for unauthenticated local servers. External OpenAI-compatible endpoints require the relevant key. Keys are never returned by health or configuration output.

Old `RAG_LLM_MODEL`, `RAG_EMBEDDING_MODEL`, `RAG_OLLAMA_BASE_URL`, retrieval, chunking, path, and limit variables are ignored with migration warnings. Move them into the corresponding TOML file.

## Provider examples

### Ollama for both operations

```toml
[generation]
provider = "ollama"
base_url = "http://127.0.0.1:11434"
model = "qwen3.5:9b"
structured_output = "json_schema"
timeout_seconds = 120

[embedding]
provider = "ollama"
base_url = "http://127.0.0.1:11434"
model = "qwen3-embedding:0.6b"
revision = ""
timeout_seconds = 120
```

### llama.cpp

Run a chat model and an embedding model as separate `llama-server` processes, then use their `/v1` addresses. The embedding server must be started with embedding and pooling enabled.

```toml
[generation]
provider = "openai_compatible"
base_url = "http://127.0.0.1:8080/v1"
model = "local-chat"
structured_output = "json_object"
timeout_seconds = 120

[embedding]
provider = "openai_compatible"
base_url = "http://127.0.0.1:8081/v1"
model = "local-embedding"
revision = "my-embedding-v1"
timeout_seconds = 120
```

### OpenAI generation with local embeddings

Set `RAG_GENERATION_API_KEY` in `.env`, configure generation with `https://api.openai.com/v1`, and leave the embedding block on Ollama or another local server. Retrieved PDF passages and the question are sent to the external generation provider; the UI displays this continuously.

## Development and verification

```powershell
.\.venv\Scripts\python.exe -m pytest
cd frontend
npm.cmd run test -- --run
npm.cmd run build
```

Run evaluation against an existing knowledge base:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate --dataset eval/questions.jsonl --knowledge-base Evaluation --report eval/reports/latest.md
```

Runtime data stays under the configured data directory: `app.db`, `qdrant/`, opaque PDF paths, temporary uploads, and text-free rotating logs. A fully local provider profile needs no runtime internet access. External provider profiles necessarily send the disclosed content over the network.

For setup, operations, troubleshooting, API details, and migration instructions, see [docs/USER_GUIDE.md](docs/USER_GUIDE.md).
