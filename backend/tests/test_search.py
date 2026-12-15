import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.ingestion.ocr_cleanup import build_part_number_vocabulary
from src.retrieval.search import (
    VersionRequiredError,
    build_where,
    extract_exact_terms,
    extract_version,
    validate_version,
)

client = TestClient(app)
INDEX = build_part_number_vocabulary(["I.1.005", "F.3.020", "F.3.020.01", "934", "L205"])


@pytest.mark.parametrize("version", [None, "", "  ", "9.9"])
def test_search_requires_known_version(version):
    with pytest.raises(VersionRequiredError):
        validate_version(version)


def test_validate_version_normalizes():
    assert validate_version(" v4.1 ") == "4.1"


def test_where_includes_version_agnostic_docs():
    assert build_where("3.4", None) == {"$or": [{"version": "3.4"}, {"version_agnostic": True}]}
    assert build_where("3.8", "parts_catalog")["$and"][1] == {"doc_type": "parts_catalog"}


def test_where_includes_borrowed_parts_catalog():
    assert build_where("4.1", None)["$or"] == [
        {"version": "4.1"},
        {"version_agnostic": True},
        {"$and": [{"version": "3.8"}, {"doc_type": "parts_catalog"}]},
    ]


def test_extract_exact_terms():
    assert extract_exact_terms("what is part 1.1.005?", INDEX) == ["I.1.005"]
    assert extract_exact_terms("F.3.020 vs F.3.020.01", INDEX) == ["F.3.020", "F.3.020.01"]
    assert extract_exact_terms("need l205 connector", INDEX) == ["L205"]
    # Not part numbers, or too ambiguous
    assert extract_exact_terms("3/8 inch line at 93.8 C", INDEX) == []
    assert extract_exact_terms("kit 934", INDEX) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pump noisy on v4.1", "4.1"),
        ("version 3.4.", "3.4"),
        ("Version 4.1", "4.1"),
        ("what's part F.3.020?", None),
        ("boiler at 93.8 C", None),
        ("my 5.0 machine", None),
        ("no version here", None),
    ],
)
def test_extract_version(text, expected):
    assert extract_version(text) == expected


def test_api_search_without_version_is_rejected():
    res = client.post("/api/search", json={"query": "filter alarm"})
    assert res.status_code == 422


def test_api_search_unknown_version_is_rejected():
    res = client.post("/api/search", json={"query": "filter alarm", "version": "9.9"})
    assert res.status_code == 400
    assert "Known versions" in res.json()["detail"]
