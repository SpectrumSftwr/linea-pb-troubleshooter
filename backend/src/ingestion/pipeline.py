"""Ingestion entry point: discover -> parse -> chunk -> embed + store.

Run manually (not on API startup):
    uv run python -m src.ingestion.pipeline            # incremental: skip unchanged PDFs
    uv run python -m src.ingestion.pipeline --rebuild  # drop collection, re-ingest everything
    docker compose exec backend python -m src.ingestion.pipeline
"""

import argparse
import logging
from dataclasses import dataclass, field

from src.config import settings
from src.ingestion.chunker import assert_fits, chunk_document, parse_parts_page
from src.ingestion.models import Chunk, DocType, ManualSource
from src.ingestion.ocr_cleanup import build_part_number_vocabulary
from src.ingestion.parser import parse_pdf
from src.ingestion.sources import discover_sources
from src.retrieval import store

logger = logging.getLogger(__name__)


@dataclass
class IngestReport:
    """Per-run summary printed at the end, useful for sanity-checking chunk counts."""

    ingested: dict[str, int] = field(default_factory=dict)  # filename -> chunks written
    skipped: list[str] = field(default_factory=list)  # unchanged since last run (same file_hash)


def run_ingestion(rebuild: bool = False) -> IngestReport:
    """Ingest every source in settings.manuals_dir.

    Catalogs are always parsed (raw text, ~1s) because their part numbers feed both the
    OCR-repair vocabulary and the query-time part-number index; they are only re-embedded
    when the file changed. Unchanged manuals are skipped entirely.
    """
    sources = discover_sources(settings.manuals_dir)
    if rebuild:
        store.reset_collection()

    vocabulary = build_vocabulary(sources)
    report = IngestReport()
    all_part_numbers: list[str] = []

    for source in sources:
        unchanged = not rebuild and is_source_unchanged(source)
        if unchanged and source.doc_type is not DocType.PARTS_CATALOG:
            report.skipped.append(source.path.name)
            continue
        chunks = build_chunks(source, vocabulary)
        all_part_numbers += [pn for c in chunks for pn in c.exact_terms]
        if unchanged:
            report.skipped.append(source.path.name)
            continue
        store.replace_source_chunks(source.path.name, chunks)
        report.ingested[source.path.name] = len(chunks)
        logger.info("Ingested %s: %d chunks", source.path.name, len(chunks))

    store.save_part_number_index(build_part_number_vocabulary(all_part_numbers))
    return report


def build_vocabulary(sources: list[ManualSource]) -> dict[str, str]:
    """Known-good part numbers from the catalogs that don't need OCR cleanup."""
    part_numbers = [
        row.part_number
        for source in sources
        if source.doc_type is DocType.PARTS_CATALOG and not source.needs_ocr_cleanup
        for page in parse_pdf(source)
        for row in parse_parts_page(page.text)[1]
    ]
    return build_part_number_vocabulary(part_numbers)


def build_chunks(source: ManualSource, vocabulary: dict[str, str]) -> list[Chunk]:
    """parse_pdf -> chunk_document -> assert_fits on every chunk."""
    chunks = chunk_document(source, parse_pdf(source), vocabulary)
    for chunk in chunks:
        assert_fits(chunk)
    return chunks


def is_source_unchanged(source: ManualSource) -> bool:
    """True if the collection already holds chunks with this file_hash."""
    return store.stored_file_hash(source.path.name) == source.file_hash


def main() -> None:
    """CLI: parse --rebuild, run_ingestion, print IngestReport."""
    parser = argparse.ArgumentParser(description="Ingest manuals into the vector store")
    parser.add_argument("--rebuild", action="store_true", help="drop the collection first")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    report = run_ingestion(rebuild=args.rebuild)
    for name, count in report.ingested.items():
        print(f"ingested  {count:5d} chunks  {name}")
    for name in report.skipped:
        print(f"skipped   (unchanged)  {name}")


if __name__ == "__main__":
    main()
