"""Tests for attaching MEAs to airway segments.

A NASR AWY1 record belongs to the segment that starts at its point.
"""

import pytest

from zoa_ref import mea, mea_route, nasr
from zoa_ref.nasr import AirwayData, AirwayFix, AirwayRestriction

V334_FIXES = ["SJC", "SUNOL", "ALTAM", "OAKEY", "VISTO", "SAC"]
V334_MEAS = [5000, 5000, 5000, 2500, 2500, 2500]


V1_FIXES = {160: "INLET", 170: "PLANN", 180: "CRE", 190: "ASHES"}
# (MEA north-eastbound, MEA south-westbound) by sequence number
V1_MEAS = {160: (2100, 5000), 170: (2100, 5000), 180: (5000, 2000)}


def _fixes(points: dict[int, str]) -> list[AirwayFix]:
    """Place the points on a line running north-east in sequence order."""
    return [
        AirwayFix(name, seq, seq / 100, seq / 100, None) for seq, name in points.items()
    ]


# No GNSS MEA beside, DME MEA, MAA, signal gap or crossing
NO_EXTRAS = (None, None, None, False, ())


def _restrictions(
    airway: str, meas: dict[int, int | None]
) -> dict[int, AirwayRestriction]:
    return {
        seq: AirwayRestriction(
            airway, seq, value, None, None, None, None, False, *NO_EXTRAS
        )
        for seq, value in meas.items()
    }


@pytest.fixture(autouse=True)
def airports(monkeypatch):
    """Stand in for the CIFP airport list; a test adds the airports it needs."""
    known: dict[str, tuple[float, float]] = {}
    monkeypatch.setattr(mea_route, "_load_airport_references", lambda: known)
    return known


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
                "V1",
                seq,
                first[0],
                second[0],
                None,
                first[1],
                second[1],
                False,
                *NO_EXTRAS,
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


def _gnss(airway: str, seq: int, altitude: int) -> AirwayRestriction:
    return AirwayRestriction(
        airway, seq, altitude, None, None, None, None, True, *NO_EXTRAS
    )


def test_gnss_segments_are_marked(airway_data):
    data = airway_data("T257", {10: "RZS", 20: "MQO", 30: "CALIS", 40: "DDD"}, {})
    meas = {10: 6300, 20: 7300, 30: 4100}
    data.restrictions["T257"] = {
        seq: _gnss("T257", seq, value) for seq, value in meas.items()
    }

    result = mea.get_mea_for_route("RZS T257 CALIS")

    assert _legs(result) == [("RZS", "MQO", 6300), ("MQO", "CALIS", 7300)]
    assert [s.is_gnss for s in result.segments] == [True, True]
    assert result.max_mea == 7300


@pytest.mark.parametrize(
    ("route", "altitude"), [("AAA V1 BBB", 3500), ("BBB V1 AAA", 3000)]
)
def test_two_way_gnss_mea_follows_the_direction_flown(airway_data, route, altitude):
    data = airway_data("V1", {30: "AAA", 40: "BBB"}, {})
    data.restrictions["V1"] = {
        30: AirwayRestriction("V1", 30, 3000, 3500, None, "SW", "NE", True, *NO_EXTRAS)
    }

    assert mea.get_mea_for_route(route).max_mea == altitude


@pytest.fixture
def v6_and_v2(airway_data):
    """Install V6 (complete), V2 (BBB-CCC has no MEA) and V7 (no MEA at all)."""
    data = airway_data("V6", {10: "SAC", 20: "MID", 30: "SWR"}, {10: 11200, 20: 5000})
    points = {10: "AAA", 20: "BBB", 30: "CCC", 40: "DDD"}
    for airway, meas in (
        ("V2", {10: 3000, 20: None, 30: 4000}),
        ("V7", {10: None, 20: None, 30: None}),
    ):
        data.airways[airway] = _fixes(points)
        data.restrictions[airway] = _restrictions(airway, meas)
        data.sequences[airway] = sorted(points)


@pytest.mark.parametrize(
    ("route", "altitude", "is_safe", "missing"),
    [
        ("SAC V6 SWR V999 RNO", 20000, None, ["SWR V999 RNO"]),
        ("SAC V6 SWR V999 RNO", 5000, False, ["SWR V999 RNO"]),
        ("SAC V6 SWR", 20000, True, []),
        ("SAC V6 SWR DCT RNO", 20000, True, []),
        ("V999", 20000, None, ["V999"]),
        ("SWR V999", None, None, ["SWR V999"]),
        ("V999 RNO", None, None, ["V999 RNO"]),
        ("AAA V7 DDD", 20000, None, ["AAA V7 DDD"]),
        ("AAA V2 DDD", 20000, None, ["V2 BBB-CCC"]),
        ("DDD V2 AAA", 20000, None, ["V2 CCC-BBB"]),
        ("BBB V2 CCC", 20000, None, ["BBB V2 CCC"]),
        ("CCC V2 DDD", 20000, True, []),
        ("V2", 20000, None, ["V2 BBB-CCC"]),
        ("SAC V6 SWR", None, None, []),
        ("AAA V2 DDD V999 RNO", None, None, ["V2 BBB-CCC", "DDD V999 RNO"]),
    ],
)
def test_parts_without_an_mea_are_named_and_never_safe(
    v6_and_v2, route, altitude, is_safe, missing
):
    result = mea.get_mea_for_route(route, altitude)

    assert result.missing == missing
    assert result.is_safe is is_safe


def test_maximum_covers_the_known_meas_when_something_is_missing(v6_and_v2):
    result = mea.get_mea_for_route("SAC V6 SWR V999 RNO", altitude=5000)
    assert result.max_mea == 11200
    assert _legs(result) == [("SAC", "MID", 11200)]


def test_no_airway_data_names_every_airway(monkeypatch):
    monkeypatch.setattr(mea, "load_airway_data", lambda: AirwayData({}, {}, {}))
    result = mea.get_mea_for_route("SAC V6 SWR", altitude=20000)
    assert (result.max_mea, result.is_safe) == (None, None)
    assert result.missing == ["SAC V6 SWR"]


def _add_airway(data: AirwayData, airway: str, points: dict[int, str]) -> None:
    """Add an airway with an MEA of 8,000 ft on every segment."""
    data.airways[airway] = _fixes(points)
    data.restrictions[airway] = _restrictions(airway, dict.fromkeys(points, 8000))
    data.sequences[airway] = sorted(points)


def test_unknown_oceanic_route_after_a_known_airway_is_incomplete(v6_and_v2):
    result = mea.get_mea_for_route("SAC V6 SWR R464 BITTA", altitude=20000)
    assert result.is_safe is None
    assert result.missing == ["SWR R464 BITTA"]
    assert result.off_airway == []


@pytest.mark.parametrize(
    "token", ["V334A", "V334", "Q1", "T257", "A450", "B200", "R464", "M200"]
)
def test_airway_designators_are_named_when_the_data_lacks_them(monkeypatch, token):
    monkeypatch.setattr(mea, "load_airway_data", lambda: AirwayData({}, {}, {}))
    assert mea.get_mea_for_route(token).missing == [token]


@pytest.mark.parametrize("token", ["E16", "O69", "L35", "C83"])
def test_california_airports_are_not_airways(monkeypatch, airports, token):
    airports[token] = (37.0, -122.0)
    monkeypatch.setattr(mea, "load_airway_data", lambda: AirwayData({}, {}, {}))
    assert mea.get_mea_for_route(token).missing == []


def test_suffix_only_designator_is_read_with_its_full_key(v6_and_v2):
    data = mea.load_airway_data()
    _add_airway(data, "G8A", {10: "SWR", 20: "CDB"})
    data.restrictions["G8A"] = _restrictions("G8A", {10: 30000})

    result = mea.get_mea_for_route("SAC V6 SWR G8 CDB", altitude=20000)

    assert result.is_safe is False
    assert result.max_mea == 30000
    assert [s.airway for s in result.segments] == ["G8A"]
    assert result.off_airway == []


@pytest.mark.parametrize(
    ("route", "is_safe", "missing"),
    [
        ("SAC V6 SWR Y280 REMIS", None, ["SWR Y280 REMIS"]),
        ("T25 DCT SAC V6 SWR", True, []),
        ("O69 DCT SAC V6 SWR", True, []),
        ("T42 DCT SAC V6 SWR", None, ["T42"]),
        ("SAC V6 SWR UL607 REMIS", None, ["SWR UL607 REMIS"]),
    ],
)
def test_route_token_reading(v6_and_v2, airports, route, is_safe, missing):
    airports.update(dict.fromkeys(["T25", "O69"], (37.0, -122.0)))

    result = mea.get_mea_for_route(route, altitude=20000)

    assert (result.is_safe, result.missing) == (is_safe, missing)


def test_without_airport_data_an_airport_code_is_named(v6_and_v2):
    result = mea.get_mea_for_route("T25 DCT SAC V6 SWR", altitude=20000)
    assert (result.is_safe, result.missing) == (None, ["T25"])


def test_text_after_a_slash_is_ignored(v6_and_v2):
    plain = mea.get_mea_for_route("SAC V6 SWR", altitude=8000)
    suffixed = mea.get_mea_for_route("SAC/N0180A090 V6 SWR/F080", altitude=8000)

    assert _legs(suffixed) == _legs(plain)
    assert (suffixed.is_safe, suffixed.off_airway) == (False, [])


@pytest.mark.parametrize(
    ("route", "is_safe", "missing"),
    [
        (
            "KSFO V2 DDD",
            None,
            ["V2 (KSFO is not on it, and parts of V2 have no MEA)"],
        ),
        (
            "KSFO V2 KRNO",
            None,
            ["V2 (KSFO and KRNO are not on it, and parts of V2 have no MEA)"],
        ),
        ("KSFO V7 SWR", None, ["KSFO V7 SWR"]),
        ("KSFO V6 SWR", True, []),
    ],
)
def test_airway_counted_whole_for_a_stray_fix(v6_and_v2, route, is_safe, missing):
    result = mea.get_mea_for_route(route, altitude=20000)

    assert (result.is_safe, result.missing) == (is_safe, missing)


def test_airway_asked_for_alone_names_every_gap(airway_data):
    points = {10: "AAA", 20: "BBB", 30: "CCC", 40: "DDD", 50: "EEE"}
    airway_data("V1", points, {10: None, 20: 4000, 30: None, 40: 5000})

    result = mea.get_mea_for_route("V1", altitude=20000)

    assert result.missing == ["V1 AAA-BBB", "V1 CCC-DDD"]


def test_gnss_airways_are_listed_even_when_all_meas_are_met(airway_data):
    data = airway_data("V3", {10: "EYW", 20: "BIPIN"}, {})
    data.restrictions["V3"] = {10: _gnss("V3", 10, 15000)}

    result = mea.get_mea_for_route("EYW V3 BIPIN", altitude=16000)

    assert result.is_safe is True
    assert result.segments == []
    assert result.gnss_airways == ["V3"]


def test_conventional_airway_is_not_listed_as_gnss(v6_and_v2):
    assert mea.get_mea_for_route("SAC V6 SWR", altitude=20000).gnss_airways == []


@pytest.mark.parametrize("airway", ["V334A", "G10A", "R99A", "TK502"])
def test_designator_in_the_data_is_an_airway(v6_and_v2, airway):
    _add_airway(mea.load_airway_data(), airway, {10: "AAA", 20: "BBB"})

    result = mea.get_mea_for_route(airway)

    assert _legs(result) == [("AAA", "BBB", 8000)]
    assert result.missing == []


def test_airway_from_the_data_is_not_read_as_an_entry_fix(v6_and_v2):
    _add_airway(mea.load_airway_data(), "G10A", {10: "SWR", 20: "BBB"})

    result = mea.get_mea_for_route("SAC V6 SWR G10A BBB", altitude=20000)

    assert result.is_safe is True
    assert result.off_airway == []


@pytest.mark.parametrize(
    ("route", "off_airway"),
    [
        ("O69 V6 SWR", [("O69", "V6")]),
        ("SAC V6 RNO", [("RNO", "V6")]),
        ("KSFO V6 KRNO", [("KSFO", "V6"), ("KRNO", "V6")]),
        ("RNO V6 RNO V6 RNO", [("RNO", "V6")]),
        ("V6 SWR", []),
        ("SAC V6 SWR", []),
        ("SAC V999 SWR", []),
    ],
)
def test_fix_off_the_airway_is_reported(v6_and_v2, airports, route, off_airway):
    airports["O69"] = (38.0, -122.0)
    assert mea.get_mea_for_route(route).off_airway == off_airway


def test_fix_off_the_airway_counts_the_whole_airway(v6_and_v2, airports):
    airports["O69"] = (38.0, -122.0)
    result = mea.get_mea_for_route("O69 V6 SWR")
    assert result.max_mea == 11200
    assert _legs(result) == [("SAC", "MID", 11200), ("MID", "SWR", 5000)]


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

    assert nasr.load_airway_data() == AirwayData({}, {}, {})
    assert str(awy_file) in caplog.text
