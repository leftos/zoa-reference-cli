"""The STAR's altitude at the connecting fix, for the approaches and apps commands."""

from __future__ import annotations

import pytest

from tests.conftest import make_cifp_line
from zoa_ref.charts import ChartInfo
from zoa_ref.commands import do_approaches_lookup

ASSIGN = "assign a crossing altitude"


def _star_leg(transition_id: str, seq_no: str, **altitude: str) -> str:
    """Build a leg of TESTY1 to ALPHA."""
    return make_cifp_line(
        fac_id="KZZZ",
        fac_sub_code="E",
        procedure_id="TESTY1",
        procedure_type="6" if transition_id.startswith("RW") else "5",
        transition_id=transition_id,
        seq_no=seq_no,
        fix_id="ALPHA",
        desc_code="E   ",
        **altitude,
    )


def _approach_leg(procedure_id: str, **altitude: str) -> str:
    """Build the leg that makes ALPHA an IAF of an approach."""
    return make_cifp_line(
        fac_id="KZZZ",
        procedure_id=procedure_id,
        procedure_type="A",
        transition_id="ALPHA",
        fix_id="ALPHA",
        desc_code="E  A",
        path_term="IF",
        **altitude,
    )


@pytest.fixture
def apps(tmp_path, monkeypatch, capsys):
    """Run `apps ZZZ TESTY1` against the given CIFP records and return its output."""
    charts = [
        ChartInfo(
            chart_name=f"ILS RWY {runway}",
            chart_code="IAP",
            pdf_path="",
            faa_ident="",
            icao_ident="",
        )
        for runway in ("12L", "30R")
    ]
    monkeypatch.setattr(
        "zoa_ref.approaches.fetch_charts_from_api", lambda airport: charts
    )
    monkeypatch.setattr("zoa_ref.commands.record_airport", lambda airport: None)
    monkeypatch.setattr("zoa_ref.navaids.get_all_navaid_identifiers", lambda name: [])

    def run(*legs: str) -> str:
        path = tmp_path / "FAACIFP18"
        path.write_text("\n".join(legs) + "\n", encoding="latin-1")
        monkeypatch.setattr("zoa_ref.cifp.ensure_cifp_data", lambda: path)
        do_approaches_lookup("ZZZ", "TESTY1")
        return capsys.readouterr().out

    return run


@pytest.mark.parametrize(
    ("altitude", "shown"),
    [
        ({"alt_1": "04000"}, "4000"),
        ({"alt_desc": "+", "alt_1": "04000"}, "at or above 4000"),
        ({"alt_desc": "-", "alt_1": "FL230"}, "at or below FL230"),
        ({"alt_desc": "B", "alt_1": "09000", "alt_2": "07000"}, "9000-7000"),
    ],
)
def test_charted_altitude_is_shown(apps, altitude, shown):
    output = apps(_star_leg("RW12B", "010", **altitude), _approach_leg("I12L"))

    assert f"Via ALPHA (IAF), STAR altitude {shown}:" in output
    assert ASSIGN not in output


def test_no_altitude_says_to_assign_one(apps):
    output = apps(_star_leg("RW12B", "010"), _approach_leg("I12L"))

    assert f"Via ALPHA (IAF), no STAR altitude, {ASSIGN}:" in output


def test_altitude_on_the_approach_alone_does_not_count(apps):
    output = apps(_star_leg("RW12B", "010"), _approach_leg("I12L", alt_1="07000"))

    assert ASSIGN in output


def test_second_leg_at_the_fix_without_an_altitude_changes_nothing(apps):
    output = apps(
        _star_leg("RW12B", "010", alt_1="04000"),
        _star_leg("RW12B", "020"),
        _approach_leg("I12L"),
    )

    assert "STAR altitude 4000:" in output
    assert ASSIGN not in output


def test_altitude_on_the_common_route_counts(apps):
    output = apps(_star_leg("ALL", "010", alt_1="04000"), _approach_leg("I12L"))

    assert "STAR altitude 4000:" in output


def test_each_runway_gets_its_own_altitude(apps):
    output = apps(
        _star_leg("RW12B", "010", alt_1="04000"),
        _star_leg("RW30B", "010", alt_1="11000"),
        _approach_leg("I12L"),
        _approach_leg("I30R"),
    )

    assert "STAR altitude 4000:\n    - ILS RWY 12L" in output
    assert "STAR altitude 11000:\n    - ILS RWY 30R" in output


def test_altitude_of_another_runway_is_used_when_none_serves_the_approach(apps):
    output = apps(_star_leg("RW12B", "010", alt_1="04000"), _approach_leg("I30R"))

    assert "STAR altitude 4000:\n    - ILS RWY 30R" in output
