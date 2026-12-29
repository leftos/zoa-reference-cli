"""Tests for reading a typed route into airways, entry fixes and exit fixes."""

import http.client

import pytest

from zoa_ref import cifp, mea, mea_route, waypoints
from zoa_ref.nasr import AirwayData, AirwayFix, AirwayRestriction

REAL_AIRPORT_LOADER = waypoints._load_airport_references

# Each airway's fixes in order, with the MEA of every segment
AIRWAYS = {
    "V5": (["ALFA", "BRAVO", "CHARL"], 3000),
    "V5H": (["KOA", "UPOLU", "MAKEN"], 7600),
    "V481": (["DELTA", "ECHO"], 4000),
    "V481A": (["JOH", "FYU"], 14000),
    "T263": (["NAKPT", "PXN", "SOUTH"], 5000),
    "V87": (["NORTH", "PXN", "SGD"], 9000),
    "J65": (["AAA", "BBB", "CCC"], 18000),
    "J92": (["BBB", "CCC", "DDD"], 19000),
    "J7": (["EEE", "FFF"], 18000),
    "V6": (["SAC", "MID", "SWR"], 11000),
    "V25": (["MZB", "BSR", "SFO"], 6000),
    "V25H": (["HNL", "LNY"], 9000),
    "J32": (["SWR", "FMG"], 18000),
}


def _data(gaps: tuple[tuple[str, int], ...] = ()) -> AirwayData:
    """Build airway data, leaving out the MEA of the (airway, sequence) gaps."""
    fixes, restrictions, sequences = {}, {}, {}
    for airway, (names, value) in AIRWAYS.items():
        numbered = {10 * (i + 1): name for i, name in enumerate(names)}
        fixes[airway] = [
            AirwayFix(name, seq, seq / 100, seq / 100, None)
            for seq, name in numbered.items()
        ]
        restrictions[airway] = {
            seq: AirwayRestriction(
                airway, seq, value, *[None] * 4, False, None, None, None, False, ()
            )
            for seq in numbered
            if (airway, seq) not in gaps
        }
        sequences[airway] = list(numbered)
    return AirwayData(fixes, restrictions, sequences)


@pytest.fixture(autouse=True)
def airports(monkeypatch):
    """Install the airway data and an airport list of T45 and O69."""
    known = dict.fromkeys(["T45", "O69"], (38.0, -122.0))
    monkeypatch.setattr(mea_route, "_load_airport_references", lambda: known)
    monkeypatch.setattr(mea, "load_airway_data", _data)
    return known


@pytest.mark.parametrize(
    ("route", "altitude", "max_mea", "is_safe", "missing"),
    [
        ("KOA V5 MAKEN", 7500, 7600, False, []),
        ("JOH V481 FYU", 13900, 14000, False, []),
        ("V5", 20000, 3000, True, []),
        ("ALFA V5 MAKEN", 20000, 3000, True, []),
        ("SACV6 SWR J32 FMG", 20000, 18000, None, ["SACV6"]),
        ("SACV25 SWR J32 FMG", 20000, 18000, None, ["SACV25"]),
        ("SAC V6 SWR V99999 RNO", 20000, 11000, None, ["V99999"]),
        ("SAC V6 SWR T45 RNO", 20000, 11000, None, ["SWR T45 RNO"]),
        ("T45 DCT SAC V6 SWR", 20000, 11000, True, []),
        ("SAC V6 SWR V999, RNO", 20000, 11000, None, ["SWR V999 RNO"]),
        ("SAC V6 SWR V999-RNO", 20000, 11000, None, ["SWR V999 RNO"]),
        ("SAC V6 SWR/V999 RNO", 20000, 11000, None, ["SWR V999 RNO"]),
        ("SAC V6 SWR V9999 RNO", 20000, 11000, None, ["SWR V9999 RNO"]),
        ("SAC/N0180A090 V6 SWR", 20000, 11000, True, []),
        ("SAC V6 F350 SWR", 20000, 11000, True, []),
        ("SAC V6 SWR M082F350 K0830S1130", 20000, 11000, True, []),
        ("SAC.V6;SWR", 20000, 11000, True, []),
        ("SAC V6 SWR 3730N12000W 37N120W", 20000, 11000, True, []),
        ("SAC V6 SWR X12Y", 20000, 11000, None, ["SWR X12Y"]),
        ("SAC V6 SWR 16R", 20000, 11000, None, ["16R"]),
        ("SAC V6 SWR A450 RNO", 20000, 11000, None, ["SWR A450 RNO"]),
    ],
)
def test_route_reading(route, altitude, max_mea, is_safe, missing):
    result = mea.get_mea_for_route(route, altitude)

    assert (result.max_mea, result.is_safe, result.missing) == (
        max_mea,
        is_safe,
        missing,
    )


@pytest.mark.parametrize(
    ("route", "parts"),
    [
        ("SAC V6 SWR V25, MZB", [("V6", "SAC", "SWR"), ("V25", "SWR", "MZB")]),
        ("KSFO BSR3 BSR V25 MZB", [("V25", "BSR", "MZB")]),
        ("O69 V25 SAC", [("V25", "O69", "SAC")]),
        ("T45 DCT SAC V6 SWR", [("V6", "SAC", "SWR")]),
        ("SAC V6 DCT SFO", [("V6", "SAC", None)]),
        (
            "NAKPT T263 V87 SGD",
            [("T263", "NAKPT", "PXN"), ("V87", "PXN", "SGD")],
        ),
    ],
)
def test_entry_and_exit(route, parts):
    read = mea_route.read_route(route, _data())

    assert [(p.airway, p.entry_fix, p.exit_fix) for p in read] == parts


def test_unnamed_junction_answers_as_the_named_one():
    unnamed = mea.get_mea_for_route("NAKPT T263 V87 SGD", 20000)
    named = mea.get_mea_for_route("NAKPT T263 PXN V87 SGD", 20000)

    assert (unnamed.segments, unnamed.max_mea, unnamed.missing) == (
        named.segments,
        named.max_mea,
        named.missing,
    )
    assert unnamed.unclear_junctions == []


@pytest.mark.parametrize("other", ["J92", "J7"])
def test_unclear_junction_counts_both_airways_whole(other):
    result = mea.get_mea_for_route(f"BBB J65 {other} EEE", 25000)

    assert result.unclear_junctions == [("J65", other), (other, "J65")]
    assert result.max_mea == (19000 if other == "J92" else 18000)
    assert result.missing == []


def test_gaps_of_an_airway_with_an_unclear_junction_give_one_entry(monkeypatch):
    monkeypatch.setattr(mea, "load_airway_data", lambda: _data((("J65", 20),)))

    result = mea.get_mea_for_route("AAA J65 J92 DDD", 25000)

    assert result.missing == [
        "J65 (where it meets J92 is unclear, and parts of J65 have no MEA)"
    ]
    assert result.is_safe is None


def test_without_airport_data_a_code_at_an_end_is_an_airway(airports):
    airports.clear()
    result = mea.get_mea_for_route("T45 DCT SAC V6 SWR", 20000)
    assert result.missing == ["T45"]


def test_without_airway_data_every_designator_is_named(monkeypatch):
    monkeypatch.setattr(mea, "load_airway_data", lambda: AirwayData({}, {}, {}))
    result = mea.get_mea_for_route("SAC V6 SWR V25 MZB", 20000)
    assert result.missing == ["SAC V6 SWR", "SWR V25 MZB"]


@pytest.mark.parametrize(
    "error", [ConnectionResetError("reset"), http.client.IncompleteRead(b"")]
)
def test_dropped_cifp_download_still_answers(monkeypatch, tmp_path, capsys, error):
    def drop(*args, **kwargs):
        raise error

    monkeypatch.setattr(cifp, "get_cifp_cache_path", lambda: tmp_path / "absent")
    monkeypatch.setattr(cifp.urllib.request, "urlopen", drop)
    monkeypatch.setattr(mea_route, "_load_airport_references", REAL_AIRPORT_LOADER)
    waypoints._read_airport_references.cache_clear()

    result = mea.get_mea_for_route("T45 DCT SAC V6 SWR", 20000)

    assert result.max_mea == 11000
    assert "Failed to download CIFP" in capsys.readouterr().out
    waypoints._read_airport_references.cache_clear()


@pytest.mark.parametrize(
    ("route", "airway", "max_mea", "read_as"),
    [
        ("V25", "V25", 6000, [("V25", "V25", ("V25H",))]),
        ("KSFO V25 KSAN", "V25", 6000, [("V25", "V25", ("V25H",))]),
        ("PHNL V5 PHKO", "V5H", 7600, [("V5", "V5H", ("V5",))]),
        ("PANC V481 PAFA", "V481A", 14000, [("V481", "V481A", ("V481",))]),
        ("KOA V5 MAKEN", "V5H", 7600, []),
    ],
)
def test_key_when_the_fixes_may_not_decide(route, airway, max_mea, read_as):
    result = mea.get_mea_for_route(route)

    assert {segment.airway for segment in result.segments} == {airway}
    assert (result.max_mea, result.read_as, result.missing) == (max_mea, read_as, [])


def test_fixes_on_neither_key_are_both_reported_off_the_airway():
    result = mea.get_mea_for_route("KSFO V25 KSAN")

    assert len(result.segments) == 2
    assert result.off_airway == [("KSFO", "V25"), ("KSAN", "V25")]


def test_two_suffixed_keys_and_no_exact_one_stay_missing(monkeypatch):
    data = _data()
    for table in (data.airways, data.restrictions, data.sequences):
        table["V9A"], table["V9H"] = table["V5"], table["V5H"]
    monkeypatch.setattr(mea, "load_airway_data", lambda: data)

    assert mea.get_mea_for_route("V9").missing == ["V9 (V9A or V9H?)"]


@pytest.mark.parametrize("name", ["CNDEL5", "BSR3", "SNTNA2", "OAK6", "SCOLA1"])
def test_procedure_names_are_skipped(name):
    result = mea.get_mea_for_route(f"{name} SAC V6 SWR", 20000)
    assert (result.is_safe, result.missing) == (True, [])


def test_fix_radial_distance_point_is_a_fix_off_the_airway():
    result = mea.get_mea_for_route("SAC090025 V6 SWR", 20000)

    assert result.off_airway == [("SAC090025", "V6")]
    assert result.max_mea == 11000
