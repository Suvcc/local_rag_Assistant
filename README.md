# Local RAG Technical Knowledge Assistant

A private, fully local knowledge assistant for technical PDF documents.

The application lets engineers organize internal manuals, procedures, standards, and reference books into separate knowledge bases, ask questions in natural language, and receive answers that link back to the exact physical PDF pages used as evidence. PDFs, extracted text, embeddings, questions, and model responses stay on the Windows computer running the application.

> **Project objective:** Design and implement a fully local Retrieval-Augmented Generation system that enables users to organize technical PDFs, search them with natural-language questions, and receive context-grounded answers with verifiable document and page citations.

## Why this project exists

Technical teams often have the answer they need somewhere in a large collection of manuals, but finding it means opening several PDFs and searching them one by one. A normal chatbot is faster, but it can answer from general training knowledge, invent details, or provide no way to verify a claim.

This project combines both approaches:

- **Retrieval** finds the most relevant passages inside the selected local knowledge base.
- **Generation** turns those passages into a readable answer.
- **Grounding validation** allows citations only to passages that were actually retrieved.
- **Page-level citations** let the user open the original PDF directly at the supporting page.
- **Answer separation** places unsupported model knowledge in a clearly labeled, uncited section.

The result is an assistant designed for traceability rather than an opaque chat experience.

## Core workflow

```mermaid
flowchart LR
    A["Upload PDF"] --> B["Validate and store locally"]
    B --> C["Extract text by physical page"]
    C --> D["Create page-preserving chunks"]
    D --> E["Generate local embeddings"]
    E --> F["Store vectors in local Qdrant"]
    G["Ask a question"] --> H["Retrieve relevant chunks"]
    F --> H
    H --> I["Generate and validate answer"]
    I --> J["Show answer with clickable page citations"]
```

Chunks never cross a physical PDF page boundary. This makes every resolved citation auditable against the original file.

## What V1 includes

- Multiple independent knowledge bases.
- PDF upload, background indexing, status tracking, and permanent deletion.
- Duplicate detection within each knowledge base.
- Session-only chat with follow-up-question rewriting.
- Grounded, mixed, and general answer modes.
- Clickable document and page citation chips.
- An internal PDF viewer with page navigation and zoom.
- An interactive 2D embedding map for inspecting semantic chunk neighborhoods by document.
- Configurable local Ollama generation and embedding models.
- Embedding fingerprint protection and a full reindex command.
- Health reporting for SQLite, Qdrant, Ollama, and both models.
- A 30-question evaluation workflow with Markdown reports and optional debug traces.
- One-click Windows launchers and offline bundle preparation scripts.

## Privacy and security model

The application binds to `127.0.0.1` and is intended for a single Windows user. Its normal runtime does not require a cloud API:

- Ollama runs locally at `127.0.0.1:11434`.
- PDFs and application metadata are stored under `data/`.
- Vectors are stored in Qdrant local mode.
- The PDF.js worker is bundled into the frontend; it is not loaded from a CDN.
- Chat history is held only in browser memory and is cleared on refresh.
- Logs contain identifiers, timings, and errors, not document text or questions.

There is no V1 authentication. Do not expose this application to a LAN or the public internet until authentication and authorization have been added.

## Technology

| Layer | Implementation | Purpose |
| --- | --- | --- |
| Web API | Python, FastAPI, Uvicorn | Local REST API and production frontend hosting |
| Metadata | SQLite, SQLAlchemy | Knowledge bases, documents, states, and index fingerprint |
| PDF processing | PyMuPDF | Validation and ordered page-level text extraction |
| Vector search | Qdrant local mode | Persistent cosine-similarity retrieval |
| Visualization | NumPy, scikit-learn t-SNE, SVG | Local 2D projection of stored document vectors |
| Local AI | Ollama | Embeddings and answer generation |
| Web interface | React, TypeScript, Vite | Knowledge-base, document, chat, and health UI |
| PDF viewer | React-PDF, bundled PDF.js | Local cited-page viewing |
| Quality | Pytest, Vitest, Playwright | Backend, frontend, integration, and browser tests |

## Run the prepared project

### 1. Make sure Ollama and the configured models exist

Open PowerShell and check the exact installed model tags:

```powershell
ollama list
```

The model names in `.env` must exactly match this output. If `.env` does not exist yet:

```powershell
Copy-Item .env.example .env
notepad .env
```

The example defaults are:

```env
RAG_LLM_MODEL=qwen3.5:9b
RAG_EMBEDDING_MODEL=qwen3-embedding:0.6b
```

### 2. Start the application

For the complete application, double-click:

```text
Start Local RAG.cmd
```

It starts FastAPI and opens <http://127.0.0.1:8000>. Model problems are shown as warnings and in the health endpoint; they no longer prevent the backend itself from starting.
Before FastAPI starts, the launcher validates `frontend/dist/build-state.json` against the current frontend source. A missing or stale bundle is rebuilt automatically only when `npm` and the existing local `node_modules` build tools are available. Startup never installs packages or accesses the internet. If those tools are unavailable, the launcher stops with the exact manual build commands instead of serving an outdated interface.

To start only the backend, double-click:

```text
Start Backend.cmd
```

Useful local addresses:

- Application: <http://127.0.0.1:8000>
- Health: <http://127.0.0.1:8000/api/health>
- OpenAPI documentation: <http://127.0.0.1:8000/docs>

Press `Ctrl+C` in the launcher window to stop the server.

For first-time installation, custom models, detailed usage, troubleshooting, backups, evaluation, and offline preparation, see the **[User and Operations Guide](docs/USER_GUIDE.md)**.

## First test

1. Create a knowledge base named `Evaluation`.
2. Upload PDFs from `eval/fixtures/`.
3. Wait until each document shows `Ready`.
4. Ask: `What simple prediction task are large language models trained to perform?`
5. Click a citation chip to open its physical source page.
6. Ask an unrelated question and confirm any unsupported answer appears under **General model knowledge — not supported by uploaded documents**.

## How answers are produced

For each question, the backend:

1. Verifies that the selected knowledge base has ready documents.
2. Converts a follow-up question into a standalone retrieval query using recent session context.
3. Embeds that query with a technical-retrieval instruction.
4. Searches only vectors belonging to the selected knowledge base.
5. Gives the top matching chunks to the generator as numbered, untrusted sources.
6. Requests a schema-constrained `grounded`, `mixed`, or `general` response.
7. Rejects grounded blocks that reference any source ID that was not retrieved.
8. Resolves accepted source IDs into document IDs, names, and physical page numbers.

The backend retries malformed model output, but it never invents or silently repairs a citation.

## Inspecting the embedding space

Select a knowledge base and choose **Visualize embeddings** in the top bar. The application reads that knowledge base's ready vectors from local Qdrant, projects a bounded set into two dimensions with cosine t-SNE, and displays one point per chunk:

- Color identifies the source PDF.
- Hovering previews the document, physical page, and chunk text.
- Clicking keeps a chunk selected and provides a link to the original PDF page.
- The legend can isolate one document to inspect its distribution.

Points that form local neighborhoods are semantically similar according to the embedding model. The axes have no intrinsic meaning, and cluster size or distance between far-away groups is not an accuracy score. Use the evaluation suite for retrieval hit rate, citation precision, and citation recall.

## Document processing rules

- PDF only; OCR is outside V1.
- Default limit: 100 MB per file and 10 files per upload batch.
- Encrypted, corrupted, and wholly image-only PDFs are rejected.
- Empty pages are skipped.
- Text is extracted in ordered PyMuPDF blocks.
- Chunks target approximately 1,500 characters, have a 2,200-character hard maximum, and overlap by about 200 characters.
- A chunk always belongs to one physical PDF page.
- The same PDF may exist in different knowledge bases, but duplicate hashes are rejected within one knowledge base.

## Model changes and reindexing

The generation model and embedding model have different roles:

- Changing `RAG_LLM_MODEL` changes how answers are written and **does not** require reindexing.
- Changing `RAG_EMBEDDING_MODEL`, its digest, output dimension, or the chunking version **does** require reindexing.

With the backend stopped, rebuild all stored vectors using:

```powershell
.\.venv\Scripts\rag-assistant.exe reindex
```

Until reindexing succeeds, the health endpoint reports the vector index as incompatible and questions are blocked to prevent invalid retrieval.

## Evaluation and testing

Run backend tests:

```powershell
.\.venv\Scripts\pytest.exe
```

Run frontend tests and build:

```powershell
Set-Location frontend
npm.cmd test
npm.cmd run build
Set-Location ..
```

Run browser end-to-end tests:

```powershell
Set-Location frontend
npm.cmd run test:e2e
Set-Location ..
```

Evaluate a custom dataset against an indexed knowledge base:

```powershell
.\.venv\Scripts\python.exe scripts\generate_eval_fixtures.py
.\.venv\Scripts\rag-assistant.exe evaluate `
  --dataset eval\questions.jsonl `
  --knowledge-base "Evaluation" `
  --report eval\reports\evaluation.md
```

Evaluate the included three-book corpus and generate a timestamped report:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --knowledge-base "Evaluation"
```

Add `--debug` to write a JSONL trace containing retrieved chunks, raw generation attempts, and validation errors. Evaluation data and report interpretation are documented in [`eval/README.md`](eval/README.md).

## Vector-store investigation notebook

The guided notebook at [`notebooks/rag_vector_store_investigation.ipynb`](notebooks/rag_vector_store_investigation.ipynb) inspects the live local index without writing to it. It covers document/chunk counts, stored vectors, retrieval, an exploratory t-SNE map, and in-memory chunking experiments.

Install its optional tools once:

```powershell
uv sync --extra notebook
```

Start JupyterLab from the project root:

```powershell
.\.venv\Scripts\jupyter.exe lab
```

Keep Ollama running, but stop the FastAPI web server before opening the notebook. The local Qdrant index permits only one client process at a time. Select the intended knowledge base in the notebook's setup cell, then run the cells top to bottom. The experiment section embeds alternate chunks in memory only; it does not change SQLite, PDFs, or the production vector collection.

## Runtime storage

All mutable application data is kept beneath `data/`:

```text
data/
├── app.db          # SQLite metadata
├── qdrant/         # Local vector index
├── pdfs/           # Opaque knowledge-base/document UUID paths
├── tmp/            # Atomic upload staging
└── logs/app.log    # Rotating operational log
```

Stop the backend before copying `data/` for a consistent backup. Document and knowledge-base deletion is permanent and removes the database record, stored PDF, and related vectors.

## Project structure

```text
backend/app/         FastAPI application and RAG services
frontend/src/        React user interface and PDF viewer
docs/                User and operational documentation
eval/                Evaluation datasets, PDF fixtures, and reports
scripts/             Setup, startup, fixture, stress, and offline scripts
tests/               Backend and integration tests
Start Local RAG.cmd  One-click complete application launcher
Start Backend.cmd    One-click backend-only launcher
Modelfile.rag        Optional custom Ollama model definition
```

## V1 boundaries

The current version intentionally excludes authentication, LAN/public hosting, OCR, non-PDF formats, agent workflows, fine-tuning pipelines, reranking, speech, code-repository ingestion, and administrative analytics. These are expansion paths, not hidden runtime dependencies.
