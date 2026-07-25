# Local RAG Assistant — User and Operations Guide

This guide explains how to install, configure, start, use, maintain, test, and troubleshoot the Local RAG Technical Knowledge Assistant on Windows 11.

## 1. Understand the system

The application answers questions about local technical PDFs. It is not a general document editor and does not train a new model on uploaded files.

When a PDF is uploaded, the application extracts its text page by page, divides that text into page-preserving chunks, creates an embedding for every chunk, and stores those vectors locally. When a user asks a question, the application retrieves matching chunks and gives them to a local language model as evidence.

Three answer modes are possible:

| Mode | Meaning | What the interface shows |
| --- | --- | --- |
| `grounded` | Uploaded documents fully support the answer | Answer paragraphs with PDF/page citation chips |
| `mixed` | Documents support part of the answer | Cited paragraphs plus a separate uncited general-knowledge section |
| `general` | Retrieved documents do not support the answer | Only the labeled general-knowledge section |

The system accepts a grounded citation only when the model cites a source that was present in the retrieved context. The API then resolves that internal source to the actual document and physical page.

## 2. Important concepts

### Knowledge base

A knowledge base is an isolated collection of PDFs. Retrieval is filtered by the selected knowledge-base ID, so documents in another knowledge base are not searched.

Example organization:

- Electrical Maintenance
- Cooling Systems
- Network Operations
- Engineering Standards

Switching knowledge bases clears the visible chat to avoid mixing context between collections.

### Document status

| Status | Meaning |
| --- | --- |
| `queued` | The PDF is waiting for the single background ingestion worker |
| `processing` | Text is being extracted, chunked, embedded, and stored |
| `ready` | The document is available for retrieval and chat |
| `failed` | Validation or indexing failed; the UI shows a diagnostic message |
| `deleting` | Vectors, file, and metadata are being removed |

Only `ready` documents are used for questions.

### Physical page number

Citations use the 1-based physical PDF page number. A document may print a different number in its header or footer; the PDF viewer page is authoritative for this application.

### Generator and embedding model

- The **generator** writes the answer and follows the grounded-answer JSON schema.
- The **embedding model** converts document chunks and questions into comparable vectors.

The two model names are configured independently and must match exact tags reported by `ollama list`.

## 3. Requirements

For normal use:

- Windows 11.
- Python 3.12 to 3.14.
- Ollama installed and running locally.
- One generation model and one embedding model installed in Ollama.
- Enough disk space for model files, PDFs, and the vector index.
- A modern local browser.

Node.js is needed only to install, modify, test, or rebuild the frontend. It is not required when `frontend/dist/` has already been built.

The application is designed for `127.0.0.1`. Do not change the host to a LAN address in V1.

## 4. First-time setup

### 4.1 Install Ollama

Install Ollama for Windows and open a new PowerShell window so the updated `PATH` is available.

Verify it:

```powershell
ollama --version
ollama list
```

If the Ollama service is not already running, start the Ollama Windows application. A manual alternative is:

```powershell
ollama serve
```

Keep that terminal open when using the manual command.

### 4.2 Install or choose models

The example configuration uses:

```powershell
ollama pull qwen3.5:9b
ollama pull qwen3-embedding:0.6b
```

You may use another local generator. The exact tag must appear in:

```powershell
ollama list
```

This repository also includes `Modelfile.rag`, which can create a custom generator derived from its `FROM` model:

```powershell
ollama create ministral-rag:8b -f Modelfile.rag
```

The base model referenced by `Modelfile.rag` must already be available to Ollama. A custom generator should reliably produce schema-constrained JSON; otherwise the application may return `invalid_model_response` after its validation retries.

### 4.3 Create `.env`

From the project folder:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set the exact installed tags:

```env
RAG_LLM_MODEL=your-generator:tag
RAG_EMBEDDING_MODEL=your-embedding-model:tag
```

Do not edit only `.env.example`: the runtime reads `.env`. The example file is a template.

Verify what the backend will use:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

### 4.4 Prepare Python when `.venv` is missing

From the project root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

If `.venv\Scripts\python.exe` already exists, this step is normally unnecessary.

### 4.5 Build and validate the production frontend

For the first frontend build in a source checkout:

```powershell
Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..
```

The build writes the compiled application to `frontend/dist` and records a source fingerprint in `frontend/dist/build-state.json`. The production backend serves this compiled frontend from the same loopback address.

`Start Local RAG.cmd` checks that fingerprint before starting FastAPI. When the bundle is missing or stale, it rebuilds automatically only if `npm` and the already-installed TypeScript/Vite tools exist locally. The launcher never runs `npm install` and never downloads packages. If local build tools are missing, it stops with manual instructions instead of serving an old frontend.

Prepared offline bundles already contain a validated `frontend/dist`, so installed bundles start without Node.js or frontend source files.
## 5. Start and stop the application

### Simplest option: complete application

Double-click:

```text
Start Local RAG.cmd
```

This launcher:

1. Changes to the project folder.
2. Validates the production frontend and rebuilds a stale bundle from installed local tools.
3. Resolves the active `.env` configuration.
4. Prints warnings if Ollama or a configured model is unavailable.
5. Starts FastAPI on `127.0.0.1:8000` even when a model warning exists.
6. Opens the application in the default browser.
### Backend only

Double-click:

```text
Start Backend.cmd
```

This is useful when the frontend development server is already running or when you want to inspect the API separately.

### Manual backend command

```powershell
Set-Location "C:\Users\moh4m\OneDrive\Documents\Local_rag_Assistant"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:create_app `
  --factory `
  --host 127.0.0.1 `
  --port 8000
```

### Development frontend

Run the backend on port 8000, then open another terminal:

```powershell
Set-Location "C:\Users\moh4m\OneDrive\Documents\Local_rag_Assistant\frontend"
npm.cmd run dev
```

Vite runs on <http://127.0.0.1:5173> and proxies `/api` requests to FastAPI.

### Stop

Press `Ctrl+C` in the terminal running FastAPI. Stop the backend before making a data backup or running a reindex.

## 6. Verify the backend

Open these addresses:

- <http://127.0.0.1:8000> — compiled application.
- <http://127.0.0.1:8000/api/health> — component status.
- <http://127.0.0.1:8000/docs> — interactive API documentation.

Example healthy response:

```json
{
  "status": "ok",
  "database": { "status": "ok", "detail": null },
  "vector_index": { "status": "ok", "detail": null },
  "ollama": { "status": "ok", "detail": null },
  "generator": { "status": "ok", "detail": null },
  "embedding_model": { "status": "ok", "detail": null }
}
```

A `degraded` result does not necessarily mean FastAPI failed to start. Read each component's `detail` field to find the unavailable model or incompatible index.

## 7. Use the interface

### 7.1 Create a knowledge base

1. Click the `+` beside **Knowledge bases**.
2. Enter a name of up to 80 characters.
3. Select **Create**.

Names are case-insensitively unique.

### 7.2 Upload PDFs

Drag PDF files onto the upload area or select **Choose PDFs**.

Default restrictions:

- PDF extension only.
- PDF MIME type and `%PDF-` signature validation.
- Maximum 100 MB per file.
- Maximum 10 files per upload request.
- No encrypted PDFs.
- No corrupted PDFs.
- No wholly image-only or scanned PDFs because OCR is not part of V1.
- No duplicate file hash inside the same knowledge base.

Uploads return immediately and index in the background. Open **Manage documents** to monitor each status and error message.

### 7.3 Ask questions

The chat interface appears when at least one PDF is ready.

For better results:

- Ask a specific technical question.
- Include equipment, subsystem, procedure, parameter, or condition names.
- Use follow-up questions only when the preceding context is clear.
- Treat citations as the verification path, especially for safety-critical work.

The browser sends a bounded recent history for follow-up rewriting, but chat is not persisted to SQLite.

### 7.4 Verify citations

Each grounded paragraph has one or more citation chips such as:

```text
electrical_safety.pdf · page 2
```

Click a chip to open the local PDF viewer on that physical page. Use **Previous**, **Next**, zoom controls, and **Back to chat**.

Never treat the unlabeled absence of a citation as document evidence. Unsupported content belongs in the visibly separated **General model knowledge** section.

### 7.5 Explore embedded chunks

Choose **Visualize embeddings** in the selected knowledge base's top bar. The map shows one point for every displayed indexed chunk and assigns a color to each source PDF.

- Hover over a point to preview its document, physical page, and text.
- Click a point to keep it selected and open its original PDF page.
- Select a document in the legend to isolate its chunks.
- Use **Recompute map** after documents finish indexing or are deleted.

For responsiveness, the backend projects at most 500 points by default and reports when the view is a sample of a larger index. The configured hard maximum is `RAG_VISUALIZATION_MAX_POINTS`.

The map uses cosine t-SNE. Nearby points can reveal semantic neighborhoods, overlap between documents, and isolated chunks worth investigating. The axes themselves have no meaning, and t-SNE does not measure RAG accuracy or preserve reliable distances between far-apart clusters. Use the evaluation commands in section 10 for objective retrieval and citation metrics.

### 7.6 Clear session chat

Use **Clear chat**, refresh the browser, or switch knowledge bases. Chat history exists only in frontend memory.

### 7.7 Delete content

Document deletion removes:

- Qdrant vectors for that document.
- The locally stored PDF.
- Its SQLite metadata record.

Knowledge-base deletion performs the same cleanup for all contained documents. Deletion is permanent; keep external source files or backups when needed.

## 8. Configure the application

Settings use the `RAG_` prefix and are read from `.env` or process environment variables.

| Setting | Default | Meaning |
| --- | --- | --- |
| `RAG_DATA_DIR` | `data` | Root for SQLite, Qdrant, PDFs, staging, and logs |
| `RAG_HOST` | `127.0.0.1` | FastAPI bind address; must remain loopback |
| `RAG_PORT` | `8000` | Backend and production UI port |
| `RAG_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama address |
| `RAG_LLM_MODEL` | `qwen3.5:9b` | Active answer-generation model tag |
| `RAG_EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | Active embedding model tag |
| `RAG_CONTEXT_SIZE` | `8192` | Requested generation context budget |
| `RAG_GENERATION_MAX_TOKENS` | `800` | Maximum generated tokens per attempt |
| `RAG_GENERATION_TEMPERATURE` | `0.1` | Low-temperature answer generation |
| `RAG_RETRIEVAL_LIMIT` | `10` | Maximum retrieved chunks |
| `RAG_RELEVANCE_THRESHOLD` | `0.30` | Minimum cosine similarity used in chat |
| `RAG_MAX_UPLOAD_MB` | `100` | Maximum size per uploaded PDF |
| `RAG_MAX_UPLOAD_BATCH` | `10` | Maximum PDFs in one upload request |
| `RAG_EMBEDDING_BATCH_SIZE` | `16` | Chunk embeddings sent per Ollama request |
| `RAG_VISUALIZATION_MAX_POINTS` | `750` | Hard limit for points requested by the embedding map |

Additional chunking and log settings are defined in `backend/app/config.py`. Print every resolved non-secret setting with:

```powershell
.\.venv\Scripts\rag-assistant.exe config
```

## 9. Change models safely

### Change only the generator

1. Stop the backend.
2. Run `ollama list` and copy the exact tag.
3. Update `RAG_LLM_MODEL` in `.env`.
4. Start the backend.
5. Check `/api/health` and test grounded, mixed, and unsupported questions.

Existing vectors remain valid because the generator does not create them.

### Change the embedding model

1. Stop the backend.
2. Install the new model in Ollama.
3. Update `RAG_EMBEDDING_MODEL` in `.env`.
4. Rebuild the complete index:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

5. Restart the application and check `/api/health`.

The application stores the embedding model tag, digest, vector dimension, and chunking version. A mismatch blocks queries until reindexing succeeds. This prevents comparing vectors produced by incompatible embedding configurations.

## 10. Evaluation

Evaluation measures retrieval and citation behavior against expected source pages.

### Standard evaluation dataset

The standard JSONL corpus contains 30 cases:

- 20 directly answerable questions.
- 5 synthesis questions.
- 5 unsupported questions.

Generate its three small matching technical PDFs, upload `electrical_safety.pdf`, `network_operations.pdf`, and `cooling_systems.pdf` to a knowledge base named `Evaluation`, then run:

```powershell
.\.venv\Scripts\python.exe scripts\generate_eval_fixtures.py
.\.venv\Scripts\rag-assistant.exe evaluate `
  --dataset eval\questions.jsonl `
  --knowledge-base "Evaluation" `
  --report eval\reports\evaluation.md
```

### Book evaluation

For the included three-book PDF corpus and `eval/book_questions.jsonl`:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books `
  --knowledge-base "Evaluation"
```

The command writes a timestamped Markdown report beneath `eval/reports/`.

### Debug generation failures

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books `
  --knowledge-base "Evaluation" `
  --debug
```

The JSONL debug trace contains per-case retrieval scores, source text, raw model output, finish reason, and validation errors. Because it can contain extracted document text and questions, treat debug traces according to the sensitivity of the source documents.

### Metrics

| Metric | Meaning |
| --- | --- |
| Retrieval page hit rate | An expected document/page appeared in the top retrieved chunks |
| Citation precision | Emitted cited pages were expected pages |
| Citation recall | Expected pages were actually cited |
| Answer-mode accuracy | Supported and unsupported cases received an appropriate mode |
| Recommended threshold | Best relevance-threshold F1 found on the selected dataset |

Calibrate a custom embedding model with representative organizational questions before adopting its recommended threshold.

## 11. Tests

### Backend

```powershell
.\.venv\Scripts\pytest.exe
```

### Frontend unit tests

```powershell
Set-Location frontend
npm.cmd test
Set-Location ..
```

### Production frontend build

```powershell
Set-Location frontend
npm.cmd run build
Set-Location ..
```

### Browser end-to-end tests

```powershell
Set-Location frontend
npm.cmd run test:e2e
Set-Location ..
```

This command builds and fingerprints the production frontend before Playwright starts the packaged FastAPI application.

### Capacity harness

The deterministic harness exercises the real SQLite, Qdrant, PDF extraction, ingestion, retrieval, citation, and cleanup path without downloading a model:

```powershell
.\.venv\Scripts\python.exe scripts\stress_test.py `
  --documents 100 `
  --pages-per-document 100
```

This validates the 100-PDF/10,000-page persistence path. It does not measure real-model answer quality or GPU latency.

## 12. Data, backup, and recovery

Default runtime paths:

| Path | Contents |
| --- | --- |
| `data/app.db` | SQLite metadata |
| `data/qdrant/` | Persistent vector collection |
| `data/pdfs/` | Stored PDFs under opaque UUID paths |
| `data/tmp/` | Atomic upload staging |
| `data/logs/app.log` | Rotating operational logs |

### Backup

1. Stop FastAPI.
2. Confirm no reindex or ingestion process is running.
3. Copy the complete `data/` directory to an approved protected destination.
4. Keep the `.env` configuration with the backup record, especially the embedding model tag.

Copying only `app.db` is not a complete backup because PDFs and Qdrant vectors are stored separately.

### Restore

1. Stop FastAPI.
2. Restore the entire `data/` directory as one consistent set.
3. Restore or recreate the matching `.env`.
4. Ensure the configured Ollama models exist.
5. Start the backend and inspect `/api/health`.
6. Run `reindex` if the embedding fingerprint is incompatible.

### Restart recovery

At startup, interrupted `processing` documents are returned to `queued` and indexed again. Interrupted `deleting` documents are retried. Queries continue to use only documents already marked `ready`.

## 13. Offline preparation

On a connected preparation computer:

1. Obtain Python 3.12, Node.js dependencies, the Ollama Windows package, and required models.
2. Run `scripts/prepare-offline.ps1` with the Python executable and optional Ollama package/model-store paths.
3. Verify the generated `sha256-manifest.json`.
4. Transfer `offline-bundle/` through an approved medium.

Example:

```powershell
.\scripts\prepare-offline.ps1 `
  -Python312 "C:\Path\To\python.exe" `
  -OllamaZip "C:\Path\To\ollama-windows-amd64.zip" `
  -OllamaModelsDirectory "C:\Path\To\.ollama\models"
```

On the offline target, run the bundled `scripts\install-offline.ps1` with the Python 3.12 executable. Production makes no intentional external requests, but the operating environment should still block outbound traffic when offline guarantees are required.

## 14. API summary

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/knowledge-bases` | List knowledge bases and document counts |
| `POST` | `/api/knowledge-bases` | Create a knowledge base |
| `DELETE` | `/api/knowledge-bases/{id}` | Permanently delete a knowledge base |
| `GET` | `/api/knowledge-bases/{id}/documents` | List documents and ingestion states |
| `POST` | `/api/knowledge-bases/{id}/documents` | Upload one or more PDFs |
| `GET` | `/api/knowledge-bases/{id}/embedding-visualization` | Project ready document chunks into a local 2D map |
| `GET` | `/api/documents/{id}` | Read document metadata |
| `DELETE` | `/api/documents/{id}` | Permanently delete one document |
| `GET` | `/api/documents/{id}/file` | Stream the local PDF inline with byte-range support |
| `POST` | `/api/chat/query` | Retrieve and generate a grounded answer |
| `GET` | `/api/health` | Report storage, model, and fingerprint status |

API errors use:

```json
{
  "code": "machine_readable_code",
  "message": "Human-readable explanation",
  "details": {}
}
```

The `details` property is optional.

## 15. Troubleshooting

### The launcher says a model is missing

The backend now starts despite this warning. To fix model-dependent features:

```powershell
ollama list
.\.venv\Scripts\rag-assistant.exe config
```

Compare `RAG_LLM_MODEL` and `RAG_EMBEDDING_MODEL` character for character, including the tag after `:`. Confirm that you edited `.env`, not only `.env.example`.

### Backend starts, but health says Ollama is unavailable

Open Ollama or run `ollama serve`, then verify:

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

If that request fails, the issue is between the backend and the local Ollama service rather than the React frontend.

### The launcher reports a missing or stale frontend

In a source checkout, install the frontend dependencies once and build:

```powershell
Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..
```

Afterward, normal startup validates the recorded fingerprint and rebuilds only when these local tools remain available. Offline installations should already contain `frontend/dist/index.html`; recreate the offline bundle if that packaged file is missing.
### Port 8000 is already in use

Close the previous backend window, or identify the process:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen
```

For a temporary alternate port:

```powershell
.\scripts\start.ps1 -Port 8001
```

Then open <http://127.0.0.1:8001>.

### The backend window closes immediately

Use `Start Backend.cmd`; it pauses after an error so the message remains visible. Common causes are a missing `.venv`, an invalid `.env`, or port 8000 already being used.

### Upload remains `failed`

Read the document error in **Manage documents**. Common reasons are encryption, corruption, a scanned/image-only PDF, a duplicate file hash, or a local embedding-model failure.

### Upload remains `processing`

Large PDFs and CPU-only embeddings can take time. Check:

- `/api/health`.
- Whether Ollama is running.
- `data/logs/app.log`.
- GPU/CPU activity.

Restarting the backend safely requeues interrupted work.

### Health reports `index_incompatible`

The embedding model, digest, vector dimension, or chunking version changed. Stop the backend and run:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

### Chat says no indexed documents are ready

Wait for at least one document in the selected knowledge base to show `Ready`. Failed or still-processing documents are not queried.

### The model returns an invalid response

The generator did not produce a valid grounded-answer JSON object after retries. Try a stronger instruction-following model, reduce response complexity, or use an Ollama model derived from `Modelfile.rag`. For systematic diagnosis, run evaluation with `--debug`.

### Retrieval misses an expected passage

- Confirm the expected page contains extractable text.
- Ask a more specific question.
- Inspect evaluation retrieval scores.
- Calibrate `RAG_RELEVANCE_THRESHOLD` with representative cases.
- Reindex after changing the embedding model.

### The embedding visualization is empty or looks misleading

Only chunks from documents in `Ready` state are included. Wait for indexing to finish, then choose **Recompute map**. A small number of chunks uses a simple linear layout because t-SNE requires at least three points. For larger sets, treat the map as an exploratory view of local semantic neighborhoods, not as an accuracy score; use the evaluation suite to verify retrieval quality.

### The PDF viewer does not open a citation

Confirm the document was not deleted and that `/api/documents/{id}/file` is reachable. The viewer and PDF.js worker are local; no CDN connection is required.

## 16. Operational limitations

- English documents and prompts are the V1 baseline.
- OCR is not included; scanned PDFs require preprocessing outside this application.
- Only PDFs are supported.
- Authentication and authorization are not included.
- Chat histories are not persisted.
- The application supports one active generator and one active embedding model.
- Fine-tuning, reranking, agents, speech, code repositories, and analytics are outside V1.
- Model output must still be reviewed for high-stakes engineering decisions, even when citations are present.

## 17. Recommended operating checklist

Before use:

- Ollama is running.
- Exact model tags match `.env`.
- `/api/health` is `ok` or any degraded component is understood.
- Correct knowledge base is selected.
- Required documents show `Ready`.

Before relying on an answer:

- Read the cited paragraph.
- Open each citation and verify the physical page.
- Distinguish grounded paragraphs from general model knowledge.
- Apply organizational review procedures for safety-critical conclusions.
