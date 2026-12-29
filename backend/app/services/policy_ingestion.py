"""Deterministic parsing and chunking for versioned policy documents."""

from dataclasses import dataclass
from datetime import date
import hashlib
from pathlib import Path
import re

DEFAULT_DEMO_POLICY_PATH = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "sample_data"
    / "resolveai_fictional_expense_policy.md"
)

_METADATA_PATTERN = re.compile(
    r"^\*\*(?P<key>Document title|Version|Effective from|Classification):"
    r"\*\*\s*(?P<value>.+?)\s*$",
    re.MULTILINE | re.IGNORECASE,
)
_SECTION_PATTERN = re.compile(
    r"^##\s+\[(?P<section_id>[A-Z][A-Z0-9-]+)\]\s+"
    r"(?P<title>.+?)\s+\|\s+Page\s+(?P<page>[1-9][0-9]*)\s*$",
    re.MULTILINE,
)


class PolicyIngestionError(ValueError):
    """A policy document is malformed or lacks required source metadata."""


class PolicyVersionConflict(PolicyIngestionError):
    """The same source/version was previously ingested with different bytes."""


@dataclass(frozen=True)
class PolicyChunk:
    """One deterministic passage with its complete source citation metadata."""

    chunk_id: str
    content: str
    excerpt: str
    source_document: str
    version: str
    effective_from: date
    section_id: str
    section_title: str
    page: int
    chunk_index: int
    is_demo: bool


@dataclass(frozen=True)
class PolicyDocument:
    """Parsed source document and its immutable version metadata."""

    title: str
    source_document: str
    version: str
    effective_from: date
    source_sha256: str
    is_demo: bool
    chunks: tuple[PolicyChunk, ...]


@dataclass(frozen=True)
class IngestionResult:
    """Result of adding a document version to an in-memory corpus."""

    document: PolicyDocument
    duplicate: bool


class PolicyCorpus:
    """In-memory corpus that deduplicates and protects source versions."""

    def __init__(self) -> None:
        self._documents: dict[tuple[str, str], PolicyDocument] = {}

    @property
    def chunks(self) -> tuple[PolicyChunk, ...]:
        """Return all chunks in stable source/version/section order."""
        return tuple(
            chunk
            for key in sorted(self._documents)
            for chunk in self._documents[key].chunks
        )

    @property
    def documents(self) -> tuple[PolicyDocument, ...]:
        """Return all ingested document versions in stable order."""
        return tuple(self._documents[key] for key in sorted(self._documents))

    def ingest_document(
        self,
        path: Path,
        *,
        max_words: int = 120,
    ) -> IngestionResult:
        """Parse and chunk one document; repeat ingestion is idempotent."""
        if max_words < 1:
            raise ValueError("max_words must be positive.")
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PolicyIngestionError("Policy document must be UTF-8 text.") from exc

        metadata = _extract_metadata(text)
        source_document = path.name
        version = metadata["Version"]
        source_hash = hashlib.sha256(raw).hexdigest()
        key = (source_document, version)

        existing = self._documents.get(key)
        if existing is not None:
            if existing.source_sha256 != source_hash:
                raise PolicyVersionConflict(
                    "A policy source/version cannot be replaced with different content."
                )
            return IngestionResult(document=existing, duplicate=True)

        try:
            effective_from = date.fromisoformat(metadata["Effective from"])
        except ValueError as exc:
            raise PolicyIngestionError(
                "Effective from must use the YYYY-MM-DD format."
            ) from exc

        section_matches = list(_SECTION_PATTERN.finditer(text))
        if not section_matches:
            raise PolicyIngestionError("Policy document contains no identified sections.")

        chunks: list[PolicyChunk] = []
        seen_section_ids: set[str] = set()
        is_demo = metadata["Classification"].casefold().startswith(
            "fictional demonstration only"
        )
        for index, match in enumerate(section_matches):
            section_id = match.group("section_id")
            if section_id in seen_section_ids:
                raise PolicyIngestionError(
                    f"Policy section identifier {section_id} is duplicated."
                )
            seen_section_ids.add(section_id)
            end = (
                section_matches[index + 1].start()
                if index + 1 < len(section_matches)
                else len(text)
            )
            body = text[match.end() : end].strip()
            excerpts = _split_into_chunks(body, max_words)
            if not excerpts:
                raise PolicyIngestionError(
                    f"Policy section {section_id} has no readable text."
                )
            for chunk_index, excerpt in enumerate(excerpts):
                stable_key = "\0".join(
                    (
                        source_document,
                        version,
                        section_id,
                        str(chunk_index),
                        excerpt,
                    )
                )
                chunk_id = hashlib.sha256(stable_key.encode("utf-8")).hexdigest()
                chunks.append(
                    PolicyChunk(
                        chunk_id=chunk_id,
                        content=f"{section_id} {match.group('title')}\n{excerpt}",
                        excerpt=excerpt,
                        source_document=source_document,
                        version=version,
                        effective_from=effective_from,
                        section_id=section_id,
                        section_title=match.group("title"),
                        page=int(match.group("page")),
                        chunk_index=chunk_index,
                        is_demo=is_demo,
                    )
                )

        document = PolicyDocument(
            title=metadata["Document title"],
            source_document=source_document,
            version=version,
            effective_from=effective_from,
            source_sha256=source_hash,
            is_demo=is_demo,
            chunks=tuple(chunks),
        )
        self._documents[key] = document
        return IngestionResult(document=document, duplicate=False)


def _extract_metadata(text: str) -> dict[str, str]:
    metadata = {
        match.group("key").casefold(): match.group("value")
        for match in _METADATA_PATTERN.finditer(text)
    }
    required = ("document title", "version", "effective from", "classification")
    missing = [key for key in required if not metadata.get(key)]
    if missing:
        raise PolicyIngestionError(
            f"Policy document is missing metadata: {', '.join(missing)}."
        )
    return {
        "Document title": metadata["document title"],
        "Version": metadata["version"],
        "Effective from": metadata["effective from"],
        "Classification": metadata["classification"],
    }


def _split_into_chunks(text: str, max_words: int) -> tuple[str, ...]:
    paragraphs = [
        " ".join(paragraph.split())
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]
    chunks: list[str] = []
    current: list[str] = []
    current_size = 0

    def flush() -> None:
        nonlocal current, current_size
        if current:
            chunks.append(" ".join(current))
            current = []
            current_size = 0

    for paragraph in paragraphs:
        words = paragraph.split()
        if len(words) > max_words:
            flush()
            for start in range(0, len(words), max_words):
                chunks.append(" ".join(words[start : start + max_words]))
            continue
        if current and current_size + len(words) > max_words:
            flush()
        current.extend(words)
        current_size += len(words)
    flush()
    return tuple(chunks)
