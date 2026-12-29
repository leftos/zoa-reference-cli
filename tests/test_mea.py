"""Tests for attaching MEAs to airway segments.

A NASR AWY1 record belongs to the segment that starts at its point.
"""

import pytest

from zoa_ref import mea
from zoa_ref.nasr import AirwayFix, AirwayRestriction

V334_FIXES = ["SJC", "SUNOL", "ALTAM", "OAKEY", "VISTO", "SAC"]
V334_MEAS = [5000, 5000, 5000, 2500, 2500, 2500]


def _fixes(points: dict[int, str]) -> list[AirwayFix]:
    return [AirwayFix(name, seq, 0.0, 0.0) for seq, name in points.items()]


def _restrictions(
    airway: str, meas: dict[int, int | None]
) -> dict[int, AirwayRestriction]:
    return {
        seq: AirwayRestriction(airway, seq, value, None, None)
        for seq, value in meas.items()
    }


@pytest.fixture
def airway_data(monkeypatch):
    """Install one airway, given as point names and MEAs by sequence number."""

    def install(airway: str, points: dict[int, str], meas: dict[int, int | None]):
        monkeypatch.setattr(mea, "load_airways", lambda: {airway: _fixes(points)})
        monkeypatch.setattr(
            mea,
            "load_airway_restrictions",
            lambda: {airway: _restrictions(airway, meas)},
        )

    return install


@pytest.fixture
def v334(airway_data):
    seqs = range(10, 70, 10)
    airway_data("V334", dict(zip(seqs, V334_FIXES)), dict(zip(seqs, V334_MEAS)))


def _legs(result: mea.MeaResult) -> list[tuple[str, str, int]]:
    return [(s.segment_start, s.segment_end, s.mea) for s in result.segments]


def test_whole_airway(v334):
    result = mea.get_mea_for_route("V334")
    assert _legs(result) == [
        ("SJC", "SUNOL", 5000),
        ("SUNOL", "ALTAM", 5000),
        ("ALTAM", "OAKEY", 5000),
        ("OAKEY", "VISTO", 2500),
        ("VISTO", "SAC", 2500),
    ]
    assert result.max_mea == 5000


def test_one_leg(v334):
    result = mea.get_mea_for_route("ALTAM V334 OAKEY")
    assert _legs(result) == [("ALTAM", "OAKEY", 5000)]
    assert result.max_mea == 5000


def test_entry_to_last_point(v334):
    result = mea.get_mea_for_route("OAKEY V334 SAC")
    assert _legs(result) == [("OAKEY", "VISTO", 2500), ("VISTO", "SAC", 2500)]
    assert result.max_mea == 2500


def test_against_sequence_order(v334):
    result = mea.get_mea_for_route("SAC V334 OAKEY")
    assert _legs(result) == [("OAKEY", "VISTO", 2500), ("VISTO", "SAC", 2500)]
    assert result.max_mea == 2500


def test_altitude_below_mea_is_not_safe(v334):
    result = mea.get_mea_for_route("ALTAM V334 OAKEY", altitude=3000)
    assert result.is_safe is False
    assert _legs(result) == [("ALTAM", "OAKEY", 5000)]


def test_irregular_spacing_pairs_neighbours(airway_data):
    airway_data("V1", {10: "AAA", 25: "BBB", 30: "CCC"}, {10: 3000, 25: 4000})
    result = mea.get_mea_for_route("V1")
    assert _legs(result) == [("AAA", "BBB", 3000), ("BBB", "CCC", 4000)]


def test_border_points_label_their_segments(airway_data):
    airway_data(
        "J5", {20: "AAA", 30: "BBB"}, {10: 18000, 20: 19000, 30: 20000, 40: 21000}
    )
    result = mea.get_mea_for_route("J5")
    assert _legs(result) == [
        ("U.S. border", "AAA", 18000),
        ("AAA", "BBB", 19000),
        ("BBB", "U.S. border", 20000),
    ]


def test_record_without_mea_adds_no_segment(airway_data):
    airway_data("V2", {10: "AAA", 20: "BBB", 30: "CCC"}, {10: None, 20: 4000})
    result = mea.get_mea_for_route("V2")
    assert _legs(result) == [("BBB", "CCC", 4000)]
