"""Data shapes passed between ingestion stages.

    ManualSource  --parser-->  PageText[]  --chunker-->  Chunk[]  --store-->  Chroma
"""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class DocType(StrEnum):
    # Each type gets its own chunking strategy (see chunker.py)
    OPERATING_MANUAL = "operating_manual"  # prose + procedure tables, heading-structured
    PARTS_CATALOG = "parts_catalog"  # one exploded diagram + parts table per page
    INSTALL_GUIDE = "install_guide"  # short, diagram-heavy, numbered callouts


@dataclass(frozen=True)
class ManualSource:
    """One PDF on disk plus the metadata we know about it before parsing."""

    path: Path
    doc_type: DocType
    title: str  # human-readable, used in citations: "Linea PB Operating Manual"
    version: str | None  # "4.1", "3.8" ...; None = applies to every version (install guide)
    skip_pages: frozenset[int]  # 1-based pages never ingested: covers, TOC, safety/legal, blanks
    needs_ocr_cleanup: bool  # text layer has OCR confusions (l/I/1, O/0), see ocr_cleanup.py
    file_hash: str  # sha256 of the file, lets re-ingestion skip unchanged PDFs


@dataclass(frozen=True)
class PageText:
    """Text for a single PDF page: Markdown for manuals, raw text lines for catalogs."""

    page_number: int  # 1-based, matches the PDF viewer (not the printed page label)
    text: str


@dataclass
class Chunk:
    """The unit we embed and store. One Chunk == one vector in Chroma."""

    id: str  # deterministic: "{source_stem}:p{page_start}:{index}" so re-runs replace, not duplicate
    text: str  # chunk text without the header, returned to the LLM / UI
    embedding_text: str  # context header + text; this is what gets embedded, never truncated
    source: ManualSource
    page_start: int
    page_end: int
    section_path: list[str] = field(default_factory=list)  # ["Technical Programming", "Filter Alarm"]
    exact_terms: list[str] = field(default_factory=list)  # part numbers appearing in this chunk

    def to_metadata(self) -> dict[str, str | int | bool | list[str]]:
        """Flatten into Chroma metadata.

        version=None is stored as version_agnostic=True so the search filter can include it.
        exact_terms is a list so `$contains` matches whole part numbers ("F.3.020" never
        matches "F.3.020.01"); Chroma rejects empty lists, so it's omitted when empty.
        """
        metadata: dict[str, str | int | bool | list[str]] = {
            "filename": self.source.path.name,
            "file_hash": self.source.file_hash,
            "title": self.source.title,
            "doc_type": str(self.source.doc_type),
            "version": self.source.version or "",
            "version_agnostic": self.source.version is None,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section": " > ".join(self.section_path),
        }
        if self.exact_terms:
            metadata["exact_terms"] = self.exact_terms
        return metadata
