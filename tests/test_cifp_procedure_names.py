"""Procedure names typed or charted with words, matched to CIFP identifiers."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from tests.conftest import make_cifp_line
from zoa_ref import cifp
from zoa_ref.cli import main

AIRPORT = "ZZZ"
CHART_NAME = "BIG SUR THREE"


@pytest.fixture(autouse=True)
def _navaid_indexes(monkeypatch):
    """Serve a fixed navaid index, so a test doesn't depend on the AIRAC cycle."""
    navaids = {
        "BIG SUR": [SimpleNamespace(ident="BSR")],
        "POINT REYES": [SimpleNamespace(ident="PYE")],
        "CONCORD": [SimpleNamespace(ident="CCR"), SimpleNamespace(ident="CON")],
    }
    monkeypatch.setattr("zoa_ref.nasr._build_navaid_indexes", lambda: ({}, navaids))


@pytest.fixture
def procedure_file(tmp_path, monkeypatch) -> Callable[[str], None]:
    """Point the CIFP reader at a file holding one BSR3 procedure."""

    def write(subsection: str) -> None:
        line = make_cifp_line(
            fac_id="KZZZ",
            fac_sub_code=subsection,
            procedure_id="BSR3",
            procedure_type="2",
            fix_id="WESLA",
        )
        path = tmp_path / "FAACIFP18"
        path.write_text(line + "\n", encoding="latin-1")
        monkeypatch.setattr("zoa_ref.cifp.ensure_cifp_data", lambda: path)

    return write


@pytest.mark.parametrize(
    ("name", "prefixes"),
    [
        ("SCOLA1", ["SCOLA1"]),
        ("SCOLA ONE", ["SCOLA1"]),
        ("CONCORD TWO", ["CONCORD2", "CCR2", "CON2"]),
        ("CONCORD2", ["CONCORD2", "CCR2", "CON2"]),
        ("BIG SUR THREE", ["BIGSUR3", "BSR3"]),
        ("BIG SUR3", ["BIGSUR3", "BSR3"]),
        ("BIGSUR3", ["BIGSUR3", "BSR3"]),
        ("POINT REYES THREE", ["POINTREYES3", "PYE3"]),
        ("H17LZ", ["H17LZ"]),
        ("HANGTOWN", ["HANGTOWN"]),
    ],
)
def test_identifier_prefixes(name, prefixes):
    assert cifp._procedure_id_prefixes(name) == prefixes


def test_star_data_by_chart_name(procedure_file):
    procedure_file("E")

    star = cifp.get_star_data(AIRPORT, CHART_NAME)

    assert star is not None
    assert star.waypoints == ["WESLA"]


def test_dp_data_by_chart_name(procedure_file):
    procedure_file("D")

    dp = cifp.get_dp_data(AIRPORT, CHART_NAME)

    assert dp is not None
    assert dp.waypoints == ["WESLA"]


def test_matching_procedures_by_chart_name(procedure_file):
    procedure_file("E")

    assert cifp.find_matching_procedures(AIRPORT, CHART_NAME) == ["BSR3"]


def test_procedure_detail_by_chart_name(procedure_file):
    procedure_file("E")

    detail = cifp.get_procedure_detail(AIRPORT, CHART_NAME)

    assert detail is not None
    assert detail.procedure_type == "STAR"
    assert [leg.fix_identifier for leg in detail.common_legs] == ["WESLA"]


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        (CHART_NAME, "ZZZ - BSR3"),
        ("BSR4", "-> Matched: BSR3"),
    ],
)
def test_cifp_command(procedure_file, monkeypatch, name, shown):
    procedure_file("E")
    monkeypatch.setattr("zoa_ref.commands.record_airport", lambda airport: None)

    result = CliRunner().invoke(main, ["cifp", AIRPORT, name])

    assert result.exit_code == 0, repr(result.exception)
    assert shown in result.output
