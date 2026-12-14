"""PDF -> per-page text.

- Manuals / install guide: PyMuPDF4LLM Markdown. It turns font sizes into headings and
  layout tables into Markdown tables, which the chunker uses to split on structure.
- Parts catalogs: raw PyMuPDF text. PyMuPDF4LLM interleaves the clean table with its OCR'd
  duplicate (V3.8) and drops the spaces between words (V3.4); the raw text layer
  keeps clean, row-ordered "item / part number / description" lines.
"""

import re

import pymupdf
import pymupdf4llm

from src.ingestion.models import DocType, ManualSource, PageText

_PICTURE_TEXT = re.compile(r"<!-- Start of picture text -->(.*?)<!-- End of picture text -->", re.DOTALL)
_MARKUP = re.compile(r"</?(mark|u)>|~~|\*\*")
_PAGE_FURNITURE = re.compile(r"^\s*(EN|\d{1,3}|•)\s*$")
# Picture text shorter than this is a label or page number, not content
_MIN_PICTURE_TEXT = 25


def parse_pdf(source: ManualSource) -> list[PageText]:
    """Return one PageText per page not in source.skip_pages."""
    if source.doc_type is DocType.PARTS_CATALOG:
        return _parse_raw_text(source)
    return _parse_markdown(source)


def _parse_markdown(source: ManualSource) -> list[PageText]:
    with pymupdf.open(source.path) as doc:
        page_indexes = [i for i in range(doc.page_count) if i + 1 not in source.skip_pages]
    # OCR off: every PDF here has a text layer, and the Tesseract fallback is slow
    page_chunks = pymupdf4llm.to_markdown(
        str(source.path), pages=page_indexes, page_chunks=True, use_ocr=False
    )
    return [
        PageText(page_number=chunk["metadata"]["page_number"], text=clean_markdown(chunk["text"]))
        for chunk in page_chunks
    ]


def _parse_raw_text(source: ManualSource) -> list[PageText]:
    with pymupdf.open(source.path) as doc:
        return [
            PageText(page_number=page.number + 1, text=page.get_text())
            for page in doc
            if page.number + 1 not in source.skip_pages
        ]


def clean_markdown(markdown: str) -> str:
    """Strip noise that would pollute embeddings.

    - Picture text: kept when it's real content (e.g. the electrical specs table),
      dropped when it's a short label; <br> becomes a newline.
    - Formatting markup: <mark>, <u>, ~~strikethrough~~, ** bold.
    - Page furniture: "EN" language tag, bare page numbers, bullets on their own line.
    - Runs of blank lines.
    """

    def picture(match: re.Match[str]) -> str:
        text = match.group(1).replace("<br>", "\n").strip()
        return f"\n\n{text}\n\n" if len(text) >= _MIN_PICTURE_TEXT else "\n"

    text = _PICTURE_TEXT.sub(picture, markdown)
    text = _MARKUP.sub("", text)
    lines = [line.rstrip() for line in text.splitlines() if not _PAGE_FURNITURE.match(line)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
