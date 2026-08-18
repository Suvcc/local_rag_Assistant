# Local RAG Assistant — User and Operations Guide

## 1. System overview

The application organizes technical PDFs into independent knowledge bases. PDFs are stored locally, text is extracted per physical page, chunks are embedded, and vectors are stored in local Qdrant storage. A question retrieves relevant chunks and a generation model produces validated grounded, mixed, or general output. Citation chips open the original PDF at the cited physical page.

Chat history stays in browser memory. It is cleared by refresh, explicit reset, or knowledge-base switching.

## 2. Install and start

The normal Windows setup requires Python 3.12, the prepared `.venv`, frontend dependencies/build assets, and the model servers selected in `config/models.toml`.

Create personal configuration files once:

```powershell
Copy-Item .env.example .env
Copy-Item config/app.example.toml config/app.toml
Copy-Item config/models.example.toml config/models.toml
Copy-Item config/prompts.example.toml config/prompts.toml
```

The tracked examples are used automatically if personal copies are absent. Personal TOML files and `.env` are ignored by Git.

Start the complete application by double-clicking `Start Local RAG.cmd` or running:

```powershell
.\scripts\start.ps1
```

For backend-only troubleshooting, double-click `Start Backend.cmd` or run:

```powershell
.\.venv\Scripts\python.exe -m backend.app.cli serve
```

Open `http://127.0.0.1:8000`. Stop the backend with `Ctrl+C`.

## 3. Configuration files

The backend reads configuration once during startup. Restart it after any edit.

### `config/app.toml`

- `[server]`: loopback host, port, runtime data directory, and compiled frontend path.
- `[upload]`: maximum PDF size, batch count, and embedding batch size.
- `[retrieval]`: top-k and cosine relevance threshold.
- `[generation]`: application prompt budget, output-token limit, and temperature.
- `[chunking]`: target size, hard maximum, overlap, and algorithm version.
- `[visualization]`: maximum projected points.
- `[logging]`: rotating log size and backup count.

Chunking changes alter stored vectors and require reindexing. The generation context value is an application budget; configure the actual server/model context in Ollama, llama.cpp, or the selected provider.

### `config/models.toml`

`[generation]` and `[embedding]` are independent. Each selects `ollama` or `openai_compatible`, so local and cloud services can be mixed.

Ollama URLs use the server root:

```toml
provider = "ollama"
base_url = "http://127.0.0.1:11434"
```

OpenAI-compatible URLs include `/v1`:

```toml
provider = "openai_compatible"
base_url = "http://127.0.0.1:8080/v1"
```

Remote endpoints must use HTTPS. Local loopback endpoints may use HTTP.

Generation `structured_output` accepts:

- `json_schema`: standard OpenAI JSON Schema request.
- `json_object`: JSON mode with the answer schema included in the prompt.
- `prompt_only`: no provider formatting constraint.

The backend validates every response regardless of mode and rejects unknown citation IDs.

For OpenAI-compatible embeddings, set `revision` to a stable identifier for the deployed weights. Change it whenever weights change behind an unchanged model name.

### `config/prompts.toml`

Edit the retrieval, follow-up rewrite, answer-system, and repair instructions here. Questions, history, sources, source IDs, and JSON Schema formatting remain in Python.

This file is unrelated to `Modelfile.rag`. The Modelfile creates/configures an Ollama model; `prompts.toml` controls instructions sent by this application.

### `.env`

```env
RAG_CONFIG_DIR=config
RAG_GENERATION_API_KEY=
RAG_EMBEDDING_API_KEY=
```

Leave keys blank for unauthenticated local servers. External OpenAI-compatible endpoints require a key. Never commit `.env`.

Inspect resolved settings without exposing secrets:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

## 4. Provider setup

### Native Ollama

Install Ollama, pull the exact generation and embedding tags in `models.toml`, and confirm them with:

```powershell
ollama list
```

The application uses Ollama’s native model, metadata, and embedding endpoints and its OpenAI-compatible chat endpoint.

### llama.cpp

Use separate servers when the chat and embedding models are different:

```powershell
llama-server -m chat-model.gguf --port 8080
llama-server -m embedding-model.gguf --embedding --pooling cls --port 8081
```

Configure `http://127.0.0.1:8080/v1` for generation and `http://127.0.0.1:8081/v1` for embeddings. Start with `structured_output = "json_object"`; use `json_schema` only after confirming the server accepts the standard OpenAI schema shape.

### OpenAI or another remote provider

Use the provider’s HTTPS `/v1` base URL and model ID, then set the appropriate key in `.env`. Official OpenAI uses `https://api.openai.com/v1`.

When generation is external, questions and retrieved PDF passages leave the machine. When embeddings are external, document chunks and questions leave the machine. The sidebar reports these states persistently.

## 5. Using the application

1. Create or select a knowledge base.
2. Upload one or more PDFs.
3. Wait for each document to become `ready`.
4. Ask a natural-language question.
5. Open citation chips to inspect the cited physical pages.
6. Use **Visualize embeddings** to inspect projected chunk neighborhoods.

Document states are `queued`, `processing`, `ready`, `failed`, and `deleting`. Encrypted, corrupted, and wholly image-only PDFs fail with a clear message because OCR is outside V1.

Deleting a document permanently removes its vectors, PDF, and metadata. Deleting a knowledge base does the same for all contained documents.

## 6. Model and chunk changes

Generation model, prompt, top-k, threshold, output, visualization, upload, and log changes require only a restart.

Embedding provider, endpoint, model, revision, dimension, or any chunking change makes the index incompatible. Rebuild it with:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

Stored PDFs and SQLite metadata are retained. Reindexing recreates vectors from the PDFs.

## 7. Migration from the old `.env`

Legacy settings are ignored and printed as warnings for one release. Move them as follows:

| Old variable | New location |
|---|---|
| `RAG_DATA_DIR`, `RAG_HOST`, `RAG_PORT` | `app.toml [server]` |
| `RAG_OLLAMA_BASE_URL`, `RAG_LLM_MODEL` | `models.toml [generation]` |
| `RAG_EMBEDDING_MODEL` | `models.toml [embedding]` |
| `RAG_CONTEXT_SIZE`, generation temperature/tokens | `app.toml [generation]` |
| `RAG_RETRIEVAL_LIMIT`, `RAG_RELEVANCE_THRESHOLD` | `app.toml [retrieval]` |
| Chunk size, overlap, and version variables | `app.toml [chunking]` |
| Upload, visualization, and log limits | matching `app.toml` sections |

After migrating, remove the legacy lines from `.env` to clear warnings. Preserve the same embedding identity and chunking values or run reindex.

## 8. Health and API

`GET /api/health` reports database, vector index, generation, and embedding health. Generation and embedding include provider, model, and `local` or `external` location.

Main routes:

- `GET/POST /api/knowledge-bases`
- `DELETE /api/knowledge-bases/{id}`
- `GET/POST /api/knowledge-bases/{id}/documents`
- `GET /api/knowledge-bases/{id}/embedding-visualization`
- `GET/DELETE /api/documents/{id}`
- `GET /api/documents/{id}/file`
- `POST /api/chat/query`
- `GET /api/health`

Errors use `{ "code": "...", "message": "...", "details": ... }`.

## 9. Testing and evaluation

```powershell
.\.venv\Scripts\python.exe -m pytest
cd frontend
npm.cmd run test -- --run
npm.cmd run build
```

Evaluation:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate --dataset eval/questions.jsonl --knowledge-base Evaluation --report eval/reports/latest.md
```

Evaluation reports retrieval hit rate, citation precision, citation recall, answer mode, failures, latency, and a recommended similarity threshold. Rerun evaluation whenever the embedding model changes.

## 10. Troubleshooting

- **Configuration error at startup:** run `rag-assistant config`; check the named TOML source, unknown keys, URL shape, and missing external API keys.
- **Model unavailable:** verify the exact model ID and endpoint. For Ollama, compare with `ollama list`.
- **llama.cpp embeddings fail:** confirm the server was started with `--embedding` and a pooling mode.
- **`index_incompatible`:** run `rag-assistant reindex` after confirming the intended embedding and chunk settings.
- **Invalid model response:** select a stronger structured-output mode if supported, use a more instruction-capable model, or adjust the prompts.
- **Upload failed:** encrypted, corrupt, and image-only PDFs are intentionally rejected.
- **Port already used:** run `.\scripts\start.ps1 -Port 8010`.
- **Frontend missing or stale:** run `npm.cmd run build` from `frontend`, or let the launcher validate/rebuild it.

Logs are stored under the configured data directory and contain identifiers, timings, and errors—not document text, questions, or API keys.

## 11. Backup and offline use

Stop the backend before copying the configured data directory. Back up the three TOML files and record the embedding provider/model/revision alongside the data.

A profile using only loopback Ollama or llama.cpp endpoints remains fully local after dependencies and model files are prepared. Any external provider profile requires network access and is not an offline deployment.
