# ResolveAI Policy RAG Evaluation Plan

## Phase 1 scope

This is a retrieval-only baseline for the existing fictional demonstration
policy. It does not change production policy data, authentication, compliance
decisions, API behavior, or databases. The baseline uses the existing
deterministic `PolicyCorpus`, `PolicyRetriever` TF-IDF/cosine search, and
`query_policy()` abstention and citation formatting.

The separately maintained evaluation set is
[`backend/evaluation/policy_rag_questions.json`](../backend/evaluation/policy_rag_questions.json).
Its 30 manually curated questions are grounded only in
[`resolveai_fictional_expense_policy.md`](sample_data/resolveai_fictional_expense_policy.md),
version `DEMO-1.0`. Every record has a stable ID, question, category, expected
section IDs, evidence/abstention labels, and answer points or an abstention
expectation. The data is not ingested into production policy tables.

| Category | Questions |
| --- | ---: |
| Exact wording | 6 |
| Paraphrases | 6 |
| Synonyms | 6 |
| Multiple sections | 5 |
| Related but unsupported | 4 |
| Out of domain | 3 |
| **Total** | **30** |

The source contains six sections: `MEAL-001`, `HOTEL-001`, `TRANSIT-001`,
`RECEIPT-001`, `DEADLINE-001`, and `PROHIBITED-001`. The evaluator validates
all expected section IDs, dataset ID uniqueness, evidence labels, answer
points, and source document/version against the parsed policy.

## Metrics and baseline method

Run from `backend` on Windows:

```powershell
.\.venv\Scripts\python.exe -m scripts.evaluate_policy_rag
```

The script builds an in-memory corpus from the policy file and makes no
database or network calls. Ranking metrics use the raw top three TF-IDF results,
deduplicated by section ID, and include only the 23 evidence-supported
questions:

- **Precision@3:** relevant retrieved section IDs divided by 3, averaged over
  answerable questions.
- **Recall@3:** relevant retrieved section IDs divided by expected relevant
  section IDs, averaged over answerable questions.
- **MRR@3:** reciprocal rank of the first expected relevant section in the
  first three unique retrieved sections, averaged over answerable questions.
- **Citation metadata correctness:** emitted citations whose text and document,
  version, section, title, and page match an ingested source chunk, divided by
  all emitted citations.
- **Relevant citation precision:** citations on answerable questions that cite
  an expected section, divided by all citations on those questions.
- **Unsupported-question abstention accuracy:** unsupported questions for which
  the existing `query_policy()` result's `insufficient_evidence` flag matches
  the expected abstention, divided by 7. This tests the current 0.20 TF-IDF
  score threshold, not an LLM answer.

Measured TF-IDF baseline (`K=3`, 30 questions):

| Metric | Result |
| --- | ---: |
| Precision@3 | 0.4493 |
| Recall@3 | 0.9638 |
| MRR@3 | 0.9710 |
| Citation metadata correctness | 31/31 (1.0000) |
| Relevant citation precision | 25/28 (0.8929) |
| Unsupported-question abstention accuracy | 4/7 (0.5714) |

The current abstention threshold failed to abstain on the unsupported
multi-night hotel total, digital receipt format, and sales-tax-rate questions.
These are retrieval false positives, not policy answers; deterministic
compliance decisions remain separate and unchanged.

The small hand-labelled set is diagnostic, not statistically representative.
Precision@3 uses a fixed denominator even when fewer than three unique sections
are returned. Citation metadata correctness checks citation validity, while
relevant citation precision checks topical relevance. Expected answer points
are human-authored labels and are not automatically scored; semantic answer
quality is not applicable to the extractive baseline.

## Planned TF-IDF versus embedding comparison

Keep the source file, parsed chunk text, section IDs, gold labels, `K=3`, and
metric definitions fixed. Compare the existing TF-IDF ranker against
`sentence-transformers/all-MiniLM-L6-v2` embeddings indexed locally with
FAISS CPU. Report both raw ranking metrics and citation relevance using the
same section-level labels. Validate an embedding abstention threshold on a
separate calibration set before comparing abstention accuracy; do not assume
TF-IDF scores and vector similarities have the same scale.

Embedding inference can initially run on CPU; the RTX 3050 is not required.
The first model load requires a model download. Keep the TF-IDF path available
as a baseline and fallback. Add answer-generation evaluation only after an
LLM path exists; consider RAGAS only if custom retrieval, citation, abstention,
and answer checks prove insufficient.

## Dependency compatibility assessment

Compatible package pins based on package metadata and the Python 3.10.11 /
Windows 11 target:

| Package | Recommended version | Compatibility notes |
| --- | --- | --- |
| `sentence-transformers` | `5.7.0` | Requires Python `>=3.10`; supports `transformers>=4.41,<6` and `torch>=1.11`. |
| `torch` | `2.7.1+cpu` | An official CPython 3.10 Windows x64 CPU wheel is available from the PyTorch CPU wheel index. This is a smaller compatible CPU wheel than `2.8.0+cpu`; no CUDA build is used. |
| `faiss-cpu` | `1.16.1` | PyPI publishes a `cp310-cp310-win_amd64` wheel; requires Python `>=3.10` and NumPy `>=1.25`. |
| `langchain-core` | `0.3.80` | Python `>=3.9`; requires Pydantic `>=2.7.4,<3`, which fits the current backend requirements range. |
| `langchain-groq` | `0.3.8` | Python `>=3.9`; requires `langchain-core>=0.3.75,<1` and `groq>=0.30,<1`. |
| `groq` | `0.30.0` | Python `>=3.8`; compatible with the pinned LangChain Groq integration. |

Current LangChain Core 1.x and LangChain Groq 1.x releases require Python
`>=3.11`; do not select those for this Python 3.10 environment. Sentence
Transformers supplies a bounded Transformers dependency. The Phase 1
recommendations were checked against the complete backend requirements using
pip's dry-run resolver in Phase 2. The selected embedding and vector packages
were then installed; LangChain and Groq remain verified candidates only and
were not installed because they are outside the embedding/index scope.

Package requirement and wheel sources:

- [Sentence Transformers 5.7.0](https://pypi.org/project/sentence-transformers/5.7.0/)
- [PyTorch 2.7.1](https://pypi.org/project/torch/2.7.1/) and the
  [official CPU wheel index](https://download.pytorch.org/whl/cpu/torch/)
- [FAISS CPU 1.16.1](https://pypi.org/project/faiss-cpu/1.16.1/)
- [LangChain Core 0.3.80](https://pypi.org/project/langchain-core/0.3.80/)
- [LangChain Groq 0.3.8](https://pypi.org/project/langchain-groq/0.3.8/)
- [Groq 0.30.0](https://pypi.org/project/groq/0.30.0/)

Phase 2 dependency resolution selected `torch==2.7.1+cpu` instead of the
initial `2.8.0+cpu` candidate after verifying the Windows wheel sizes
(approximately 216 MB versus 619 MB). This avoids a much larger download while
remaining within Sentence Transformers' declared `torch>=1.11` requirement.

The Phase 2 implementation uses a lazy CPU encoder and normalized 384-element
vectors with FAISS `IndexFlatIP`. The ignored local index is stored under
`backend/storage/policy_faiss/`; its manifest ties each FAISS position to the
source chunk and citation metadata, and checks the source hash, model,
dimension, format version, and index checksum before reuse. Semantic search
remains separate from the existing TF-IDF API. Its similarity cutoff is
configurable and is not a calibrated compliance or abstention decision. The
Phase 3 RAG gate uses cosine similarity `> 0.42`; measured on this small dataset,
it admitted 22/23 supported questions and retrieved above threshold for 3/7
unsupported questions. Similarity alone cannot establish that retrieved text
answers the precise question; generation must still abstain when evidence does
not contain the requested fact.

## Validation performed

The offline evaluator measured the baseline above without opening a database
connection. Focused policy/evaluator tests passed: 15 passed, 3 API tests
deselected, no failures, and 2 pre-existing dependency deprecation warnings.
The Python modules also passed `compileall`. API endpoint tests requiring the
database fixture were not run in this evaluation-only phase.

In Phase 2, 29 focused semantic-retrieval, policy API/regression, and evaluation
tests passed. `pip check` found no broken requirements. The actual CPU model
produced normalized 384-dimensional embeddings; the local FAISS index built
and reloaded all six policy chunks and ranked the hotel section first for a
hotel-limit query.
