# Evaluation corpus

`questions.jsonl` contains 30 generic technical RAG cases: 20 direct, five synthesis, and five unsupported questions. Generate the three matching PDFs with:

```powershell
python scripts/generate_eval_fixtures.py
```

Create a knowledge base in the UI, upload all PDFs from `eval/fixtures`, wait for them to become ready, then run:

```powershell
rag-assistant evaluate --dataset eval/questions.jsonl --knowledge-base "Evaluation"
```

The evaluator reports retrieval page hit rate, citation precision/recall, answer-mode accuracy, and a recommended similarity threshold for the configured embedding model.

