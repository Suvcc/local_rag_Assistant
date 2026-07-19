# Local RAG Technical Knowledge Assistant

A fully local, single-user PDF knowledge assistant for Windows 11. It organizes PDFs into separate knowledge bases, indexes page-preserving chunks with a local embedding model, and returns answers with clickable physical-page citations. Unsupported model knowledge is displayed in a separate, explicitly uncited section.

## Architecture

- FastAPI and SQLite for the local API and metadata.
- Persistent Qdrant local mode for cosine vector search.
- PyMuPDF for text-only PDF extraction; OCR is intentionally excluded.
- Native Ollama for one configurable generator and one configurable embedding model.
- React, TypeScript, Vite, and a locally bundled PDF.js worker for the UI.
- One loopback origin in production; no authentication and no LAN binding.

Runtime data is stored beneath `data/` and excluded from Git. Chat history remains in browser memory only.

## Development setup

Python 3.12 is the supported baseline. Node.js is only needed to develop or build the frontend.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
ollama pull qwen3.5:9b
ollama pull qwen3-embedding:0.6b
Copy-Item .env.example .env

Set-Location frontend
npm.cmd install
npm.cmd run build
Set-Location ..

.\.venv\Scripts\python.exe -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. For frontend hot reload, run `npm.cmd run dev` in `frontend`; `/api` is proxied to FastAPI.

For normal Windows use, double-click `Start Local RAG.cmd` in the project folder. It starts the local server and opens the browser automatically.

To run only the API server, double-click `Start Backend.cmd`. The backend starts even when Ollama is unavailable, and reports model readiness through `/api/health`.

## Configuration

All settings use the `RAG_` prefix; see `.env.example`. The application rejects non-loopback application and Ollama addresses. Defaults are:

- Generator: `qwen3.5:9b`
- Embeddings: `qwen3-embedding:0.6b`
- Context: 8,192 tokens
- Retrieval: top 10, cosine threshold 0.30
- Upload: 100 MB per PDF and 10 PDFs per batch

Changing only the generator is safe. Changing the embedding model, model digest, vector dimension, or chunking version intentionally blocks queries until:

```powershell
rag-assistant reindex
```

## Evaluation and tests

```powershell
.\.venv\Scripts\python.exe -m pytest
python scripts/generate_eval_fixtures.py
python scripts/stress_test.py --documents 100 --pages-per-document 100

Set-Location frontend
npm.cmd test
npm.cmd run build
```

The generated PDFs and 30 cases are documented in `eval/README.md`. Upload the three fixtures to an `Evaluation` knowledge base, then run:

```powershell
rag-assistant evaluate --dataset eval/questions.jsonl --knowledge-base Evaluation
```

## Offline operation

On a connected preparation computer, obtain the standalone Windows Ollama package, pull both model tags, and run `scripts/prepare-offline.ps1` with Python 3.12 plus the Ollama package/model-store paths. Transfer the resulting `offline-bundle` through an approved medium. The offline installer uses only the bundled wheelhouse; the frontend is already compiled, and production performs no cloud calls.

`scripts/start.ps1` validates Ollama and both model tags, forces a `127.0.0.1` bind, optionally opens the browser, and starts the application.

## API

Interactive OpenAPI documentation is available locally at `/docs`. Primary endpoints cover knowledge-base CRUD, PDF upload/status/deletion/file streaming, `/api/chat/query`, and `/api/health`. Errors consistently use `{ "code", "message", "details?" }`.
