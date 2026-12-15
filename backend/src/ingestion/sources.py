"""Discover PDFs in data/manuals and attach document-level metadata.

The filenames carry the info we need, so metadata comes from a small registry
keyed by filename instead of being guessed from PDF content.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from src.ingestion.models import DocType, ManualSource


@dataclass(frozen=True)
class SourceSpec:
    doc_type: DocType
    title: str
    version: str | None
    skip_pages: frozenset[int] = frozenset()
    needs_ocr_cleanup: bool = False


# An unknown PDF dropped into data/manuals fails loudly instead of being ingested with bad metadata.
# skip_pages were found by inspecting each PDF: cover, chapter list, chapter 1 (safety), blanks, back cover.
# Catalog V3.8 has a clean table layer (its OCR'd duplicate is dropped while parsing), so it is
# the source of known-good part numbers used to repair the fully OCR'd V3.4 catalog.
MANUAL_REGISTRY: dict[str, SourceSpec] = {
    "MAN.10.1.03_LINEAPB_EN_V4.1_ONLINE-1.pdf": SourceSpec(
        DocType.OPERATING_MANUAL, "Linea PB Operating Manual", "4.1",
        skip_pages=frozenset(range(1, 8))),
    "MAN.10.1.02_LINEAPB_EN_V3.4.pdf": SourceSpec(
        DocType.OPERATING_MANUAL, "Linea PB Operating Manual", "3.4",
        skip_pages=frozenset(range(1, 5))),
    "LineaPB_Parts_Catalog_V3.8-min.pdf": SourceSpec(
        DocType.PARTS_CATALOG, "Linea PB Parts Catalog", "3.8",
        skip_pages=frozenset({1, 2, 3, 105})),
    "LineaPB_Parts_Catalog_V3.4-min.pdf": SourceSpec(
        DocType.PARTS_CATALOG, "Linea PB Parts Catalog", "3.4",
        skip_pages=frozenset({1, 2, 3, 98}), needs_ocr_cleanup=True),
    "installguide-lineapb.pdf": SourceSpec(
        DocType.INSTALL_GUIDE, "Linea PB Installation Guide", None),
}


# Document types a machine version has none of, borrowed from another version at search time.
# ASSUMPTION (unverified, fine for the demo): the v4.1 machine uses the v3.8 parts catalog.
# Citations still show the borrowed document's own version, so users can see where it came from.
BORROWED_DOCS: dict[str, dict[DocType, str]] = {
    "4.1": {DocType.PARTS_CATALOG: "3.8"},
}


def borrowed_docs(version: str) -> dict[DocType, str]:
    """{doc_type: other version} that searches for `version` also include."""
    return BORROWED_DOCS.get(version, {})


def discover_sources(manuals_dir: Path) -> list[ManualSource]:
    """Return a ManualSource for every PDF in manuals_dir.

    Raises if a PDF is missing from MANUAL_REGISTRY. Clean sources come before
    needs_ocr_cleanup ones, so the vocabulary is built before it's needed.
    """
    sources = []
    for path in sorted(manuals_dir.glob("*.pdf")):
        spec = MANUAL_REGISTRY.get(path.name)
        if spec is None:
            raise ValueError(f"{path.name} is not in MANUAL_REGISTRY (src/ingestion/sources.py)")
        sources.append(ManualSource(
            path=path,
            doc_type=spec.doc_type,
            title=spec.title,
            version=spec.version,
            skip_pages=spec.skip_pages,
            needs_ocr_cleanup=spec.needs_ocr_cleanup,
            file_hash=compute_file_hash(path),
        ))
    return sorted(sources, key=lambda s: s.needs_ocr_cleanup)


def known_versions() -> set[str]:
    """Every version in MANUAL_REGISTRY. Search rejects versions outside this set."""
    return {spec.version for spec in MANUAL_REGISTRY.values() if spec.version}


def machine_versions() -> list[str]:
    """Machine versions with an operating manual, offered when the chat asks for a version."""
    return sorted({
        spec.version for spec in MANUAL_REGISTRY.values()
        if spec.version and spec.doc_type == DocType.OPERATING_MANUAL
    })


def compute_file_hash(path: Path) -> str:
    """sha256 of the file bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
