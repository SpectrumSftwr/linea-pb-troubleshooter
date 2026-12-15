"""Query-time search: version filter + exact part-number matching + semantic ranking.

    query, version
       │
       ├─ version missing/unknown ──> VersionRequiredError (no search is run)
       │
       ├─ embed_query(query)           once, reused by both queries below
       │
       ├─ extract_exact_terms(query)   e.g. "F.3.020", "i.1.005"
       │     terms found -> semantic ranking over only the chunks listing those part numbers
       │     fewer than k hits -> topped up with plain semantic results
       │
       └─ semantic search, where (version == v OR version_agnostic == True
                                  OR a doc type v borrows from another version, see sources.py)
"""

import re
from dataclasses import dataclass
from typing import Any

from src.ingestion.ocr_cleanup import confusion_key
from src.ingestion.sources import borrowed_docs, known_versions
from src.retrieval.embeddings import embed_query
from src.retrieval.store import load_part_number_index, query_chunks

# Candidate part-number tokens: letters/digits joined by . / - _
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9./_-]*[A-Za-z0-9]")
# Version mentions like "4.1" or "v3.4", but not pieces of part numbers like "F.3.020"
_VERSION = re.compile(r"(?<![\w.])[vV]?(\d+\.\d+)(?![\w.]*\d)")
# Numbers explicitly marked as a version ("v5.0", "version 5.0", "my 5.0", "PB 5.0"),
# so "boiler at 93.8 C" is never mistaken for one
_MARKED_VERSION = re.compile(
    r"(?:\bv|\bversion\s*|\bpb\s+|\bmy\s+)(\d+\.\d+)(?![\w.]*\d)", re.IGNORECASE
)


class VersionRequiredError(ValueError):
    """Raised before any search when version is missing or not in sources.known_versions()."""


@dataclass
class SearchResult:
    chunk_id: str
    text: str
    distance: float  # cosine distance: 0 = identical, lower is closer
    match_type: str  # "exact" (part-number filtered) | "semantic"
    title: str
    version: str | None
    doc_type: str
    page_start: int
    page_end: int
    section: str


def search(
    query: str, version: str | None, k: int = 5, doc_type: str | None = None
) -> list[SearchResult]:
    """Entry point used by the API and later the RAG agent."""
    where = build_where(validate_version(version), doc_type)
    # Embed once; both the exact-term and the semantic query reuse the vector
    embedding = embed_query(query)
    results: list[SearchResult] = []

    terms = extract_exact_terms(query)
    if terms:
        term_filter = [{"exact_terms": {"$contains": t}} for t in terms]
        term_where = term_filter[0] if len(term_filter) == 1 else {"$or": term_filter}
        results = to_results(
            query_chunks(embedding, k, {"$and": [where, term_where]}), "exact"
        )

    if len(results) < k:
        seen = {r.chunk_id for r in results}
        semantic = to_results(query_chunks(embedding, k, where), "semantic")
        results += [r for r in semantic if r.chunk_id not in seen][: k - len(results)]
    return results


def validate_version(version: str | None) -> str:
    """Return the normalized version ("v4.1" -> "4.1") or raise VersionRequiredError."""
    normalized = (version or "").strip().lstrip("vV")
    if not normalized:
        raise VersionRequiredError("A version is required to search, e.g. '4.1'")
    if normalized not in known_versions():
        raise VersionRequiredError(
            f"Unknown version {version!r}. Known versions: {', '.join(sorted(known_versions()))}"
        )
    return normalized


def find_version_mentions(text: str) -> list[str]:
    """Explicitly marked versions in free text, known or not ("my 5.0 machine" -> ["5.0"])."""
    return _MARKED_VERSION.findall(text)


def strip_version_mentions(text: str) -> str:
    """Remove version numbers ("is it on v4.1" -> "is it on ") to see what else was said."""
    return _VERSION.sub(" ", text)


def extract_version(text: str) -> str | None:
    """Return the first known version mentioned in free text ("pump noisy on v3.4" -> "3.4")."""
    versions = known_versions()
    for candidate in _VERSION.findall(text):
        if candidate in versions:
            return candidate
    return None


def build_where(version: str, doc_type: str | None) -> dict[str, Any]:
    """Chroma metadata filter: version match OR version-agnostic docs OR borrowed docs
    (e.g. v4.1 -> the v3.8 parts catalog), optional doc_type."""
    clauses: list[dict[str, Any]] = [{"version": version}, {"version_agnostic": True}]
    clauses += [
        {"$and": [{"version": other}, {"doc_type": str(borrowed_type)}]}
        for borrowed_type, other in borrowed_docs(version).items()
    ]
    where: dict[str, Any] = {"$or": clauses}
    return {"$and": [where, {"doc_type": doc_type}]} if doc_type else where


def extract_exact_terms(query: str, index: dict[str, str] | None = None) -> list[str]:
    """Find known part numbers in the query, normalized the same way ingestion does
    (confusion-aware, so "1.1.005" or "i.1.005" still finds "I.1.005").

    Only tokens that are actual catalog part numbers count, so "3/8" or "93.8" never
    trigger exact matching. Bare short numbers ("934") are skipped as too ambiguous.
    """
    index = load_part_number_index() if index is None else index
    terms: list[str] = []
    for token in _TOKEN.findall(query):
        if not any(c.isdigit() for c in token):
            continue
        if not ("." in token or "/" in token or len(token) >= 4):
            continue
        part_number = index.get(confusion_key(token))
        if part_number and part_number not in terms:
            terms.append(part_number)
    return terms


def to_results(raw: dict[str, Any], match_type: str) -> list[SearchResult]:
    """Convert Chroma's parallel-list response (one query) into SearchResult objects."""
    results = []
    for chunk_id, document, metadata, distance in zip(
        raw["ids"][0], raw["documents"][0], raw["metadatas"][0], raw["distances"][0], strict=True
    ):
        results.append(SearchResult(
            chunk_id=chunk_id,
            text=document.split("\n", 1)[-1],  # stored document is header + "\n" + text
            distance=float(distance),
            match_type=match_type,
            title=str(metadata["title"]),
            version=str(metadata["version"]) or None,
            doc_type=str(metadata["doc_type"]),
            page_start=int(metadata["page_start"]),
            page_end=int(metadata["page_end"]),
            section=str(metadata["section"]),
        ))
    return results
