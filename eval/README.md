# Evaluation corpora and reports

The project includes two page-level evaluation workflows. Both compare retrieved and cited physical PDF pages with expected references.

## Synthetic technical corpus

`questions.jsonl` contains 30 cases:

- 20 directly answerable questions.
- 5 multi-section or multi-page synthesis questions.
- 5 unsupported questions.

Generate the matching five-page technical PDFs:

```powershell
.\.venv\Scripts\python.exe scripts\generate_eval_fixtures.py
```

This creates:

- `fixtures/electrical_safety.pdf`
- `fixtures/network_operations.pdf`
- `fixtures/cooling_systems.pdf`

Upload those three files to a knowledge base, wait until they are ready, and run:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate `
  --dataset eval\questions.jsonl `
  --knowledge-base "Evaluation" `
  --report eval\reports\synthetic-evaluation.md
```

## Three-book corpus

`book_questions.jsonl` contains 30 questions referencing the three book PDFs already stored in `fixtures/`:

- `Foundation_Of_LLM.pdf`
- `LLM_fineTuning.pdf`
- `Technical-Mathematics-2nd-Edition-1710279547.pdf`

Upload those files to a knowledge base and run:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books `
  --knowledge-base "Evaluation"
```

The command writes a timestamped Markdown report beneath `reports/`. Use `--report path\to\report.md` to choose another path.

## Debug traces

Add `--debug` to either evaluator:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books `
  --knowledge-base "Evaluation" `
  --debug
```

The resulting `.debug.jsonl` file records per-case retrieval results, source chunks, raw model attempts, finish reasons, and validation errors. Debug traces may contain extracted document text and questions; protect them according to the sensitivity of the source documents.

## Metrics

| Metric | Interpretation |
| --- | --- |
| Retrieval page hit rate at top-k | At least one expected document/page appeared in retrieved chunks |
| Citation precision | The fraction of emitted cited pages that were expected |
| Citation recall | The fraction of expected pages that the answer cited |
| Answer-mode accuracy | Answerable and unsupported cases used an appropriate response mode |
| Threshold classification F1 | Supported/unsupported classification quality at the recommended score threshold |
| Generation failures | Model outputs still invalid after schema-validation retries |

The report shows the configured relevance threshold and a recommended threshold calculated from the selected dataset. Validate a threshold on representative held-out questions before using it operationally.

For detailed setup and troubleshooting, see [`../docs/USER_GUIDE.md`](../docs/USER_GUIDE.md#11-evaluation).
