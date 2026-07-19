# RAG Evaluation Journey

## Purpose

This document records the four chronological evaluations of the local PDF RAG system. It explains what each run measured, the evidence collected, the change made before the next run, and the final result.

The benchmark contains 30 answerable questions across three books:

- `Foundation_Of_LLM.pdf` (10 questions)
- `LLM_fineTuning.pdf` (10 questions)
- `Technical-Mathematics-2nd-Edition-1710279547.pdf` (10 questions)

All runs used the same knowledge base (`Evaluation`), dataset (`eval/book_questions.jsonl`), embedding model (`qwen3-embedding:8b`), retrieval limit (10), and relevance threshold (0.30). This makes the changes in answer behavior attributable to generation-side changes rather than re-indexing or retrieval changes.

## Executive result

The retriever was healthy from the first run: it retrieved an expected page for all 30 cases. The main fault was that the original local generation setup did not have enough *effective* context capacity for the longer book chunks. The model therefore often did not receive enough of the question, instructions, and evidence to produce a grounded answer.

Creating a local `ministral-rag:8b` model with `num_ctx 8192` changed answer-mode accuracy from **36.7%** to **96.7%**, citation recall from **36.7%** to **93.3%**, and generation failures from **3** to **0**.

## Run comparison

| Run | Report | Debug trace | Retrieval page hit | Citation precision | Citation recall | Answer-mode accuracy | Generation failures | Answer modes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1. Baseline | [book-evaluation-20260719-202647.md](book-evaluation-20260719-202647.md) | None | 100.0% | 31.9% | 36.7% | 36.7% | 3 | 11 grounded, 16 general, 3 failed |
| 2. Initial debug run | [book-evaluation-20260719-213138.md](book-evaluation-20260719-213138.md) | [JSONL](book-evaluation-20260719-213138.debug.jsonl) | 100.0% | 31.7% | 36.7% | 36.7% | 3 | 11 grounded, 16 general, 3 failed |
| 3. Full-budget retry + finish-reason debug | [book-evaluation-20260719-215304.md](book-evaluation-20260719-215304.md) | [JSONL](book-evaluation-20260719-215304.debug.jsonl) | 100.0% | 32.5% | 36.7% | 36.7% | 3 | 11 grounded, 16 general, 3 failed |
| 4. 8K-context custom model | [book-evaluation-20260719-221310.md](book-evaluation-20260719-221310.md) | [JSONL](book-evaluation-20260719-221310.debug.jsonl) | 100.0% | 51.9% | 93.3% | 96.7% | 0 | 29 grounded, 1 general |

The threshold metrics did not change: the configured threshold remained `0.3000`, the recommended threshold remained `0.5942`, and the threshold F1 remained `98.3%`. Because all 30 benchmark cases are answerable, this F1 value is not a reliable answerable-versus-unanswerable threshold recommendation.

## Run 1 - Baseline

**Generated:** 2026-07-19 17:34 UTC  
**Artifacts:** [report](book-evaluation-20260719-202647.md); no debug trace was available.

### Results

- Retrieval page hit rate: **100.0%** (30/30 expected pages appeared in the top-k retrieval set).
- Citation precision: **31.9%**.
- Citation recall: **36.7%**.
- Answer-mode accuracy: **36.7%**.
- Generation failures: **3**.

Only 11 cases produced grounded answers. All ten technical-mathematics questions grounded, but most Foundations and Fine-tuning questions returned `general` despite being answerable and successfully retrieving their expected pages. Three cases failed entirely:

- `foundations-02`
- `foundations-09`
- `finetuning-10`

### What was wrong

This run proved that retrieval was not the primary problem. Strong retrieval scores and 100% page hits coexisted with uncited general answers and invalid model output. However, without a debug trace, it was not possible to determine whether the problem came from source text extraction, source metadata, prompt construction, model behavior, or structured-output validation.

### Change made after Run 1

Debug mode was added to the evaluator. It records, for every case:

- the question and expected source page;
- all retrieved chunks, document/page metadata, and scores;
- the sources passed to the generator;
- every raw generation attempt;
- schema-validation errors and the final answer mode.

The command became:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --debug
```

## Run 2 - Initial Debug Evidence

**Generated:** 2026-07-19 18:42 UTC  
**Artifacts:** [report](book-evaluation-20260719-213138.md) and [debug JSONL](book-evaluation-20260719-213138.debug.jsonl).

### Results

The aggregate results were effectively unchanged from the baseline:

- Retrieval page hit rate: **100.0%**.
- Citation recall: **36.7%**.
- Answer-mode accuracy: **36.7%**.
- Generation failures: **3**.

The debug trace ruled out ingestion as the main cause. The failing cases contained readable source text, correct physical page numbers, and valid source IDs. It also gave a useful passing comparison: `technical-math-07` had the same metadata structure and grounded successfully.

### Debug findings

- The generator received an average of **12,497 source-text characters** per case, with a maximum of **17,227 characters**.
- The trace contained **37 generation attempts** for 30 cases: 30 normal attempts and 7 retry attempts.
- Normal attempts used the configured 1,600-token budget, while retry attempts used only **160 tokens**.
- There were **10 invalid attempts** across the trace.
- The same three cases remained generation failures.

The general-mode answers in the Foundations and Fine-tuning books often summarized nearby document text instead of directly answering the question. This was consistent with the model losing focus in a large prompt, but the trace did not yet include a completion stop reason.

### Change made after Run 2

Two diagnostic/reliability changes were made:

1. Compact retries stopped reducing the generation budget to 160 tokens; all attempts now use `RAG_GENERATION_MAX_TOKENS=1600`.
2. Debug output began recording Ollama's `finish_reason` for each attempt.

The goal was to test whether the failures were simply caused by the too-small retry budget.

## Run 3 - Retry Budget Tested, Context Limit Identified

**Generated:** 2026-07-19 19:03 UTC  
**Artifacts:** [report](book-evaluation-20260719-215304.md) and [debug JSONL](book-evaluation-20260719-215304.debug.jsonl).

### Results

Increasing retry output capacity did not change the aggregate outcome:

- Retrieval page hit rate: **100.0%**.
- Citation recall: **36.7%**.
- Answer-mode accuracy: **36.7%**.
- Generation failures: **3**.

This showed that the 160-token retry budget was not the root cause.

### Debug findings

- All **37** attempts used a 1,600-token maximum.
- **31** attempts ended with `finish_reason: stop`.
- **6** attempts ended with `finish_reason: length`.
- **10** attempts were still invalid.
- Average and maximum generator-source text were unchanged at 12,497 and 17,227 characters.

A `length` finish reason after very short, incomplete JSON showed that the available generation space was much smaller than the requested 1,600 tokens. The longer Foundations and Fine-tuning prompts produced the general-mode and invalid-JSON pattern; the shorter Technical Mathematics prompts consistently grounded.

### Root cause

The project originally passed `num_ctx` as an option to Ollama's OpenAI-compatible endpoint. That endpoint does not set model context size per request. The configured `RAG_CONTEXT_SIZE=8192` therefore did not change the effective context window of the `ministral-3:8b` model.

The model was receiving large retrieved-source payloads, schema instructions, and the question in a smaller effective context window. Prompt truncation explained why some answers summarized the document, used the wrong nearby source, or ended in incomplete JSON.

### Change made after Run 3

A new local model tag was created without retraining or downloading new weights:

```text
FROM ministral-3:8b
PARAMETER num_ctx 8192
```

It was created as `ministral-rag:8b` and selected through:

```env
RAG_LLM_MODEL=ministral-rag:8b
RAG_GENERATION_MAX_TOKENS=1600
```

This preserved the original Ministral weights while making an 8,192-token context window part of the local model configuration.

## Run 4 - 8K Context Model

**Generated:** 2026-07-19 19:28 UTC  
**Artifacts:** [report](book-evaluation-20260719-221310.md) and [debug JSONL](book-evaluation-20260719-221310.debug.jsonl).

### Results

This run validated the context-window fix:

- Retrieval page hit rate: **100.0%** (unchanged, as expected).
- Citation precision: **51.9%** (**+20.0 percentage points** from the baseline).
- Citation recall: **93.3%** (**+56.6 percentage points**).
- Answer-mode accuracy: **96.7%** (**+60.0 percentage points**).
- Generation failures: **0** (down from 3).
- Answer modes: **29 grounded**, **1 general**.

The debug trace recorded exactly 30 attempts, one per case. Every attempt ended with `finish_reason: stop`, and every structured response passed validation.

### Interpretation

The result strongly supports the context-window diagnosis. The retriever did not change, yet grounded-answer behavior improved from 11/30 to 29/30 and the prior malformed-output failures disappeared. The remaining general answer was `finetuning-06`; it is the only answerable case that still needs targeted inspection.

Citation precision improved substantially but remains lower than recall. The final report shows many multi-page citations, including cross-document citations in some cases. That is a separate citation-specific optimization opportunity, not evidence that the context fix failed.

## Final State

The RAG pipeline is now suitable for limited, evidence-grounded use with the current three-book corpus:

- retrieval is strong on this benchmark;
- the local generator now receives enough context to follow the grounding instruction;
- generation reliability improved from 90% to 100% on this run;
- answer-mode behavior improved from 36.7% to 96.7%.

## Remaining Work

1. **Add unsupported questions.** All current cases are answerable, so the threshold recommendation and threshold F1 are not a meaningful negative-class test.
2. **Add paraphrased and harder retrieval questions.** A 100% page-hit rate is encouraging but saturated; harder variants will distinguish retrieval configurations.
3. **Inspect `finetuning-06`.** It is the remaining answerable general-mode case in the final run.
4. **Improve citation precision.** Compare expected pages with cited pages per case, then consider a citation-selection or answer-prompt refinement. Keep this separate from retrieval changes.
5. **Keep the final run as the baseline.** Future runs should use the same dataset and report comparison table to detect regressions.

## Reproducibility

Run the evaluator with debug output while the web server is stopped and Ollama is running:

```powershell
.\.venv\Scripts\rag-assistant.exe evaluate-books --debug
```

Each run writes a Markdown evaluation report and a JSONL debug trace under `eval/reports/`. Debug traces include extracted source text and raw model outputs, so treat them as potentially sensitive before sharing them outside the local environment.