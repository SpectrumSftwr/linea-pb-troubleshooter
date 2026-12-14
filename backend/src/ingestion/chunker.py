"""PageText[] -> Chunk[], with a strategy per DocType.

Rule #1: context stays intact. A chunk is built from whole "units" (a paragraph, a list
item, a procedure step, a table row). Units are packed in order until the next one would
push embedding_text (header + text) past the model limit; the chunk is then closed and a
new one starts with the same context header. Nothing is ever truncated, and a unit is
never split unless it alone is over the limit (then: sentences, as a last resort).

Example with a 256-token limit and a 30-token header:

    units:   [step1: 90] [step2: 80] [step3: 70] [step4: 60]
    chunk A: header + step1 + step2          = 200   (adding step3 -> 270, so close here)
    chunk B: header + step3 + step4          = 160
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from src.config import settings
from src.ingestion.models import Chunk, DocType, ManualSource, PageText
from src.ingestion.ocr_cleanup import correct_part_number, fix_description
from src.retrieval.embeddings import count_tokens

logger = logging.getLogger(__name__)

TokenCounter = Callable[[str], int]


@dataclass
class Section:
    """Text under one heading path, possibly spanning several pages."""

    heading_path: list[str]  # all ancestor headings, outermost first
    lines: list[tuple[int, str]] = field(default_factory=list)  # (page_number, line)


@dataclass
class Unit:
    """Smallest piece of text that must stay whole inside a chunk."""

    text: str
    page: int


@dataclass
class PartRow:
    item: str
    part_number: str
    description: str


def chunk_document(
    source: ManualSource, pages: list[PageText], vocabulary: dict[str, str]
) -> list[Chunk]:
    """Dispatch to the strategy for source.doc_type."""
    if source.doc_type is DocType.PARTS_CATALOG:
        return chunk_parts_catalog(source, pages, vocabulary)
    if source.doc_type is DocType.INSTALL_GUIDE:
        return chunk_install_guide(source, pages)
    return chunk_operating_manual(source, pages)


# --- Operating manual: heading-aware ---------------------------------------------------------

_HEADING = re.compile(r"^#{1,6}\s+(.*)$")
_CHAPTER = re.compile(r"^\d{1,2}\.\s+\S")  # "3. Installation"
_SUBSECTION = re.compile(r"^\d{1,2}\)\s+\S")  # "1) Use precautions"
_PROGRAMMING_CONTEXT = re.compile(r"[“\"](Barista|Technical)[”\"] Programming")
_MODEL_RESTRICTION = re.compile(r"\(only on [^)]*\)")
_PROGRAMMING_MODE = "Programming Mode"


def chunk_operating_manual(source: ManualSource, pages: list[PageText]) -> list[Chunk]:
    """split_into_sections -> split_into_units -> pack_units per section.

    Sections never share a chunk: a new heading always starts a new chunk, even if
    the previous one has room left.
    """
    chunks: list[Chunk] = []
    for section in split_into_sections(pages):
        header = build_context_header(source, section.heading_path)
        for group in pack_units(header, split_into_units(section)):
            chunks.append(make_chunk(source, header, group, section.heading_path, len(chunks)))
    return chunks


def classify_heading(text: str) -> tuple[int, str] | None:
    """Map a Markdown heading to (level, label), or None if it isn't a real section break.

    PyMuPDF4LLM marks anything in a large/bold font as a heading, so most "headings"
    (WARNING, Description, Display, stray lines) are body text. Only these structure
    the manuals:
        1  chapter            "3. Installation"
        2  numbered subsection "1) Use precautions"
        2  programming mode    "Technical Programming (only on ABR espresso machine models)"
        3  parameter           "Programming ModeFilter Alarm" -> "Filter Alarm"
    """
    text = " ".join(text.split())
    if _CHAPTER.match(text):
        return 1, text
    if _SUBSECTION.match(text):
        return 2, text
    if context := _PROGRAMMING_CONTEXT.search(text):
        restriction = _MODEL_RESTRICTION.search(text)
        label = f"{context.group(1)} Programming"
        return 2, f"{label} {restriction.group(0)}" if restriction else label
    if _PROGRAMMING_MODE in text:
        # The parser glues the page tab "Programming Mode" onto the parameter name
        label = " ".join(text.replace(_PROGRAMMING_MODE, " ").split())
        return (3, label) if label else None
    return None


def split_into_sections(pages: list[PageText]) -> list[Section]:
    """Walk headings across pages, tracking the heading stack.

    The manual repeats "Technical Programming" + the parameter name at the top of every
    page of a parameter; a heading path identical to the previous section continues it
    instead of starting a new one.
    """
    sections: list[Section] = []
    current = Section(heading_path=[])
    stack: list[tuple[int, str]] = []  # (level, label); levels can skip, e.g. no chapter above

    def close(section: Section) -> None:
        if not any(line.strip() for _, line in section.lines):
            return
        if sections and sections[-1].heading_path == section.heading_path:
            sections[-1].lines.extend(section.lines)
        else:
            sections.append(section)

    for page in pages:
        for line in page.text.splitlines():
            match = _HEADING.match(line)
            heading = classify_heading(match.group(1)) if match else None
            if heading is None:
                # Non-structural headings stay as body text, without the # markers
                current.lines.append((page.page_number, match.group(1) if match else line))
                continue
            level, label = heading
            stack = [(lvl, lbl) for lvl, lbl in stack if lvl < level] + [(level, label)]
            path = [lbl for _, lbl in stack]
            if path != current.heading_path:
                close(current)
                current = Section(heading_path=path)
    close(current)
    return sections


def split_into_units(section: Section) -> list[Unit]:
    """Break section text into paragraphs, list items and table rows.

    Table cells are labeled with their column header ("Display: ... | Operating Procedure: ...")
    so a row still makes sense when it lands in a later chunk.
    """
    units: list[Unit] = []
    paragraph: list[str] = []
    paragraph_page = 0
    table_header: list[str] | None = None

    def flush_paragraph() -> None:
        if paragraph:
            units.append(Unit(" ".join(paragraph), paragraph_page))
            paragraph.clear()

    for page, raw in section.lines:
        line = raw.strip()
        if line.startswith("|"):
            flush_paragraph()
            cells = [_clean_cell(c) for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                continue  # Markdown separator row
            if table_header is None:
                table_header = cells
                continue
            row = _label_cells(table_header, cells)
            if row:
                units.append(Unit(row, page))
            continue
        table_header = None
        if not line:
            flush_paragraph()
        elif re.match(r"^([-•▪*]|\d{1,2}[.)])\s+", line):
            flush_paragraph()
            units.append(Unit(line, page))
        else:
            if not paragraph:
                paragraph_page = page
            paragraph.append(line)
    flush_paragraph()
    return units


def _clean_cell(cell: str) -> str:
    return " ".join(cell.replace("<br>", " ").split())


def _label_cells(header: list[str], cells: list[str]) -> str:
    parts = []
    for i, cell in enumerate(cells):
        if not cell:
            continue
        name = header[i] if i < len(header) else ""
        parts.append(f"{name}: {cell}" if name else cell)
    return " | ".join(parts)


# --- Packing ---------------------------------------------------------------------------------


def pack_units(
    header: str,
    units: list[Unit],
    max_tokens: int | None = None,
    count: TokenCounter = count_tokens,
) -> list[list[Unit]]:
    """Greedy, order-preserving packing: close the current group as soon as the next unit
    would push header + text over max_tokens. A single oversized unit is split by
    split_oversized_unit first."""
    max_tokens = max_tokens or settings.embedding_max_tokens
    groups: list[list[Unit]] = []
    current: list[Unit] = []

    for unit in units:
        if count(_join(header, [unit])) > max_tokens:
            pieces = split_oversized_unit(header, unit, max_tokens, count)
        else:
            pieces = [unit]
        for piece in pieces:
            if current and count(_join(header, current + [piece])) > max_tokens:
                groups.append(current)
                current = []
            current.append(piece)
    if current:
        groups.append(current)
    return groups


def split_oversized_unit(
    header: str, unit: Unit, max_tokens: int, count: TokenCounter
) -> list[Unit]:
    """Last resort for one unit bigger than the budget: split on sentence boundaries,
    and on word boundaries only if a single sentence is still too long."""
    sentences = re.split(r"(?<=[.!?;])\s+", unit.text)
    if len(sentences) == 1:
        sentences = unit.text.split()
    pieces: list[Unit] = []
    current = ""
    for sentence in sentences:
        candidate = f"{current} {sentence}".strip()
        if current and count(_join(header, [Unit(candidate, unit.page)])) > max_tokens:
            pieces.append(Unit(current, unit.page))
            candidate = sentence
        current = candidate
    if current:
        pieces.append(Unit(current, unit.page))
    # A piece can still be too long if it is a single sentence; split that one by words
    result: list[Unit] = []
    for piece in pieces:
        if count(_join(header, [piece])) > max_tokens and " " in piece.text and piece.text != unit.text:
            result.extend(split_oversized_unit(header, piece, max_tokens, count))
        else:
            result.append(piece)
    return result


def _join(header: str, units: list[Unit]) -> str:
    return header + "\n" + "\n".join(u.text for u in units)


# --- Parts catalog: one assembly per page ----------------------------------------------------

_ITEM = re.compile(r"^\d{4}$")
_CATALOG_NOISE = re.compile(
    r"^(•|la marzocco|handmade in florence|\d{1,3}|V\s*3[\s.\d]*[-–].*|Pag\.)$", re.IGNORECASE
)
_TABLE_HEADER = ["Item", "Part number", "Description"]


def chunk_parts_catalog(
    source: ManualSource, pages: list[PageText], vocabulary: dict[str, str]
) -> list[Chunk]:
    """Each catalog page is one assembly (e.g. "COFFEE BOILER - MP") with its parts table.

    Each part row becomes one unit ("item 0022 | F.3.020 | BRACKET GROUP MP") and the
    header carries the assembly name, so it repeats in every chunk of a large table.
    OCR'd sources get part numbers snapped to the vocabulary and dimensions fixed.
    Pages without a parts table (e.g. Specifications) are chunked as plain lines.
    """
    chunks: list[Chunk] = []
    for page in pages:
        assembly, rows = parse_parts_page(page.text)
        if source.needs_ocr_cleanup:
            rows = [
                PartRow(r.item, correct_part_number(r.part_number, vocabulary),
                        fix_description(r.description))
                for r in rows
            ]
        if rows:
            path = [assembly] if assembly else []
            units = [Unit(f"item {r.item} | {r.part_number} | {r.description}", page.page_number)
                     for r in rows]
        else:
            lines = _content_lines(page.text)
            if sum(len(line) for line in lines) < 50:
                continue  # nothing worth embedding (blank or diagram-only page)
            path = [lines[0]]
            text = " ".join(lines[1:])
            if source.needs_ocr_cleanup:
                text = fix_description(text)
            units = [Unit(text, page.page_number)]
        header = build_context_header(source, path)
        for group in pack_units(header, units):
            chunk = make_chunk(source, header, group, path, len(chunks))
            chunk.exact_terms = _part_numbers_in(group, rows)
            chunks.append(chunk)
    return chunks


def parse_parts_page(text: str) -> tuple[str, list[PartRow]]:
    """Return (assembly_name, rows) from a catalog page's raw text.

    Row order (usual): item, part number, description lines, next item... On V3.8 the
    page then repeats the table column by column (the OCR'd duplicate); reading stops as
    soon as an item is followed by another item, or the header / assembly name repeats.

    Column order (some V3.4 pages): all items, then all part numbers, then all
    descriptions. Used only when the table starts that way.
    """
    lines = _content_lines(text)
    start = _header_index(lines)
    if start < 0:
        return "", []
    assembly = lines[start - 1] if start > 0 else ""
    if assembly.startswith("-") and start > 1:
        assembly = f"{lines[start - 2]} {assembly}"  # name wrapped onto two lines

    i = start + len(_TABLE_HEADER)
    if i + 1 < len(lines) and _ITEM.match(lines[i]) and _ITEM.match(lines[i + 1]):
        return assembly, _parse_column_ordered(lines[i:], assembly)

    rows: list[PartRow] = []
    while i < len(lines) and _ITEM.match(lines[i]):
        if i + 1 >= len(lines) or _ITEM.match(lines[i + 1]):
            break  # column-ordered duplicate starts here
        item, part_number = lines[i], lines[i + 1]
        description: list[str] = []
        i += 2
        while i < len(lines) and not _ITEM.match(lines[i]) and lines[i] not in (assembly, "Item"):
            description.append(lines[i])
            i += 1
        rows.append(PartRow(item, part_number, " ".join(description)))
        if i < len(lines) and lines[i] in (assembly, "Item"):
            break
    return assembly, rows


def _parse_column_ordered(lines: list[str], assembly: str) -> list[PartRow]:
    """items x n, part numbers x n, descriptions x n. If the description count doesn't
    line up (a wrapped description), rows can't be paired safely and none are returned."""
    n = 0
    while n < len(lines) and _ITEM.match(lines[n]):
        n += 1
    part_numbers = lines[n : 2 * n]
    descriptions = []
    for line in lines[2 * n :]:
        if line in (assembly, "Item"):
            break
        descriptions.append(line)
    if len(part_numbers) != n or len(descriptions) != n:
        logger.warning("Column-ordered table under %r doesn't line up, skipping rows", assembly)
        return []
    return [PartRow(*row) for row in zip(lines[:n], part_numbers, descriptions, strict=True)]


def _content_lines(text: str) -> list[str]:
    lines = (" ".join(line.split()) for line in text.splitlines())
    # "00 11" -> "0011": stray space inside an item number
    lines = (re.sub(r"^(\d{2}) (\d{2})$", r"\1\2", line) for line in lines)
    return [line for line in lines if line and not _CATALOG_NOISE.match(line)]


def _header_index(lines: list[str]) -> int:
    for i in range(len(lines) - 2):
        if lines[i : i + 3] == _TABLE_HEADER:
            return i
    return -1


def _part_numbers_in(group: list[Unit], rows: list[PartRow]) -> list[str]:
    texts = {u.text for u in group}
    return sorted({
        r.part_number for r in rows
        if f"item {r.item} | {r.part_number} | {r.description}" in texts
    })


# --- Install guide: page-level ---------------------------------------------------------------


def chunk_install_guide(source: ManualSource, pages: list[PageText]) -> list[Chunk]:
    """Short doc: units are numbered callouts ("3a. 3/8” compression cold water supply line")
    and paragraphs, packed per page under one section."""
    chunks: list[Chunk] = []
    for page in pages:
        section = Section(heading_path=[], lines=[(page.page_number, line)
                                                  for line in page.text.splitlines()])
        units = [u for u in split_into_units(section) if len(u.text) > 3]
        header = build_context_header(source, [])
        for group in pack_units(header, units):
            chunks.append(make_chunk(source, header, group, [], len(chunks)))
    return chunks


# --- Shared helpers --------------------------------------------------------------------------


def build_context_header(source: ManualSource, section_path: list[str]) -> str:
    """The context line repeated at the top of every chunk's embedding_text:

        Linea PB Operating Manual v4.1 > Technical Programming > Filter Alarm
    """
    title = f"{source.title} v{source.version}" if source.version else source.title
    return " > ".join([title, *section_path])


def make_chunk(
    source: ManualSource,
    header: str,
    units: list[Unit],
    section_path: list[str],
    index: int,
) -> Chunk:
    """Build a Chunk with a deterministic id and embedding_text = header + text."""
    page_start = min(u.page for u in units)
    return Chunk(
        id=f"{source.path.stem}:p{page_start}:{index}",
        text="\n".join(u.text for u in units),
        embedding_text=_join(header, units),
        source=source,
        page_start=page_start,
        page_end=max(u.page for u in units),
        section_path=section_path,
    )


def assert_fits(chunk: Chunk, max_tokens: int | None = None) -> None:
    """Fail ingestion if embedding_text is over the model limit: this guarantees the
    model never silently truncates a chunk."""
    max_tokens = max_tokens or settings.embedding_max_tokens
    tokens = count_tokens(chunk.embedding_text)
    if tokens > max_tokens:
        raise ValueError(f"Chunk {chunk.id} has {tokens} tokens, over the {max_tokens} limit")
