"""Tests for attaching MEAs to airway segments.

A NASR AWY1 record belongs to the segment that starts at its point.
"""

import pytest

from zoa_ref import mea, nasr
from zoa_ref.nasr import AirwayData, AirwayFix, AirwayRestriction

V334_FIXES = ["SJC", "SUNOL", "ALTAM", "OAKEY", "VISTO", "SAC"]
V334_MEAS = [5000, 5000, 5000, 2500, 2500, 2500]


V1_FIXES = {160: "INLET", 170: "PLANN", 180: "CRE", 190: "ASHES"}
# (MEA north-eastbound, MEA south-westbound) by sequence number
V1_MEAS = {160: (2100, 5000), 170: (2100, 5000), 180: (5000, 2000)}


def _fixes(points: dict[int, str]) -> list[AirwayFix]:
    """Place the points on a line running north-east in sequence order."""
    return [AirwayFix(name, seq, seq / 100, seq / 100) for seq, name in points.items()]


def _restrictions(
    airway: str, meas: dict[int, int | None]
) -> dict[int, AirwayRestriction]:
    return {
        seq: AirwayRestriction(airway, seq, value, None, None, None, None)
        for seq, value in meas.items()
    }


@pytest.fixture
def airway_data(monkeypatch):
    """Install one airway, given as point names and MEAs by sequence number."""

    def install(airway: str, points: dict[int, str], meas: dict[int, int | None]):
        data = AirwayData(
            airways={airway: _fixes(points)},
            restrictions={airway: _restrictions(airway, meas)},
            sequences={airway: sorted(points.keys() | meas.keys())},
        )
        monkeypatch.setattr(mea, "load_airway_data", lambda: data)
        return data

    return install


@pytest.fixture
def v334(airway_data):
    seqs = range(10, 70, 10)
    airway_data("V334", dict(zip(seqs, V334_FIXES)), dict(zip(seqs, V334_MEAS)))


@pytest.fixture
def two_way(airway_data):
    """Install V1, whose records carry one MEA per direction of flight."""

    def install(reversed_records: tuple[int, ...] = ()):
        data = airway_data("V1", V1_FIXES, dict.fromkeys(V1_MEAS))
        records = {}
        for seq, (northeast, southwest) in V1_MEAS.items():
            first, second = (northeast, "NE"), (southwest, "SW")
            if seq in reversed_records:
                first, second = second, first
            records[seq] = AirwayRestriction(
                "V1", seq, first[0], second[0], None, first[1], second[1]
            )
        data.restrictions["V1"] = records

    return install


@pytest.fixture
def v1(two_way):
    two_way()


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
    assert _legs(result) == [("SAC", "VISTO", 2500), ("VISTO", "OAKEY", 2500)]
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


def test_two_way_with_sequence_order(v1):
    result = mea.get_mea_for_route("INLET V1 ASHES")
    assert _legs(result) == [
        ("INLET", "PLANN", 2100),
        ("PLANN", "CRE", 2100),
        ("CRE", "ASHES", 5000),
    ]
    assert result.max_mea == 5000


def test_two_way_against_sequence_order(v1):
    result = mea.get_mea_for_route("ASHES V1 INLET")
    assert _legs(result) == [
        ("ASHES", "CRE", 2000),
        ("CRE", "PLANN", 5000),
        ("PLANN", "INLET", 5000),
    ]
    assert result.max_mea == 5000


@pytest.mark.parametrize(
    ("route", "max_mea"), [("INLET V1 CRE", 2100), ("CRE V1 INLET", 5000)]
)
def test_two_way_maximum_depends_on_direction(v1, route, max_mea):
    assert mea.get_mea_for_route(route).max_mea == max_mea


def test_two_way_altitude_below_direction_mea_is_not_safe(v1):
    result = mea.get_mea_for_route("CRE V1 INLET", altitude=3000)
    assert result.is_safe is False


def test_two_way_whole_airway_lists_both_directions(v1):
    result = mea.get_mea_for_route("V1")
    assert _legs(result) == [
        ("INLET", "PLANN", 2100),
        ("PLANN", "INLET", 5000),
        ("PLANN", "CRE", 2100),
        ("CRE", "PLANN", 5000),
        ("CRE", "ASHES", 5000),
        ("ASHES", "CRE", 2000),
    ]
    assert result.max_mea == 5000


@pytest.mark.parametrize(
    ("route", "meas"),
    [("INLET V1 CRE", [2100, 2100]), ("CRE V1 INLET", [5000, 5000])],
)
def test_two_way_first_direction_against_sequence(two_way, route, meas):
    two_way(reversed_records=(160,))
    assert [s.mea for s in mea.get_mea_for_route(route).segments] == meas


@pytest.mark.parametrize("route", ["ALTAM V334 OAKEY", "OAKEY V334 ALTAM"])
def test_single_mea_applies_both_ways(v334, route):
    assert mea.get_mea_for_route(route).max_mea == 5000


def test_border_point_without_values_ends_the_segment(airway_data):
    data = airway_data("V3", {10: "AAA", 20: "BBB", 40: "DDD"}, {10: 3000, 20: 4000})
    data.sequences["V3"] = [10, 20, 30, 40]
    result = mea.get_mea_for_route("V3")
    assert _legs(result) == [("AAA", "BBB", 3000), ("BBB", "U.S. border", 4000)]


def _awy1(airway: str, seq: int, altitude: int) -> str:
    """Build a fixed-width AWY1 record carrying one MEA."""
    head = f"AWY1{airway:<6}{seq:>5}"
    return f"{head:<74}{altitude:05d}".ljust(110)


def _awy2(airway: str, seq: int, name: str) -> str:
    """Build a fixed-width AWY2 record for a fix."""
    head = f"AWY2{airway:<6}{seq:>5}"
    return f"{head:<64}37-00-00.000N 122-00-00.000W *{name}*".ljust(130)


def _write_awy(folder, airways: dict[str, tuple[int, int, int]], meas: list[int]):
    """Write AWY.txt for airways given as the sequence numbers of three points."""
    folder.mkdir()
    lines = []
    for airway, seqs in airways.items():
        lines += [_awy1(airway, seq, value) for seq, value in zip(seqs, meas)]
        lines += [
            _awy2(airway, seq, name) for seq, name in zip(seqs, ["AAA", "BBB", "CCC"])
        ]
    (folder / "AWY.txt").write_text("\n".join(lines) + "\n", encoding="latin-1")


@pytest.fixture
def nasr_folder(monkeypatch):
    """Point the NASR download at a folder the test chooses, with empty caches."""
    current = {}
    monkeypatch.setattr(
        nasr, "ensure_nasr_data", lambda *args, **kwargs: current["path"]
    )
    nasr.clear_nasr_cache()
    yield current
    nasr.clear_nasr_cache()


def test_lookup_after_cycle_change_uses_one_file(nasr_folder, tmp_path):
    _write_awy(tmp_path / "old", {"V1": (10, 20, 30), "V2": (10, 20, 30)}, [2000, 2500])
    _write_awy(tmp_path / "new", {"V1": (15, 25, 35)}, [7500, 2500])
    nasr_folder["path"] = tmp_path / "old"
    mea.get_mea_for_route("AAA")
    nasr_folder["path"] = tmp_path / "new"

    old_legs = [("AAA", "BBB", 2000), ("BBB", "CCC", 2500)]
    assert _legs(mea.get_mea_for_route("V1")) == old_legs
    assert _legs(mea.get_mea_for_route("V2")) == old_legs

    nasr.clear_nasr_cache()
    assert _legs(mea.get_mea_for_route("V1")) == [
        ("AAA", "BBB", 7500),
        ("BBB", "CCC", 2500),
    ]


def test_unreadable_awy_file_gives_no_data(nasr_folder, tmp_path, caplog):
    awy_file = tmp_path / "AWY.txt"
    awy_file.mkdir()  # opening a directory raises OSError
    nasr_folder["path"] = tmp_path

    assert nasr.load_airways() == {}
    assert nasr.load_airway_restrictions() == {}
    assert nasr.load_airway_sequences() == {}
    assert str(awy_file) in caplog.text
