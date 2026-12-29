"""Inspect deterministic ingestion of the fictional demo policy.

Run from the backend directory with:
    python -m scripts.ingest_demo_policy
"""

from app.services.policy_ingestion import DEFAULT_DEMO_POLICY_PATH, PolicyCorpus


def main() -> None:
    corpus = PolicyCorpus()
    initial = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    repeated = corpus.ingest_document(DEFAULT_DEMO_POLICY_PATH)
    if not repeated.duplicate or len(corpus.chunks) != len(initial.document.chunks):
        raise RuntimeError("Repeated ingestion did not remain idempotent.")

    document = initial.document
    print(
        f"Loaded fictional policy {document.source_document} "
        f"version {document.version}: {len(document.chunks)} chunks."
    )
    for chunk in document.chunks:
        print(
            f"{chunk.section_id} | page {chunk.page} | chunk {chunk.chunk_index}"
        )
    print("Repeated ingestion is idempotent; no database or network access was used.")


if __name__ == "__main__":
    main()
