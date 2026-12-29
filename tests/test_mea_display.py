"""Tests for what ``zoa mea`` prints."""

import pytest

from zoa_ref.display import display_mea
from zoa_ref.mea import MeaResult, MeaSegment


def _result(
    segments: list[MeaSegment],
    altitude: int | None = None,
    is_safe: bool | None = None,
    missing: tuple[str, ...] = (),
    off_airway: tuple[tuple[str, str], ...] = (),
    gnss_airways: tuple[str, ...] = (),
    unclear_junctions: tuple[tuple[str, str], ...] = (),
    read_as: tuple[tuple[str, str, tuple[str, ...]], ...] = (),
) -> MeaResult:
    return MeaResult(
        route="ROUTE",
        altitude=altitude,
        max_mea=max((segment.mea for segment in segments), default=None),
        segments=segments,
        is_safe=is_safe,
        missing=list(missing),
        off_airway=list(off_airway),
        gnss_airways=list(gnss_airways),
        unclear_junctions=list(unclear_junctions),
        read_as=list(read_as),
    )


def _printed(result: MeaResult, capsys) -> list[str]:
    display_mea(result)
    return capsys.readouterr().out.strip().splitlines()


GAPS = ("SWR V999 RNO", "V1 ABC-DEF")
GAP_LINE = "No MEA data for: SWR V999 RNO, V1 ABC-DEF"


def _meeting(max_mea: int, altitude: int, missing: tuple[str, ...]) -> MeaResult:
    """A result whose known MEAs are all met, so that no segment is listed."""
    result = _result([], altitude, None if missing else True, missing)
    result.max_mea = max_mea
    return result


def test_meeting_the_known_meas_with_a_gap_is_incomplete(capsys):
    lines = _printed(_meeting(11200, 20000, GAPS), capsys)

    assert lines == [
        (
            "INCOMPLETE: 20,000 ft meets the known MEAs (up to 11,200 ft), "
            "but part of the route has no MEA data"
        ),
        "",
        "All segments with an MEA meet the specified altitude.",
        GAP_LINE,
    ]


def test_meeting_every_mea_is_safe(capsys):
    lines = _printed(_meeting(11200, 20000, ()), capsys)

    assert lines == [
        "SAFE: 20,000 ft meets MEA requirement of 11,200 ft",
        "",
        "All segments meet the specified altitude requirement.",
    ]


@pytest.mark.parametrize(
    ("altitude", "is_safe", "first_line"),
    [
        (5000, False, "WARNING: 5,000 ft is BELOW required MEA of 11,200 ft"),
        (None, None, "Maximum MEA: 11,200 ft"),
    ],
)
def test_gap_line_comes_last(capsys, altitude, is_safe, first_line):
    segments = [MeaSegment("V6", "SAC", "SWR", 11200, None, False)]

    lines = _printed(_result(segments, altitude, is_safe, GAPS), capsys)

    assert lines[0] == first_line
    assert lines[-1] == GAP_LINE


@pytest.mark.parametrize("altitude", [None, 20000])
def test_no_mea_at_all_still_names_the_gaps(capsys, altitude):
    lines = _printed(_result([], altitude, None, ("V999",)), capsys)

    assert lines == ["No MEA found for this route.", "No MEA data for: V999"]


def test_route_without_airways(capsys):
    lines = _printed(_result([]), capsys)

    assert lines == ["No airways found in route (or no MEA data available)."]


def test_gnss_segment_and_maximum_are_marked(capsys):
    segments = [MeaSegment("T257", "MQO", "CALIS", 7300, 5000, True)]

    lines = _printed(_result(segments), capsys)

    assert lines[0] == "Maximum MEA: 7,300 ft (GNSS)"
    assert lines[-1] == "  T257 MQO -> CALIS: MEA 7,300 ft (GNSS) (MOCA: 5,000)"


def test_conventional_mea_is_not_marked(capsys):
    segments = [
        MeaSegment("V1", "AAA", "BBB", 8000, None, False),
        MeaSegment("T1", "BBB", "CCC", 5000, None, True),
    ]

    lines = _printed(_result(segments), capsys)

    assert lines[0] == "Maximum MEA: 8,000 ft"
    assert "  V1 AAA -> BBB: MEA 8,000 ft" in lines
    assert "  T1 BBB -> CCC: MEA 5,000 ft (GNSS)" in lines


def test_fix_off_the_airway_is_noted_before_the_missing_line(capsys):
    segments = [MeaSegment("V25", "AAA", "BBB", 8000, None, False)]
    result = _result(segments, missing=("V999",), off_airway=(("O69", "V25"),))

    lines = _printed(result, capsys)

    assert lines[-2:] == [
        "O69 is not on V25, so all of V25 is counted.",
        "No MEA data for: V999",
    ]


@pytest.mark.parametrize(
    ("altitude", "is_safe", "missing"),
    [(16000, True, ()), (5000, False, ()), (16000, None, ("V999",))],
)
def test_gnss_airways_follow_the_verdict(capsys, altitude, is_safe, missing):
    result = _result([], altitude, is_safe, missing, gnss_airways=("V3", "T257"))
    result.max_mea = 15000

    lines = _printed(result, capsys)

    assert lines[0].endswith(" - GNSS REQUIRED") is (is_safe is not False)
    assert lines[1] == "GNSS MEAs used on: V3, T257."


def test_gnss_airways_line_is_left_out_without_an_altitude(capsys):
    segments = [MeaSegment("V3", "EYW", "BIPIN", 15000, None, True)]

    lines = _printed(_result(segments, gnss_airways=("V3",)), capsys)

    assert not any(line.startswith("GNSS MEAs used on") for line in lines)


def test_unclear_junction_is_noted_before_the_missing_line(capsys):
    segments = [MeaSegment("J65", "AAA", "BBB", 18000, None, False)]
    result = _result(segments, missing=("V999",), unclear_junctions=(("J65", "J92"),))

    lines = _printed(result, capsys)

    assert lines[-2:] == [
        "Where J65 meets J92 is unclear, so all of J65 is counted.",
        "No MEA data for: V999",
    ]


@pytest.mark.parametrize(
    ("others", "line"),
    [
        (("V25H",), "V25 is read as V25; V25H also exists."),
        (("V25A", "V25H"), "V25 is read as V25; V25A and V25H also exist."),
    ],
)
def test_key_choice_is_noted_before_the_missing_line(capsys, others, line):
    segments = [MeaSegment("V25", "AAA", "BBB", 8000, None, False)]
    result = _result(segments, missing=("V999",), read_as=(("V25", "V25", others),))

    lines = _printed(result, capsys)

    assert lines[-2:] == [line, "No MEA data for: V999"]
