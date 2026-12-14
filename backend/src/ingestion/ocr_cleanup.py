"""Repair OCR confusions in the parts catalogs.

What the PDFs actually contain:
- Catalog V3.4: the whole text layer is OCR'd. "Ll003", "WASHER 8,5Xl4Xl,5", "SCREW M5Xl4".
- Catalog V3.8: clean table text ("I.1.005"), followed by a second OCR'd copy of the same
  table ("1.1.005"). The chunker stops reading at the duplicate, so it is never repaired.

Strategy:
1. Part numbers: snap to a vocabulary of known-good part numbers (from the clean V3.8 table)
   by comparing confusion keys (l/I/L -> 1, O/o -> 0, S -> 5, spaces/underscores dropped).
   No match (e.g. a part dropped from V3.8) -> only unambiguous fixes are applied: stray
   spaces removed, lowercase l/o -> 1/0 (real part numbers are upper case), O/I -> 0/1 in
   segments that are otherwise digits. Anything else is kept as-is and logged.
2. Descriptions: fix l/I/O only inside dimension/thread tokens ("M5Xl4" -> "M5X14"),
   plus "0-RING" -> "O-RING" (V3.8 spells it with an O everywhere). Other words are left alone.
"""

import logging
import re

logger = logging.getLogger(__name__)

# Characters OCR mixes up, mapped to a canonical form used only for matching
OCR_CONFUSIONS = str.maketrans({"l": "1", "I": "1", "L": "1", "O": "0", "o": "0", "S": "5"})

# A token that is a measurement/thread spec: digits mixed with X, commas, slashes, M/G prefixes
_DIMENSION_TOKEN = re.compile(r"[MG]?[0-9lIO]+(?:[,./xX][0-9lIO]+)+|[MG][0-9lIO]+")


def confusion_key(token: str) -> str:
    """Canonicalize a token by collapsing OCR confusions, e.g. "I.1.005" and "1.1.005" -> "1.1.005"."""
    # OCR also inserts spaces ("T.1 .083") and drops underscores ("DAD05M INOX")
    token = re.sub(r"[\s_]", "", token)
    # Translate before and after upper() so both "l" and "L" (etc.) collapse
    return token.translate(OCR_CONFUSIONS).upper().translate(OCR_CONFUSIONS)


def build_part_number_vocabulary(part_numbers: list[str]) -> dict[str, str]:
    """Map confusion_key(pn) -> pn for known-good part numbers.

    Keys shared by two different part numbers are ambiguous and dropped, so a correction
    is only ever made when there is exactly one candidate.
    """
    vocabulary: dict[str, str] = {}
    ambiguous: set[str] = set()
    for pn in part_numbers:
        key = confusion_key(pn)
        if key in vocabulary and vocabulary[key] != pn:
            ambiguous.add(key)
        vocabulary[key] = pn
    for key in ambiguous:
        del vocabulary[key]
    return vocabulary


def correct_part_number(token: str, vocabulary: dict[str, str]) -> str:
    """Return the known-good part number for token, or the token with only unambiguous fixes."""
    corrected = vocabulary.get(confusion_key(token))
    if corrected is not None:
        return corrected
    cleaned = _unambiguous_fixes(token)
    logger.info("No vocabulary match for part number %r, using %r", token, cleaned)
    return cleaned


def _unambiguous_fixes(token: str) -> str:
    token = re.sub(r"\s+", "", token).replace("l", "1").replace("o", "0")
    # "P.0l" -> "P.01": a segment of digits with O/I mixed in is all digits
    segments = re.split(r"([./-])", token)
    return "".join(
        seg.replace("O", "0").replace("I", "1")
        if re.fullmatch(r"[0-9OI]+", seg) and any(c.isdigit() for c in seg) else seg
        for seg in segments
    )


def fix_description(description: str) -> str:
    """Replace l/I with 1 and O with 0 inside measurement tokens only, and "0-RING" -> "O-RING":
    "SCREW M5Xl4" -> "SCREW M5X14", "WASHER 8,5Xl4Xl,5" -> "WASHER 8,5X14X1,5"."""
    description = re.sub(r"\b0-RING\b", "O-RING", description)

    def fix(match: re.Match[str]) -> str:
        token = match.group(0)
        if not any(c.isdigit() for c in token):
            return token
        prefix = token[0] if token[0] in "MG" else ""
        body = token[len(prefix):]
        return prefix + body.replace("l", "1").replace("I", "1").replace("O", "0")

    return _DIMENSION_TOKEN.sub(fix, description)
