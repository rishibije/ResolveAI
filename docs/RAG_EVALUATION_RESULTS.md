# ResolveAI RAG Evaluation Results

## Scope and architecture

This evaluation measures the existing pipeline without changing production
policy records or deterministic compliance behavior:

```text
Fictional policy vDEMO-1.0
  -> deterministic six-chunk corpus
  -> TF-IDF/cosine baseline or CPU MiniLM + FAISS IndexFlatIP
  -> evidence threshold and validated backend citations
  -> informational LangChain/Groq answer (optional live evaluation)
```

All retrieval queries use the same local fictional policy, labels, and `K=3`.
The benchmark makes no database calls. No real employee or claim data is used.

## Dataset review

The evaluation set remains 30 manually authored questions: 23 supported and 7
unsupported, spanning exact wording (6), paraphrases (6), synonyms (6),
multiple sections (5), related unsupported questions (4), and out-of-domain
questions (3). Each expected section and answer point was checked against the
source document. No question wording, support label, or answer point required
correction.

Phase 5 added `chunk_ids_by_section` to
[`policy_rag_questions.json`](../backend/evaluation/policy_rag_questions.json).
The benchmark verifies every mapped ID against the deterministic chunks from
the configured source before running; stale labels fail instead of silently
producing a score. The source remains
[`resolveai_fictional_expense_policy.md`](sample_data/resolveai_fictional_expense_policy.md),
version `DEMO-1.0`, SHA-256
`1a58887507aeb9ccf931043d23cbe0fa22b1442179e1fd5919378ece11eb501c`.

## Metric definitions

- **Precision@3:** relevant retrieved chunk IDs divided by 3, averaged over the
  23 supported questions.
- **Recall@3:** relevant retrieved chunk IDs divided by all expected relevant
  chunk IDs, averaged over supported questions.
- **MRR@3:** reciprocal rank of the first relevant chunk within the first
  three results, averaged over supported questions.
- **Citation metadata correctness:** retrieved chunks whose IDs and complete
  source/version/section/page metadata match the ingested source divided by all
  top-three results. This checks citation provenance, not answer quality.
- **Relevant citation precision:** top-three citations whose chunk IDs are
  expected for a supported question divided by all returned top-three
  citations for supported questions.
- **Unsupported retrieval abstention accuracy:** for the seven unsupported
  questions, compares empty retrieval after the existing TF-IDF score cutoff
  (`0.20`) or RAG FAISS similarity cutoff (`0.42`) with the expected abstention.
  This is retrieval behavior, not generated-answer accuracy.

## TF-IDF vs. FAISS retrieval

Measured by
[`benchmark_policy_rag.py`](../backend/scripts/benchmark_policy_rag.py) on
2026-12-31, using 30 questions and the same six chunks:

| Metric | TF-IDF/cosine | FAISS/MiniLM |
| --- | ---: | ---: |
| Precision@3 (23 supported questions) | 0.4493 | 0.4493 |
| Recall@3 (23 supported questions) | 0.9638 | 0.9710 |
| MRR@3 (23 supported questions) | 0.9710 | 1.0000 |
| Citation metadata correctness | 63/63 (1.0000) | 90/90 (1.0000) |
| Relevant citation precision | 31/55 (0.5636) | 31/69 (0.4493) |
| Unsupported retrieval abstention accuracy | 4/7 (0.5714) | 4/7 (0.5714) |

FAISS ranked the first relevant chunk first on all supported questions and
slightly improved recall, but precision was unchanged and relevant citation
precision was lower because it returned more non-relevant top-three chunks.
Both current thresholds failed to abstain on 3 of 7 unsupported questions.
Neither retriever is a compliance decision mechanism.

The Phase 1 TF-IDF measurements in
[`RAG_EVALUATION_PLAN.md`](RAG_EVALUATION_PLAN.md) are historical and were not
changed. Its citation-relevance and unsupported results use the original
`query_policy()` response behavior; the table above uses raw top-three chunk
labels for a same-K comparison, so those citation denominators differ.

## Latency and performance

The benchmark ran in Python 3.10.11 on the local Windows CPU. It reported 30
warm search samples for each retriever, after the first FAISS query loaded the
model and local index. Percentiles use nearest-rank P95.

| Measurement | Samples | Mean | Median | P95 |
| --- | ---: | ---: | ---: | ---: |
| TF-IDF warm search | 30 | 0.042 ms | 0.043 ms | 0.055 ms |
| FAISS/MiniLM warm search | 30 | 16.262 ms | 16.428 ms | 17.821 ms |

Additional observations: TF-IDF index construction took `0.533 ms`; the first
FAISS query (model initialization, query embedding, and index load) took
`28,282.489 ms` for one sample. The run emitted a Hugging Face unauthenticated
request warning; first-query time may include model-cache/network resolution
and is not a stable isolated model-load measurement. The index contained six
384-dimensional vectors.

Groq credentials were not configured in this environment. Therefore no live
RAG answer or provider call was made, and generation latency / total response
latency are **not measured**. These local single-process results do not
represent production throughput or capacity.

## Generation quality

Faithfulness, answer relevancy, completeness, unsupported factual-claim rate,
generated-answer citation correctness, and answer-text abstention accuracy
are **not measured**: no Groq answers were generated. They are not reported as
zero or estimated from mocks.

The benchmark supports an optional `--generation` run using only the fictional
dataset and backend-configured Groq model. Its output includes the retrieved
evidence and expected answer points for manual review. `--reviews <json-file>`
aggregates human annotations without an LLM-as-judge. The rubric is:

For a successful generation run, `total_response_ms` measures the full
`PolicyRAGService.answer()` call; `retrieval_ms` is timed around semantic
retrieval, and `generation_ms` is the total minus retrieval (so it also
includes citation validation and response assembly overhead).

- **Faithful:** every factual answer claim is supported by retrieved evidence.
- **Relevant:** the answer addresses the question, or correctly abstains.
- **Complete:** manually mark each expected answer point present; score covered
  points divided by all expected points on reviewed supported questions.
- **Unsupported claim rate:** manually count unsupported factual claims divided
  by all factual claims.
- **Citation correctness:** check backend-attached citation metadata against the
  source; never rely on model-generated citations.
- **Abstention accuracy:** manually judge whether answer text abstains and
  compare that to the expected label. The API's `insufficient_evidence` flag is
  also reported separately by the optional run.

This uses no LLM-as-judge, so no evaluator model or judge prompt is involved.
The manual scores are subjective and should identify the number of reviewed
questions; multiple independent reviewers are recommended before using them
for release decisions.

Example review input:

```json
{
  "reviews": [
    {
      "question_id": "exact-meal-limit",
      "faithful": true,
      "relevant": true,
      "covered_answer_point_indices": [0],
      "factual_claim_count": 1,
      "unsupported_claim_count": 0,
      "answer_abstained": false
    }
  ]
}
```

Answer-point indices are zero-based. Unreviewed questions are excluded from
manual-metric denominators.

## Security, reliability, and regression validation

The existing RAG tests cover missing credentials, provider timeout/errors,
empty retrieval and abstention, untrusted prompt passages, invalid and
model-generated citations, unauthenticated requests, employee access, and
admin denial. Existing employee/manager, claim, approval, authentication, and
compliance regression suites were also run as part of the full backend suite.
No live provider requests or employee/claim data were used.

No Alembic command was run and no migration file was changed. Database-backed
tests use the fixture's validated disposable test database and temporary
schemas; no runtime database was used. The generated FAISS index and manifest
remain under ignored `backend/storage/`.

## Reproduce

From `backend` in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_policy_rag
```

For generation measurements, configure `GROQ_API_KEY` in the backend
environment and run the optional call explicitly. It uses only the fictional
evaluation questions; save output outside the repository:

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_policy_rag --generation |
  Set-Content "$env:TEMP\resolveai-rag-generation.json"
```

After manually creating a review JSON with a `reviews` array, score it with:

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_policy_rag `
  --reviews "$env:TEMP\resolveai-rag-reviews.json"
```

The evaluator does not install dependencies, migrate databases, or modify
policy records. Re-run after source, chunking, model, or threshold changes and
record those conditions with the results.

## Validation results

- Full backend suite: **267 passed**, one pre-existing OpenTelemetry
  deprecation warning.
- Focused retrieval/RAG/evaluation regression suite: **47 passed**, one
  pre-existing OpenTelemetry deprecation warning.
- Frontend TypeScript check and production build: **passed**.
- Git whitespace check: **passed**; no migrations, credentials, or generated
  model/index files are tracked by this phase.

## Limitations

- Thirty hand-labeled questions and six chunks are diagnostic, not
  statistically representative; no significance testing was performed.
- The section-to-chunk map intentionally fails if chunk content or chunking
  changes and must then be reviewed and regenerated.
- The similarity thresholds were not calibrated on a separate validation set.
- Live generation and manual generation scoring remain pending Groq
  configuration and independent review.
- Latency samples are local CPU observations; only one cold first-query sample
  was measured.
