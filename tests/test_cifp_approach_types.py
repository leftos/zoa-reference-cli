"""Approach names matched to CIFP ids, and the RNAV (RNP) and RNAV (GPS) labels."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.conftest import make_cifp_line
from zoa_ref import cifp

AIRPORT = "ZZZ"
# Each approach has its own leg fix, so legs show which ids a result came from
APPROACH_FIXES = {
    "R28LY": "ALPHA",
    "H28LZ": "BRAVO",
    "R30-Y": "CHARL",
    "H30-Z": "DELTA",
    "I17RX": "ECHOO",
    "I17RY": "FOXTR",
    "I28R": "GOLFF",
}


@pytest.fixture(autouse=True)
def write_approaches(tmp_path, monkeypatch) -> Callable[[dict[str, str]], None]:
    """Point the CIFP reader at a file holding one leg per synthetic approach.

    Returns:
        A writer that replaces the file with other approaches.
    """
    path = tmp_path / "FAACIFP18"

    def write(approaches: dict[str, str]) -> None:
        lines = [
            make_cifp_line(fac_id="KZZZ", procedure_id=approach_id, fix_id=fix_id)
            for approach_id, fix_id in approaches.items()
        ]
        path.write_text("\n".join(lines) + "\n", encoding="latin-1")

    write(APPROACH_FIXES)
    monkeypatch.setattr("zoa_ref.cifp.ensure_cifp_data", lambda: path)
    return write


@pytest.mark.parametrize(
    ("name", "matching", "used"),
    [
        ("RNAV 28L", ["H28LZ", "R28LY"], None),
        ("RNAV Y 28L", ["R28LY"], "R28LY"),
        ("RNAV 28L Y", ["R28LY"], "R28LY"),
        ("RNAV28LY", ["R28LY"], "R28LY"),
        ("RNAV Z 28L Y", ["R28LY"], "R28LY"),
        ("RNP 28L", ["H28LZ"], "H28LZ"),
        ("RNAV 30 Z", ["H30-Z"], "H30-Z"),
        ("ILS Y 17R", ["I17RY"], "I17RY"),
        ("ILS 17R", ["I17RX", "I17RY"], None),
        ("ILS 28R", ["I28R"], "I28R"),
        ("ILS 28R Z", [], "I28R"),
        ("RNAV 28L X", [], None),
    ],
)
def test_approach_name_resolution(name, matching, used):
    assert cifp.find_matching_procedures(AIRPORT, name) == matching

    detail = cifp.get_procedure_detail(AIRPORT, name)

    if used is None:
        assert detail is None
    else:
        assert detail is not None
        assert detail.identifier == used
        assert [leg.fix_identifier for leg in detail.common_legs] == [
            APPROACH_FIXES[used]
        ]


@pytest.mark.parametrize(
    ("only", "name"),
    [("R28LY", "RNAV 28L Z"), ("H10RZ", "RNP X 10R")],
)
def test_other_variant_is_not_substituted(write_approaches, only, name):
    write_approaches({only: "ALPHA"})

    assert cifp.get_procedure_detail(AIRPORT, name) is None


@pytest.mark.parametrize(
    ("name", "label"),
    [("RNP 28L", "RNAV (RNP)"), ("RNAV Y 28L", "RNAV (GPS)")],
)
def test_found_approach_label(name, label):
    detail = cifp.get_procedure_detail(AIRPORT, name)

    assert detail is not None
    assert detail.approach_type == label


@pytest.mark.parametrize(
    ("fix", "label"),
    [("BRAVO", "RNAV (RNP)"), ("ALPHA", "RNAV (GPS)")],
)
def test_fix_uses_approach_label(fix, label):
    uses = cifp.find_fix_uses(fix).procedures

    assert [use.approach_type for use in uses] == [label]


@pytest.mark.parametrize(
    ("approach_id", "label"),
    [
        ("LDA-C", "LDA"),
        ("LBC-B", "LOC/DME BC"),
        ("VDM-A", "VOR/DME"),
        ("LOC-A", "LOC"),
        ("NDB-A", "NDB"),
        ("RNV-A", "RNAV (GPS)"),
        ("VOR-A", "VOR"),
        ("L28R", "LOC"),
        ("X28R", "LDA"),
        ("H30-Z", "RNAV (RNP)"),
    ],
)
def test_approach_type_from_id(approach_id, label):
    assert cifp._parse_approach_type(approach_id) == label
