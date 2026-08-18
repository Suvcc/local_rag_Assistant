# Local RAG Assistant — User and Operations Guide

This guide explains how to install, run, use, maintain, and recover the application on Windows. The normal entry point is `Start Local RAG.cmd`; the vector-reset launcher is a recovery tool and should not be used for routine startup.

## 1. What the application does

The application organizes PDFs into independent knowledge bases. It extracts text by physical page, creates overlapping chunks, embeds the chunks, and stores their vectors locally in Qdrant. When you ask a question, it retrieves similar chunks from the selected knowledge base and asks the configured generation model to answer.

Grounded answer blocks carry validated citations. Clicking a citation opens the stored PDF at the physical page from which the chunk was extracted. Chat history is held in the browser session; refreshing, clearing the chat, or switching knowledge bases removes that conversation state.

The application supports three provider arrangements:

- **Fully local:** Ollama performs generation and embedding; internet is unnecessary after installation and model downloads.
- **Fully remote:** an OpenAI-compatible API performs both operations.
- **Mixed:** one operation is local and the other is remote.

## 2. First-time setup

### Requirements

- Windows PowerShell.
- Python 3.12, 3.13, or 3.14.
- Node.js and npm for source installations.
- Ollama for local models, or API credentials for a remote provider.

Open PowerShell in the project folder.

### Install Python dependencies

Preferred, when `uv` is installed:

```powershell
uv sync --extra dev --extra notebook
```

Standard Python alternative:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,notebook]"
```

### Install and build the frontend

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
```

### Create personal configuration

```powershell
Copy-Item .env.example .env
Copy-Item config/app.example.toml config/app.toml
Copy-Item config/models.example.toml config/models.toml
Copy-Item config/prompts.example.toml config/prompts.toml
```

These personal files are ignored by Git. If a personal TOML file does not exist, the corresponding tracked `.example.toml` file is used automatically.

## 3. Configure models

The `[generation]` and `[embedding]` blocks in `config/models.toml` are independent. Changing generation does not invalidate document vectors. Changing embeddings usually does.

### Fully local Ollama profile

Prepare the tested models:

```powershell
ollama pull ministral-3:8b
ollama create ministral-rag:8b -f Modelfile.rag
ollama pull qwen3-embedding:8b
ollama list
```

`ministral-rag:8b` is a local Ollama model created from `ministral-3:8b`. `Modelfile.rag` sets `num_ctx` to `8192`, giving the model enough room for the system instructions, schema, retrieved chunks, question, and answer.

Use this configuration:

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

Leave both API keys blank in `.env` for this profile.

### OpenAI profile

Use:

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

Set the secrets in `.env`:

```env
RAG_CONFIG_DIR=config
RAG_GENERATION_API_KEY=your-key
RAG_EMBEDDING_API_KEY=your-key
```

Do not add quotation marks around the keys and do not commit `.env`.

### Mixed profile

Copy the generation block from one profile and the embedding block from the other. For example, OpenAI generation can use local Ollama embeddings. Only the external operation requires its matching API key.

### URL and structured-output rules

- Ollama uses `provider = "ollama"` and a root URL such as `http://127.0.0.1:11434`. Do not append `/v1`.
- OpenAI-compatible providers use a URL ending in `/v1`.
- Remote endpoints require HTTPS. Loopback endpoints may use HTTP.
- `json_schema` is preferred when supported.
- `json_object` is a fallback for compatible servers that support JSON mode but not the standard schema request.
- `prompt_only` is the least constrained fallback. The backend still validates every answer and citation.

For a self-hosted OpenAI-compatible embedding model whose weights can change behind the same name, set `revision` to a stable version identifier and update it whenever the deployed weights change.

## 4. Start and stop

### Normal start

Double-click:

```text
Start Local RAG.cmd
```

Or run:

```powershell
.\scripts\start.ps1
```

The launcher:

1. Validates configuration.
2. Checks whether the compiled frontend matches its source.
3. Rebuilds a stale frontend only when npm and local `frontend/node_modules` tools already exist.
4. Checks configured Ollama models when applicable.
5. Opens the browser and starts FastAPI on `http://127.0.0.1:8000` by default.

Startup never installs packages, downloads models, or accesses a package registry.

### Stop

Return to the terminal window running the application and press `Ctrl+C`. Close every terminal still running the backend before opening the vector-store notebook, running evaluation, resetting, or reindexing.

If port 8000 is already in use, choose another port:

```powershell
.\scripts\start.ps1 -Port 8010
```

### Confirm health and configuration

Open `http://127.0.0.1:8000/api/health`, or run:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

Print the resolved non-secret configuration:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

Configuration is read only during startup. Restart the application after editing `.env` or any TOML file.

## 5. Normal use

### Create and populate a knowledge base

1. Create a knowledge base or select an existing one.
2. Drag one or more PDFs onto the upload area, or use the file picker.
3. Wait until each uploaded document reports `Ready`.
4. Ask questions in the chat panel.
5. Click citation chips to inspect the source page.

The default upload limits are 100 MB per PDF and 10 files per batch. Files are processed by one background ingestion worker, so a batch is queued and embedded document by document.

### Document states

| State | Meaning |
|---|---|
| `Unindexed` | The PDF and metadata exist, but its vectors have been intentionally removed |
| `Queued` | Waiting for the ingestion worker |
| `Processing` | Text is being extracted, embedded, and written to Qdrant |
| `Ready` | Searchable and available to chat/visualization |
| `Failed` | Indexing stopped; the UI or log contains the reason |
| `Deleting` | Storage cleanup is in progress |

If the application stops during processing, documents left in `Processing` are returned to `Queued` at the next startup.

### PDF support

The application accepts readable PDFs with extractable text. It rejects encrypted, corrupt, fake, empty, and wholly image-only PDFs. OCR is not included, so scan-only books must be OCR-processed before upload. Uploading the same PDF twice to the same knowledge base is rejected by its SHA-256 hash.

Deleting a document permanently removes its vectors, stored PDF, and database record. Deleting a knowledge base permanently removes all of its documents and data.

### Answers and citations

- `Grounded` means the answer is supported by retrieved document chunks.
- `Mixed` combines grounded passages with clearly separated general model knowledge.
- `General` means the retrieved chunks did not support a grounded answer.

The backend validates the structured response and rejects citation IDs that were not in the retrieval result. A page citation is the physical PDF page saved with the chunk, not necessarily the printed page number visible inside the book.

### 2D embedding visualization

Use **Visualize embeddings** to project stored chunk vectors into a 2D t-SNE map. Hover over a point for document, physical page, chunk number, and preview. Click to pin details; filter by document or open the selected source page.

This map is exploratory. It may sample large indexes and t-SNE distorts global distance, so visual separation is not a pass/fail evaluation of retrieval quality.

## 6. Understand index compatibility

Every vector in the shared Qdrant collection must belong to the same embedding space and chunking method. The application records an index fingerprint containing the embedding provider, endpoint, model, revision, vector dimension, and chunking fingerprint.

These changes require only a restart and do **not** require reindexing:

- Generation provider or model.
- Generation context/output settings and temperature.
- Prompts.
- Retrieval top-k or threshold.
- Upload, visualization, or logging settings.

These changes make the existing index incompatible:

- Embedding provider or endpoint.
- Embedding model or declared revision.
- Returned embedding dimension.
- Chunk target, maximum, overlap, or algorithm version.

The protection prevents vectors from different embedding spaces from being mixed. It applies to the shared collection even when you create a new knowledge base, which is why uploading into a new knowledge base can still produce the incompatibility message after an embedding change.

## 7. Reset vectors and selectively rebuild

Use this method when you changed embeddings or chunking but do not want to pay or wait to embed every stored document immediately.

1. Stop the web application with `Ctrl+C`.
2. Shut down the vector-store notebook kernel and close any evaluation command.
3. Double-click `Reset Local RAG Vector Index.cmd`.
4. Read the warning and enter `Y`.
5. Start `Start Local RAG.cmd` again.
6. Existing documents now show `Unindexed`.
7. Open only the knowledge base you need and click **Index documents**.

The reset deletes only `data/qdrant` and the stored index fingerprint. It preserves:

- Knowledge bases.
- Original PDFs.
- SQLite document records.
- Evaluation reports.
- Configuration.

The reset performs no embedding calls and has no embedding API cost. The **Index documents** button queues only unindexed documents in the selected knowledge base. New uploads can be indexed normally before old knowledge bases are rebuilt.

Do not use this procedure just because the generation model changed.

## 8. Rebuild all vectors

Use a full reindex only when every stored document should become searchable immediately under the current embedding and chunking configuration.

1. Stop the web application, notebook kernel, and every process using Qdrant.
2. Confirm that the configured embedding provider is available.
3. Run:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

4. Wait for `Reindex completed successfully.`
5. Start the web application again.

The command recreates the vector collection and embeds every stored PDF. It preserves PDFs, knowledge bases, and SQLite records. With a remote embedding provider, all document chunks are sent again and can incur API usage charges.

There is currently no `Reindex Local RAG.cmd`; use the command above. The existing `Reset Local RAG Vector Index.cmd` is intentionally different because it does not immediately re-embed anything.

## 9. Which recovery action should I choose?

| Situation | Correct action |
|---|---|
| Changed only the generation model/provider | Restart the application |
| Changed prompts, top-k, threshold, or output limits | Restart the application |
| Changed embedding model/provider/revision/dimension | Reset selectively or full reindex |
| Changed chunk target/max/overlap/version | Reset selectively or full reindex |
| Want to rebuild only one old knowledge base | Reset, restart, then click **Index documents** in that knowledge base |
| Want every stored document rebuilt now | Run `rag-assistant reindex` |
| A single uploaded PDF failed for a PDF-specific reason | Fix/replace that PDF; do not reset the whole index |
| Qdrant says the folder is already accessed | Stop the other backend/notebook/evaluation process; do not delete data |
| Only retrieval settings changed | Restart; vectors are still valid |

## 10. Vector-store notebook

`notebooks/rag_vector_store_investigation.ipynb` is a read-only investigation tool for the production index. It can display chunk counts, metadata, stored vectors, similarity examples, a hoverable 2D map, and production-style retrieval. Its alternate chunking experiments remain in memory and do not write to Qdrant.

Before opening its live Qdrant client:

1. Stop `Start Local RAG`.
2. Run the notebook setup cells in order.
3. Run the cleanup cell when finished.
4. Use **Kernel > Shut Down Kernel** (or the equivalent VS Code command) before restarting the web application.

If the cleanup cell says `NameError: vectors is not defined`, that kernel never created the `vectors` client. Shut down/restart the kernel anyway; that releases every client owned by it.

## 11. Evaluation

The same one-process Qdrant rule applies to evaluation: stop the web application and notebook kernel first.

Run the prepared book evaluation:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --knowledge-base Evaluation
```

Add detailed retrieval and raw-generation traces:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --knowledge-base Evaluation --debug
```

Run a custom dataset and choose the report path:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate --dataset eval/questions.jsonl --knowledge-base Evaluation --report eval/reports/latest.md --debug
```

Reports are Markdown. Debug files are JSONL and can contain complete retrieved document chunks, questions, and raw model output; keep them private. See [the evaluation guide](../eval/README.md) for the dataset format and metrics.

## 12. Troubleshooting

### The application says the embedding model or chunking configuration changed

Cause: the configured embedding identity or chunking fingerprint does not match the existing shared index.

Action: verify that the new configuration is intentional. If it is, use the selective reset procedure in section 7 or full reindex in section 8. If it is accidental, restore the previous embedding/chunk settings and restart.

### Qdrant reports `AlreadyLocked` or “already accessed by another instance”

Cause: embedded Qdrant permits only one process to open `data/qdrant`.

Action: stop the web application, evaluation command, and notebook kernel. Check for a second terminal still running Python. Once the owning process exits, rerun the command. Do not delete the Qdrant directory to solve an ordinary lock.

### A document stays `Queued` or `Processing`

First allow for embedding speed: remote API latency, local CPU/GPU resources, model size, chunk count, and `embedding_batch_size` all affect duration. A 7-page dense PDF may contain more chunks than a much longer sparse PDF.

If it does not progress:

1. Check `data/logs/app.log`.
2. Open `/api/health` and verify the embedding provider.
3. For Ollama, run `ollama list` and confirm the exact tag; check that Ollama is running.
4. For a remote provider, check the API key, internet connection, quota/rate limits, and endpoint.
5. Stop any notebook or second process that may hold Qdrant.
6. Restart the application. Interrupted `Processing` documents are queued again automatically.

Do not reset the entire index unless the log reports index incompatibility or a vector-dimension problem.

### Chat returns `503 Service Unavailable` or “answer generation failed”

Check `data/logs/app.log` for the provider response. Common causes are:

- Missing/invalid remote API key (`401`).
- Rate limit or quota (`429`).
- Wrong model ID.
- Provider timeout or no internet.
- Unsupported structured-output mode.
- Ollama not running or the requested model not installed.

For OpenAI, confirm the base URL is `https://api.openai.com/v1`, the generation key is set, and the configured model is available to the account. For a smaller local server, try `structured_output = "json_object"` only if it does not implement schema-constrained output correctly.

### Chat returns an invalid/verifiable-answer error

The generation model returned truncated JSON, the wrong schema, or unknown source IDs after retries. Confirm the local model context is large enough. For the included Ministral profile, recreate `ministral-rag:8b` from `Modelfile.rag` so `num_ctx = 8192` is applied. Also verify that `config/app.toml` has a compatible generation context and output-token budget.

### Ollama model warning appears at startup

Run:

```powershell
ollama list
```

The configured tag must match exactly, including suffixes such as `:8b`. If absent, pull it or create it from `Modelfile.rag`. If both models are listed and `/api/health` reports them healthy, the application is usable even if a launcher warning was printed.

### Configuration fails before startup

Run:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

Read the named file and validation field in the error. Typical mistakes are:

- Using HTTP for a non-loopback remote endpoint.
- Omitting `/v1` from an OpenAI-compatible URL.
- Adding `/v1` to an Ollama URL.
- Missing `RAG_GENERATION_API_KEY` or `RAG_EMBEDDING_API_KEY` for an external provider.
- Leaving duplicate active TOML keys while commenting/uncommenting provider profiles.
- Using legacy `RAG_LLM_MODEL`, `RAG_EMBEDDING_MODEL`, or other old `.env` settings. Legacy non-secret settings are ignored and must be moved into TOML.

### Frontend is missing, stale, or does not show a new feature

From the project directory:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
```

The launcher compares a source fingerprint with `frontend/dist/build-state.json`. It automatically rebuilds only when the local TypeScript/Vite dependencies already exist. It never installs them automatically. Restart after a successful build and hard-refresh the browser if needed.

### Upload is rejected

- Password-protected PDFs are unsupported.
- Image-only/scanned PDFs need OCR before upload.
- The file must have a real `%PDF-` signature.
- The default maximum is 100 MB per file and 10 files per batch.
- A duplicate PDF cannot be uploaded twice to the same knowledge base.

### Port 8000 is already in use

Stop the old backend terminal or start on another port:

```powershell
.\scripts\start.ps1 -Port 8010
```

### Offline mode does not work

Both model providers must point to loopback/local services, and their model files must already be installed. OpenAI or any external endpoint requires internet. npm is not needed at normal runtime when `frontend/dist` is already current, but Ollama must still be running locally.

## 13. Logs and diagnostics

The default log is:

```text
data/logs/app.log
```

Inspect recent lines in PowerShell:

```powershell
Get-Content data\logs\app.log -Tail 100
```

Normal application logs record statuses, identifiers, timings, and errors without API keys. Evaluation debug JSONL is different: it deliberately records source text and raw responses for diagnosis.

Useful diagnostic commands:

```powershell
.\.venv\Scripts\rag-assistant.exe config
ollama list
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

## 14. Backup and restore

Stop the web application, notebook, and evaluation process before copying data. Back up:

- The complete configured data directory (normally `data/`).
- `.env`, stored securely.
- Personal `config/app.toml`, `config/models.toml`, and `config/prompts.toml`.
- The exact embedding provider, endpoint, model, revision, and chunking values.

Restore the data and matching configuration together. If the restored embedding/chunking fingerprint differs from the active configuration, choose selective reset or full reindex.

## 15. Offline preparation

A fully local runtime works without internet only after dependencies, the frontend build, Ollama, and model files have been obtained.

To prepare an offline bundle on an internet-connected machine:

```powershell
.\scripts\prepare-offline.ps1 -Python312 C:\Path\To\python.exe
```

Optional arguments can include an Ollama ZIP and Ollama models directory. On the offline machine, run the copied installer from the bundle project directory:

```powershell
.\scripts\install-offline.ps1 -Python312 C:\Path\To\python.exe
```

Then configure local providers and start the application. The packaged frontend can run without Node or frontend source as long as `frontend/dist/index.html` is present.

## 16. CLI and API reference

CLI commands:

```text
rag-assistant serve             Start the FastAPI application
rag-assistant config            Print resolved non-secret configuration
rag-assistant reset-index       Delete vectors and mark documents unindexed
rag-assistant reindex           Rebuild vectors for every stored document
rag-assistant evaluate          Run a chosen evaluation dataset
rag-assistant evaluate-books    Run the prepared book evaluation
```

Main API routes:

- `GET /api/health`
- `GET/POST /api/knowledge-bases`
- `DELETE /api/knowledge-bases/{id}`
- `GET/POST /api/knowledge-bases/{id}/documents`
- `POST /api/knowledge-bases/{id}/index`
- `GET /api/knowledge-bases/{id}/embedding-visualization`
- `GET/DELETE /api/documents/{id}`
- `GET /api/documents/{id}/file`
- `POST /api/chat/query`

API errors use `{ "code": "...", "message": "...", "details": ... }`.

## 17. Privacy and security

- Fully local providers keep embedding and generation requests on the computer.
- External generation receives the user question, recent chat context, and retrieved PDF chunks.
- External embedding receives document chunks and retrieval queries.
- The server is restricted to a loopback IP by configuration validation and has no authentication.
- API keys belong only in `.env` and are excluded from configuration/health output.
- Evaluation debug traces may contain sensitive document text and should not be shared casually.
