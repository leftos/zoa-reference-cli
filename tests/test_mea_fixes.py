"""Tests for the altitudes at a fix and the extra altitudes along a segment.

The test airway V1 runs due north in sequence order, so an altitude for
northbound flight applies with the sequence and a southbound one against it.
"""

import pytest

from zoa_ref import mea, mea_fixes, mea_route
from zoa_ref.mea_fixes import Reception
from zoa_ref.nasr import (
    AirwayData,
    AirwayFix,
    AirwayRestriction,
    Crossing,
    DirectedAltitude,
)

NAMES = ["AAA", "BBB", "CCC", "DDD", "EEE"]
WHOLE = "V1"
NORTH = "AAA V1 EEE"
SOUTH = "EEE V1 AAA"


def _record(sequence: int) -> AirwayRestriction:
    return AirwayRestriction(
        airway="V1",
        sequence=sequence,
        mea=5000,
        mea_opposite=None,
        moca=None,
        mea_direction=None,
        mea_opposite_direction=None,
        is_gnss=False,
        gnss_beside=None,
        dme=None,
        maa=None,
        signal_gap=False,
        crossings=(),
    )


@pytest.fixture
def v1(monkeypatch) -> AirwayData:
    """Install V1, whose points AAA to EEE have the sequence numbers 10 to 50."""
    sequences = [10 * (i + 1) for i in range(len(NAMES))]
    data = AirwayData(
        airways={
            "V1": [
                AirwayFix(name, seq, 30 + seq / 100, -120, None)
                for name, seq in zip(NAMES, sequences)
            ]
        },
        restrictions={"V1": {seq: _record(seq) for seq in sequences[:-1]}},
        sequences={"V1": sequences},
    )
    monkeypatch.setattr(mea, "load_airway_data", lambda: data)
    monkeypatch.setattr(mea_route, "_load_airport_references", dict)
    return data


def _cross(data: AirwayData, sequence: int, *crossings: Crossing) -> None:
    data.restrictions["V1"][sequence].crossings = crossings


def _list_twice(data: AirwayData) -> None:
    """Give every leg one MEA per direction, so a whole airway lists it twice."""
    for record in data.restrictions["V1"].values():
        record.mea_direction, record.mea_opposite_direction = "N", "S"
        record.mea_opposite = 6000


def _crossings(route: str) -> list[tuple[str, str, Crossing]]:
    return [
        (segment.segment_start, segment.segment_end, crossing)
        for segment in mea.get_mea_for_route(route).segments
        for crossing in segment.crossings
    ]


def _receptions(route: str) -> list[tuple[str, str, Reception]]:
    return [
        (segment.segment_start, segment.segment_end, reception)
        for segment in mea.get_mea_for_route(route).segments
        for reception in segment.receptions
    ]


def test_crossing_at_the_end_of_its_leg_shows_only_with_the_sequence(v1):
    crossing = Crossing(9800, "N", "BBB")
    _cross(v1, 10, crossing)

    assert _crossings(NORTH) == [("AAA", "BBB", crossing)]
    assert _crossings(SOUTH) == []


def test_crossing_three_points_past_its_record_is_on_the_leg_arriving(v1):
    crossing = Crossing(9800, "N", "DDD")
    _cross(v1, 10, crossing)

    assert _crossings(NORTH) == [("CCC", "DDD", crossing)]


def test_crossing_against_the_sequence_shows_only_on_the_reversed_route(v1):
    crossing = Crossing(9800, "S", "CCC")
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == []
    assert _crossings(SOUTH) == [("DDD", "CCC", crossing)]


def test_crossing_at_the_entry_is_on_the_first_leg(v1):
    north, south = Crossing(9800, "N", "BBB"), Crossing(9900, "S", "DDD")
    _cross(v1, 10, north, south)

    assert _crossings("BBB V1 DDD") == [("BBB", "CCC", north)]
    assert _crossings("DDD V1 BBB") == [("DDD", "CCC", south)]


def test_crossing_at_the_exit_is_on_the_last_leg(v1):
    north, south = Crossing(9800, "N", "DDD"), Crossing(9900, "S", "BBB")
    _cross(v1, 10, north, south)

    assert _crossings("BBB V1 DDD") == [("CCC", "DDD", north)]
    assert _crossings("DDD V1 BBB") == [("CCC", "BBB", south)]


def test_crossing_beyond_the_exit_is_nowhere(v1):
    _cross(v1, 10, Crossing(9800, "N", "CCC"))

    result = mea.get_mea_for_route("AAA V1 BBB", altitude=5000)

    assert _crossings("AAA V1 BBB") == []
    assert (result.loose_notes, result.crossings_above) == ([], [])


def test_crossing_moves_to_the_other_leg_when_its_home_has_no_mea(v1):
    crossing = Crossing(9800, "N", "BBB")
    _cross(v1, 10, crossing)
    v1.restrictions["V1"][10].mea = None

    assert _crossings(NORTH) == [("BBB", "CCC", crossing)]
    assert mea.get_mea_for_route(NORTH).loose_notes == []


@pytest.mark.parametrize("route", [NORTH, WHOLE])
def test_notes_are_loose_when_no_leg_at_the_fix_has_an_mea(v1, route):
    crossing = Crossing(9800, "N", "BBB")
    _cross(v1, 10, crossing)
    v1.airways["V1"][1].mra = 8000
    v1.restrictions["V1"][10].mea = None
    del v1.restrictions["V1"][20]

    result = mea.get_mea_for_route(route, altitude=9000)

    assert _crossings(route) == []
    assert result.loose_notes == [("V1", crossing), ("V1", Reception(8000, "BBB"))]
    assert result.crossings_above == [crossing]


def test_crossing_at_a_sharp_bend_shows_both_ways(v1):
    """Northbound is with the leg arriving at CCC but against the one leaving."""
    v1.airways["V1"][3].latitude = 30.2
    v1.airways["V1"][3].longitude = -119.95
    crossing = Crossing(9800, "N", "CCC")
    _cross(v1, 20, crossing)

    assert _crossings("AAA V1 DDD") == [("BBB", "CCC", crossing)]
    assert _crossings("DDD V1 AAA") == [("DDD", "CCC", crossing)]


@pytest.mark.parametrize(
    ("arriving", "leaving", "shown_north", "shown_south"),
    [
        pytest.param(74, 74, True, False, id="74-74-with"),
        pytest.param(75, 75, True, True, id="75-75-both"),
        pytest.param(90, 90, True, True, id="90-90-both"),
        pytest.param(91, 99, True, True, id="91-99-both"),
        pytest.param(105, 105, True, True, id="105-105-both"),
        pytest.param(106, 106, False, True, id="106-106-against"),
        pytest.param(81, 14, True, False, id="81-14-with"),
        pytest.param(14, 91, True, False, id="14-91-with"),
        pytest.param(91, 170, False, True, id="91-170-against"),
        pytest.param(None, 91, True, True, id="none-91-both"),
        pytest.param(None, 60, True, False, id="none-60-with"),
        pytest.param(60, 120, True, True, id="60-120-both"),
    ],
)
def test_crossing_ways_by_the_angle_of_each_leg(
    v1, monkeypatch, arriving, leaving, shown_north, shown_south
):
    """The bearings are given, since coordinates can't make an angle exactly 75."""
    bearings = {("BBB", "CCC"): arriving, ("CCC", "DDD"): leaving}
    monkeypatch.setattr(
        mea_fixes,
        "bearing_between",
        lambda origin, target: bearings[origin.identifier, target.identifier],
    )
    crossing = Crossing(9800, "N", "CCC")
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == [("BBB", "CCC", crossing)] * shown_north
    assert _crossings(SOUTH) == [("DDD", "CCC", crossing)] * shown_south


@pytest.mark.parametrize("direction", [None, "X"])
def test_crossing_without_a_known_direction_shows_both_ways(v1, direction):
    crossing = Crossing(9800, direction, "CCC")
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == [("BBB", "CCC", crossing)]
    assert _crossings(SOUTH) == [("DDD", "CCC", crossing)]


def test_crossing_between_points_without_coordinates_shows_both_ways(v1):
    v1.airways["V1"] = [f for f in v1.airways["V1"] if f.sequence not in (20, 40)]
    crossing = Crossing(9800, "N", "CCC")
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == [("U.S. border", "CCC", crossing)]
    assert _crossings(SOUTH) == [("U.S. border", "CCC", crossing)]


def test_whole_airway_shows_each_crossing_once(v1):
    north, south = Crossing(9800, "N", "CCC"), Crossing(7000, "S", "CCC")
    either = Crossing(8000, None, "BBB")
    _cross(v1, 10, north, south, either)

    assert _crossings(WHOLE) == [
        ("AAA", "BBB", either),
        ("BBB", "CCC", north),
        ("CCC", "DDD", south),
    ]


def test_whole_airway_listed_twice_shows_each_crossing_once(v1):
    north, south = Crossing(9800, "N", "CCC"), Crossing(7000, "S", "CCC")
    either = Crossing(8000, None, "BBB")
    _cross(v1, 10, north, south, either)
    _list_twice(v1)

    assert _crossings(WHOLE) == [
        ("AAA", "BBB", either),
        ("BBB", "CCC", north),
        ("DDD", "CCC", south),
    ]


@pytest.mark.parametrize(
    ("index", "route", "leg"),
    [
        (1, "BBB V1 DDD", ("BBB", "CCC")),
        (2, "BBB V1 DDD", ("BBB", "CCC")),
        (3, "BBB V1 DDD", ("CCC", "DDD")),
        (3, "DDD V1 BBB", ("DDD", "CCC")),
        (2, "DDD V1 BBB", ("DDD", "CCC")),
        (1, "DDD V1 BBB", ("CCC", "BBB")),
        (0, WHOLE, ("AAA", "BBB")),
        (2, WHOLE, ("BBB", "CCC")),
        (4, WHOLE, ("DDD", "EEE")),
    ],
)
def test_reception_altitude_is_on_the_leg_arriving(v1, index, route, leg):
    v1.airways["V1"][index].mra = 8000

    assert _receptions(route) == [(*leg, Reception(8000, NAMES[index]))]


def test_reception_altitude_shows_once_on_an_airway_listed_twice(v1):
    v1.airways["V1"][2].mra = 8000
    _list_twice(v1)

    assert _receptions(WHOLE) == [("BBB", "CCC", Reception(8000, "CCC"))]


def test_reception_altitude_outside_the_part_flown_is_nowhere(v1):
    v1.airways["V1"][3].mra = 8000

    assert _receptions("AAA V1 CCC") == []
    assert mea.get_mea_for_route("AAA V1 CCC").loose_notes == []


def test_crossing_without_a_fix_stays_on_every_entry_of_its_own_leg(v1):
    crossing = Crossing(3800, "N", None)
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == [("BBB", "CCC", crossing)]
    assert _crossings(SOUTH) == [("CCC", "BBB", crossing)]
    assert _crossings("CCC V1 EEE") == []

    _list_twice(v1)
    assert _crossings(WHOLE) == [("BBB", "CCC", crossing), ("CCC", "BBB", crossing)]


def test_crossing_at_a_fix_not_on_the_airway_stays_on_its_own_leg(v1):
    crossing = Crossing(3800, "N", "ZZZ")
    _cross(v1, 20, crossing)

    assert _crossings(NORTH) == [("BBB", "CCC", crossing)]


def test_two_values_at_one_fix_both_show_and_a_repeat_shows_once(v1):
    low, high = Crossing(7000, "N", "CCC"), Crossing(9800, "N", "CCC")
    _cross(v1, 10, low)
    _cross(v1, 20, high, low)

    assert _crossings(NORTH) == [("BBB", "CCC", low), ("BBB", "CCC", high)]
    assert mea.get_mea_for_route(NORTH, 6000).crossings_above == [low, high]


def test_altitude_above_the_meas_but_below_a_crossing_is_safe(v1):
    crossing = Crossing(9800, "N", "BBB")
    _cross(v1, 10, crossing)

    result = mea.get_mea_for_route(NORTH, altitude=9799)

    assert result.is_safe is True
    assert result.segments == []
    assert result.crossings_above == [crossing]


@pytest.mark.parametrize(
    ("route", "altitude"), [(NORTH, 9800), (NORTH, None), (SOUTH, 6000)]
)
def test_no_crossing_is_above(v1, route, altitude):
    _cross(v1, 10, Crossing(9800, "N", "BBB"))

    assert mea.get_mea_for_route(route, altitude).crossings_above == []


@pytest.mark.parametrize(
    ("route", "order"), [(NORTH, ["BBB", "DDD"]), (SOUTH, ["DDD", "BBB"])]
)
def test_crossings_above_are_in_route_order(v1, route, order):
    _cross(v1, 10, Crossing(9000, None, "DDD"))
    _cross(v1, 20, Crossing(8000, None, "DDD"))
    v1.restrictions["V1"][10].crossings += (Crossing(9500, None, "BBB"),)

    above = mea.get_mea_for_route(route, altitude=8500).crossings_above

    assert [crossing.fix for crossing in above] == order


@pytest.mark.parametrize(
    ("printed", "shown"), [(17500, None), (45000, None), (10000, 10000), (None, None)]
)
def test_only_an_unusual_maa_is_on_the_segment(v1, printed, shown):
    v1.restrictions["V1"][10].maa = printed

    assert mea.get_mea_for_route("AAA V1 BBB").segments[0].maa == shown


@pytest.mark.parametrize(
    ("route", "gnss", "dme"),
    [("AAA V1 BBB", 4000, 9000), ("BBB V1 AAA", 4500, 8000)],
)
def test_extra_meas_follow_the_direction_flown(v1, route, gnss, dme):
    record = v1.restrictions["V1"][10]
    record.gnss_beside = DirectedAltitude(4000, "N", 4500, "S")
    record.dme = DirectedAltitude(8000, "S", 9000, "N")

    segment = mea.get_mea_for_route(route).segments[0]

    assert (segment.mea, segment.gnss_beside, segment.dme) == (5000, gnss, dme)


def test_segment_without_extra_altitudes(v1):
    segment = mea.get_mea_for_route("AAA V1 BBB").segments[0]

    assert (segment.gnss_beside, segment.dme, segment.maa) == (None, None, None)
    assert segment.signal_gap is False


def test_signal_gap_is_on_its_segment_only(v1):
    v1.restrictions["V1"][20].signal_gap = True

    gaps = [segment.signal_gap for segment in mea.get_mea_for_route(NORTH).segments]

    assert gaps == [False, True, False, False]
