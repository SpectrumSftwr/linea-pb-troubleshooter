from src.ingestion.chunker import (
    Section,
    Unit,
    classify_heading,
    pack_units,
    parse_parts_page,
    split_into_sections,
    split_into_units,
)
from src.ingestion.models import PageText


def words(text: str) -> int:
    # Stand-in token counter so packing tests don't need the model download
    return len(text.split())


def test_pack_units_closes_chunk_before_overflow():
    units = [Unit("a " * 9, 1), Unit("b " * 8, 1), Unit("c " * 7, 2), Unit("d " * 6, 2)]
    groups = pack_units("H H", units, max_tokens=20, count=words)
    # header(2) + 9 + 8 = 19 fits; adding 7 would be 26, so c starts a new chunk
    assert [[u.text[0] for u in g] for g in groups] == [["a", "b"], ["c", "d"]]


def test_pack_units_never_splits_a_unit_that_fits():
    units = [Unit("x " * 10, 1), Unit("y " * 10, 1)]
    groups = pack_units("H", units, max_tokens=15, count=words)
    assert [g[0].text for g in groups] == [units[0].text, units[1].text]


def test_oversized_unit_splits_on_sentences():
    unit = Unit("One two three. Four five six. Seven eight nine.", 3)
    groups = pack_units("H", [unit], max_tokens=5, count=words)
    texts = [u.text for g in groups for u in g]
    assert texts == ["One two three.", "Four five six.", "Seven eight nine."]
    assert all(words("H\n" + t) <= 5 for t in texts)


def test_classify_heading():
    assert classify_heading("3. Installation") == (1, "3. Installation")
    assert classify_heading("1) Use precautions") == (2, "1) Use precautions")
    assert classify_heading("Programming ModeFilter Alarm") == (3, "Filter Alarm")
    assert classify_heading(
        "(only on ABR espresso machine models) “Technical” Programming"
    ) == (2, "Technical Programming (only on ABR espresso machine models)")
    assert classify_heading("WARNING") is None
    assert classify_heading("Description") is None


def test_sections_continue_when_heading_repeats_on_next_page():
    pages = [
        PageText(66, "# “Technical” Programming\n# Programming ModeFilter Alarm\nStep one"),
        PageText(67, "# “Technical” Programming\n# Programming ModeFilter Alarm\nStep two"),
        PageText(68, "# Programming ModeReset\nReset text"),
    ]
    sections = split_into_sections(pages)
    assert [s.heading_path for s in sections] == [
        ["Technical Programming", "Filter Alarm"],
        ["Technical Programming", "Reset"],
    ]
    assert [line for _, line in sections[0].lines] == ["Step one", "Step two"]


def test_non_structural_headings_stay_as_body_text():
    sections = split_into_sections([PageText(11, "# 3. Installation\n###### WARNING\nUse an RCD.")])
    assert sections[0].heading_path == ["3. Installation"]
    assert [line for _, line in sections[0].lines] == ["WARNING", "Use an RCD."]


def test_table_rows_carry_column_labels():
    section = Section(["x"], [
        (66, "|Display|Operating Procedure|"),
        (66, "|---|---|"),
        (66, "|Cup Warmer<br>DISABLED|Press the T3 button<br>to confirm.|"),
    ])
    units = split_into_units(section)
    assert [u.text for u in units] == [
        "Display: Cup Warmer DISABLED | Operating Procedure: Press the T3 button to confirm."
    ]


# Real raw text from catalog V3.8 p53: clean rows, then the OCR'd column-ordered duplicate
V38_PAGE = """V3.8 – lin ea pb
COFFEE BOILER - MP
Item
Part number
Description
0022
F.3.020
BRACKET GROUP MP

0023
I.1.005
SCREW M5X10 SOCKET CAP S/S A2
52
•
la marzocco
COFFEE BOILER - MP
handmade in florence
Item
Part number
Description
0022
0023
F.3.020
1.1.005
"""

# Real raw text from catalog V3.4 p13: column-ordered table
V34_COLUMN_PAGE = """la marzocco
BODY PANEL ASSEMBLY
Item
Part number
Description
0012
0013
1.1.042
C.1.162
SCREW M4X8 MUSHROOM SLOTTED HEAD S/S A2
LINEA PB SWITCH METAL PLATE
"""


def test_parse_parts_page_stops_at_ocr_duplicate():
    assembly, rows = parse_parts_page(V38_PAGE)
    assert assembly == "COFFEE BOILER - MP"
    assert [(r.item, r.part_number, r.description) for r in rows] == [
        ("0022", "F.3.020", "BRACKET GROUP MP"),
        ("0023", "I.1.005", "SCREW M5X10 SOCKET CAP S/S A2"),
    ]


def test_parse_parts_page_column_ordered():
    assembly, rows = parse_parts_page(V34_COLUMN_PAGE)
    assert assembly == "BODY PANEL ASSEMBLY"
    assert [(r.item, r.part_number) for r in rows] == [("0012", "1.1.042"), ("0013", "C.1.162")]
    assert rows[1].description == "LINEA PB SWITCH METAL PLATE"
