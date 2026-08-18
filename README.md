# Local RAG Technical Knowledge Assistant

A Windows-first PDF question-answering application. It turns PDF collections into separate knowledge bases, retrieves the most relevant page-level chunks, and produces answers with citations that open the original PDF at the physical page used as evidence.

The same application supports:

- Fully local generation and embeddings through Ollama.
- OpenAI or another OpenAI-compatible API.
- Mixed operation, such as OpenAI generation with local Ollama embeddings.
- Multi-file drag-and-drop upload and background indexing.
- Page citations, an integrated PDF viewer, and a 2D embedding map.
- Evaluation reports, per-query debug traces, and a vector-store investigation notebook.

For step-by-step installation, normal operation, index recovery, and troubleshooting, see the [User and Operations Guide](docs/USER_GUIDE.md).

## How the RAG pipeline works

1. **PDF validation and storage** — An upload is checked for its extension, PDF signature, size, readability, encryption, and duplicate SHA-256 hash inside the selected knowledge base. The original PDF is kept under the configured data directory.
2. **Page-preserving extraction** — PyMuPDF reads ordered text blocks from each physical PDF page. Pages without extractable text are skipped. OCR is not performed.
3. **Chunking** — Each page is split independently using character-based target, maximum, and overlap settings. A chunk never crosses a physical page boundary. `chunk_index` starts at `0` again on every page; the complete chunk identity is document + page + chunk index.
4. **Embedding** — Chunk text is sent in batches to the configured embedding provider. Each returned vector is stored in embedded Qdrant with the knowledge-base ID, document ID and name, physical page number, chunk index, file hash, and chunk text.
5. **Query preparation** — A new question is used directly. A follow-up question is first rewritten into a standalone query using up to the last eight chat messages. The retrieval instruction is prepended before the query is embedded.
6. **Retrieval** — Qdrant performs cosine-similarity search inside the selected knowledge base only. The default configuration requests the best 10 chunks and discards scores below `0.30`.
7. **Structured generation** — The question, recent history, and retrieved chunks are sent to the generation provider. The model must return a structured `grounded`, `mixed`, or `general` answer. Invalid JSON and invalid structures are retried.
8. **Citation validation** — The backend accepts citations only when their source IDs belong to the retrieved chunks. Valid source IDs are converted into document and physical-page links. The model cannot invent an accepted citation.

The retrieval threshold and top-k control which chunks reach generation. They do not change stored vectors. Embedding or chunking changes do change the vector space and require an index rebuild.

## Architecture and data

| Layer | Implementation | Responsibility |
|---|---|---|
| Web interface | React, TypeScript, Vite, React Query, React-PDF | Knowledge bases, uploads, chat, citations, PDF viewing, and visualization |
| API | FastAPI and Pydantic | HTTP routes, validation, lifecycle, and structured responses |
| Metadata | SQLAlchemy and SQLite | Knowledge bases, document records, statuses, and index fingerprint |
| PDF processing | PyMuPDF | Validation and page-preserving text extraction |
| Vector store | Qdrant local mode | Cosine-ranked chunk vectors and payload metadata |
| Model access | Ollama native APIs and OpenAI-compatible APIs | Embedding, query rewriting, and answer generation |
| Evaluation | Python CLI | Retrieval, citations, answer mode, failures, reports, and debug JSONL |

Runtime data is kept under `data/` by default:

```text
data/
├── app.db          # SQLite metadata
├── pdfs/           # Stored source PDFs
├── qdrant/         # Vector collection
├── tmp/            # Temporary uploads
└── logs/app.log    # Rotating application log
```

Qdrant is embedded rather than a separate server. Only one process can open `data/qdrant` at a time. Stop the web application before running the notebook, evaluation CLI, reset, or full reindex.

## Repository structure

```text
backend/app/                         FastAPI application and RAG services
frontend/src/                        React user interface
config/*.example.toml                Tracked configuration templates
data/                                Local runtime data (Git-ignored)
docs/USER_GUIDE.md                   Setup and operations manual
eval/                                Evaluation datasets, fixtures, and reports
notebooks/rag_vector_store_investigation.ipynb
scripts/                             Startup, frontend, offline, and test helpers
Start Local RAG.cmd                  Normal Windows launcher
Reset Local RAG Vector Index.cmd     Vector-only recovery launcher
Modelfile.rag                        Ollama model with an 8192-token context
```

## Quick start on Windows

### 1. Install prerequisites

- Python 3.12, 3.13, or 3.14.
- Node.js and npm to install/build the frontend from source.
- Ollama when using local models, or credentials for an OpenAI-compatible service.

From the project directory, install Python dependencies with `uv`:

```powershell
uv sync --extra dev --extra notebook
```

Or use standard Python tooling:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,notebook]"
```

Install and build the frontend:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
```

### 2. Create personal configuration

```powershell
Copy-Item .env.example .env
Copy-Item config/app.example.toml config/app.toml
Copy-Item config/models.example.toml config/models.toml
Copy-Item config/prompts.example.toml config/prompts.toml
```

The application falls back to the tracked example TOML files when personal copies are absent. Personal TOML files and `.env` are Git-ignored.

### 3. Choose model providers

For the tested fully local Ollama profile, prepare the models:

```powershell
ollama pull ministral-3:8b
ollama create ministral-rag:8b -f Modelfile.rag
ollama pull qwen3-embedding:8b
ollama list
```

Then use this `config/models.toml`:

```toml
[generation]
provider = "ollama"
base_url = "http://127.0.0.1:11434"
model = "ministral-rag:8b"
structured_output = "json_schema"
timeout_seconds = 120

[embedding]
provider = "ollama"
base_url = "http://127.0.0.1:11434"
model = "qwen3-embedding:8b"
revision = ""
timeout_seconds = 120
```

For OpenAI generation and embeddings, place the keys in `.env`:

```env
RAG_CONFIG_DIR=config
RAG_GENERATION_API_KEY=your-key
RAG_EMBEDDING_API_KEY=your-key
```

And use:

```toml
[generation]
provider = "openai_compatible"
base_url = "https://api.openai.com/v1"
model = "gpt-5.4-nano"
structured_output = "json_schema"
timeout_seconds = 120

[embedding]
provider = "openai_compatible"
base_url = "https://api.openai.com/v1"
model = "text-embedding-3-small"
revision = ""
timeout_seconds = 120
```

Generation and embedding blocks are independent and may be mixed. Local URLs may use HTTP; remote endpoints must use HTTPS. OpenAI-compatible base URLs must end with `/v1`, while Ollama URLs must be the server root without `/v1`.

### 4. Start the application

Double-click `Start Local RAG.cmd`, or run:

```powershell
.\scripts\start.ps1
```

The launcher validates the compiled frontend, rebuilds it only when local npm dependencies are already available and the source changed, starts FastAPI, and opens `http://127.0.0.1:8000`. It never installs packages or downloads models during startup.

Check the resolved non-secret configuration with:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

## Configuration rules

Configuration is loaded once at startup. Restart after editing any file.

- `config/app.toml` controls the server, upload limits, retrieval, answer budget, chunking, visualization, and logging.
- `config/models.toml` independently selects generation and embedding providers.
- `config/prompts.toml` contains retrieval, rewrite, answer, and repair instructions.
- `.env` contains only the configuration directory and API secrets.
- `Modelfile.rag` configures the Ollama model context; it does not replace application prompts.

Changing generation, prompts, retrieval top-k/threshold, upload limits, logging, or visualization needs only a restart. Changing the embedding provider, endpoint, model, revision, vector dimension, or any chunking value makes the existing vector index incompatible.

When the index becomes incompatible, choose one recovery method:

- **Selective and cost-conscious:** stop every process using Qdrant, double-click `Reset Local RAG Vector Index.cmd`, restart the application, then click **Index documents** only in the knowledge bases you want to rebuild. PDFs and database records are preserved.
- **Rebuild everything now:** stop every process using Qdrant, then run `.\.venv\Scripts\rag-assistant.exe reindex`. All stored PDFs are embedded again, which can cost money with a remote embedding provider.

Do not reset or reindex when only the generation model changed.

## 2D embedding visualization

The visualization loads stored chunk vectors for ready documents and projects them to two dimensions with t-SNE. Points can be filtered by document and inspected by hover or click for document, physical page, chunk number, and text preview. A selected point can open its source page.

The plot is an exploratory neighborhood map. Distances are affected by t-SNE and sampling (up to the configured maximum), so it is not an accuracy metric and should not replace retrieval evaluation.

## Evaluation and investigation

Run the book evaluation and write a timestamped Markdown report:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --knowledge-base Evaluation --debug
```

Or run a custom JSONL dataset:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate --dataset eval/questions.jsonl --knowledge-base Evaluation --report eval/reports/latest.md --debug
```

Debug JSONL contains retrieved source text and raw model output. Treat it as sensitive. See [eval/README.md](eval/README.md) for dataset details.

The notebook at `notebooks/rag_vector_store_investigation.ipynb` inspects stored chunks/vectors, counts chunks by document, explores similarities, tests production-style retrieval, and runs in-memory chunking experiments. Stop the web server before opening the Qdrant client, and shut down the notebook kernel when finished.

## Development checks

```powershell
.\.venv\Scripts\python.exe -m pytest
Set-Location frontend
npm.cmd run test
npm.cmd run build
npm.cmd run test:e2e
```

## Privacy, offline use, and limits

A profile using only loopback Ollama or llama.cpp endpoints works without internet after Python/npm dependencies and model files have been prepared. If generation is external, the question and retrieved PDF passages leave the computer. If embeddings are external, document chunks and retrieval queries leave the computer.

Current limitations include PDF-only ingestion, no OCR for scanned/image-only pages, no authentication, session-only chat history, no reranker, and local single-process Qdrant storage.
