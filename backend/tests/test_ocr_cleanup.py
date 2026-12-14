from src.ingestion.ocr_cleanup import (
    build_part_number_vocabulary,
    confusion_key,
    correct_part_number,
    fix_description,
)

VOCABULARY = build_part_number_vocabulary(["I.1.005", "L100/5", "DADO5M_INOX", "T.1.083"])


def test_confusion_key_collapses_ocr_lookalikes():
    assert confusion_key("I.1.005") == confusion_key("1.1.005") == confusion_key("l.1.OO5")
    assert confusion_key("T.1 .083") == confusion_key("T.1.083")


def test_correct_part_number_snaps_to_vocabulary():
    assert correct_part_number("1.1.005", VOCABULARY) == "I.1.005"
    assert correct_part_number("Ll00/5", VOCABULARY) == "L100/5"
    assert correct_part_number("DAD05M INOX", VOCABULARY) == "DADO5M_INOX"
    assert correct_part_number("T.1 .083", VOCABULARY) == "T.1.083"


def test_unmatched_part_number_gets_only_unambiguous_fixes():
    assert correct_part_number("L032/P.Ol", VOCABULARY) == "L032/P.01"
    assert correct_part_number("F.1.026", VOCABULARY) == "F.1.026"


def test_ambiguous_vocabulary_keys_are_dropped():
    vocabulary = build_part_number_vocabulary(["I.1.005", "1.1.005"])
    assert vocabulary == {}


def test_fix_description_only_touches_measurements():
    assert fix_description("SCREW M5Xl4 SOCKET CAP S/S A2") == "SCREW M5X14 SOCKET CAP S/S A2"
    assert fix_description("WASHER 8,5Xl4Xl,5 S/S A2") == "WASHER 8,5X14X1,5 S/S A2"
    assert fix_description("NUT Gl/4 H8 WR20 BRASS") == "NUT G1/4 H8 WR20 BRASS"
    assert fix_description("0-RING 2X28 FLOWMETER SILICONE") == "O-RING 2X28 FLOWMETER SILICONE"
    assert fix_description("SOLENOID VALVE COIL") == "SOLENOID VALVE COIL"
