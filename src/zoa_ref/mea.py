"""MEA (Minimum Enroute Altitude) lookup for route analysis.

This module analyzes routes to determine MEA/MOCA altitude requirements
using airway data from the NASR module.
"""

from dataclasses import dataclass
from itertools import pairwise

from zoa_ref.mea_route import read_route
from zoa_ref.nasr import (
    AirwayData,
    AirwayFix,
    AirwayRestriction,
    load_airway_data,
)
from zoa_ref.waypoints import initial_bearing_deg


_COMPASS_DEG = {
    "N": 0,
    "NE": 45,
    "E": 90,
    "SE": 135,
    "S": 180,
    "SW": 225,
    "W": 270,
    "NW": 315,
}


# --- Data Classes ---


@dataclass
class MeaSegment:
    """Information about an MEA requirement on a route segment."""

    airway: str  # e.g., "V23"
    segment_start: str  # Fix identifier where segment starts
    segment_end: str  # Fix identifier where segment ends
    mea: int  # Required MEA in feet
    moca: int | None  # MOCA in feet (if available)
    is_gnss: bool  # The MEA is a GNSS one


@dataclass
class MeaResult:
    """Result of MEA analysis for a route."""

    route: str  # Original route string
    altitude: int | None  # Filed/specified altitude in feet (if provided)
    max_mea: int | None  # Highest known MEA across all airways
    segments: list[MeaSegment]  # Segments with MEA data
    # False if altitude < max_mea; True if it is not and nothing is missing;
    # otherwise None, also when no altitude is given or no MEA is known.
    is_safe: bool | None
    missing: list[str]  # Parts of the route with no MEA on file, in route order
    # (fix, airway) pairs where the route's entry or exit is not on the airway,
    # so the whole airway is counted
    off_airway: list[tuple[str, str]]
    gnss_airways: list[str]  # Airways where a counted segment used a GNSS MEA
    # (airway, other airway) pairs where their junction could not be told, so
    # the whole first airway is counted
    unclear_junctions: list[tuple[str, str]]
    # (designator typed, key used, other keys) where the fixes did not decide
    read_as: list[tuple[str, str, tuple[str, ...]]]


# --- MEA Analysis ---


def _bearing_pair(
    points: list[int], start: int, fixes: dict[int, AirwayFix]
) -> tuple[AirwayFix, AirwayFix] | None:
    """Find two located fixes, in sequence order, giving a segment's bearing.

    These are the segment's ends. Where one end has no coordinates, the other end
    and its neighbour on the far side stand in for them.
    """
    first = points.index(start)
    second = first + 1
    if points[first] not in fixes:
        first, second = second, second + 1
    elif points[second] not in fixes:
        first, second = first - 1, first
    if first < 0 or second >= len(points):
        return None
    pair = fixes.get(points[first]), fixes.get(points[second])
    if pair[0] is None or pair[1] is None:
        return None
    return pair


def _flown_bearing(
    pair: tuple[AirwayFix, AirwayFix] | None, backwards: bool
) -> float | None:
    """Bearing between a pair of fixes as flown, or None if they give none."""
    if pair is None:
        return None
    origin, target = reversed(pair) if backwards else pair
    if (origin.latitude, origin.longitude) == (target.latitude, target.longitude):
        return None
    return initial_bearing_deg(
        origin.latitude, origin.longitude, target.latitude, target.longitude
    )


def _angle_between(first_deg: float, second_deg: float) -> float:
    return abs((first_deg - second_deg + 180) % 360 - 180)


def _applicable_mea(restriction: AirwayRestriction, bearing: float | None) -> int:
    """Choose the MEA for a segment flown on the given bearing.

    Falls back to the higher MEA when the two cannot be told apart.
    """
    if restriction.mea_opposite is None:
        return restriction.mea
    higher = max(restriction.mea, restriction.mea_opposite)
    first = _COMPASS_DEG.get(restriction.mea_direction)
    second = _COMPASS_DEG.get(restriction.mea_opposite_direction)
    if bearing is None or first is None or second is None:
        return higher
    margin = _angle_between(bearing, second) - _angle_between(bearing, first)
    if margin == 0:
        return higher
    return restriction.mea if margin > 0 else restriction.mea_opposite


def _legs_flown(
    points: list[int], entry_seq: int | None, exit_seq: int | None
) -> tuple[list[tuple[int, int]], bool | None]:
    """List the legs of an airway between two sequence numbers, in the order flown.

    Also returns whether they are flown against sequence order. Without both
    sequence numbers that is None and every leg is listed in sequence order.
    """
    if entry_seq is None or exit_seq is None:
        return list(pairwise(points)), None

    first, last = sorted((entry_seq, exit_seq))
    legs = list(pairwise([seq for seq in points if first <= seq <= last]))
    backwards = entry_seq > exit_seq
    if backwards:
        legs.reverse()
    return legs, backwards


def _directions(restriction: AirwayRestriction, backwards: bool | None) -> list[bool]:
    """List the directions to report a segment in, True being against sequence."""
    if backwards is not None:
        return [backwards]
    if restriction.mea_opposite is not None:
        return [False, True]
    return [False]


def _end_names(leg: tuple[int, int], located: dict[int, AirwayFix]) -> list[str]:
    """Name the ends of a leg in sequence order."""
    return [located[seq].identifier if seq in located else "U.S. border" for seq in leg]


def _leg_segments(
    restriction: AirwayRestriction,
    leg: tuple[int, int],
    points: list[int],
    located: dict[int, AirwayFix],
    backwards: bool | None,
) -> list[MeaSegment]:
    """Build the segments for one leg, one per direction reported."""
    pair = _bearing_pair(points, leg[0], located)
    ends = _end_names(leg, located)

    segments: list[MeaSegment] = []
    for against_sequence in _directions(restriction, backwards):
        start, end = ends[::-1] if against_sequence else ends
        bearing = _flown_bearing(pair, against_sequence)
        segments.append(
            MeaSegment(
                airway=restriction.airway,
                segment_start=start,
                segment_end=end,
                mea=_applicable_mea(restriction, bearing),
                moca=restriction.moca,
                is_gnss=restriction.is_gnss,
            )
        )
    return segments


def _airway_segments(
    airway: str,
    data: AirwayData,
    entry_fix: str | None,
    exit_fix: str | None,
) -> tuple[list[MeaSegment], list[str]]:
    """List the segments of one airway with an MEA, and the parts without one.

    A restriction applies from its point to the next point of the airway. A point
    with no parsed fix is a U.S. border crossing, listed without coordinates.

    When both the entry and exit fixes are on the airway, the segments between
    them are listed in the order flown. Otherwise the whole airway is listed in
    sequence order, and a segment with two MEAs appears once per direction.

    A segment without an MEA is named by its ends. When the airway is not in the
    data, or none of the segments asked for has an MEA, it is named once, with
    the entry and exit fixes the route gives.
    """
    fixes = data.airways.get(airway, [])
    restrictions = data.restrictions.get(airway, {})
    located = {fix.sequence: fix for fix in fixes}
    sequences = {fix.identifier: fix.sequence for fix in fixes}
    points = data.sequences.get(airway, []) if fixes else []
    legs, backwards = _legs_flown(
        points, sequences.get(entry_fix), sequences.get(exit_fix)
    )

    segments: list[MeaSegment] = []
    gaps: list[str] = []
    for leg in legs:
        restriction = restrictions.get(leg[0])
        if restriction is None or restriction.mea is None:
            ends = _end_names(leg, located)
            gaps.append(f"{airway} {'-'.join(ends[::-1] if backwards else ends)}")
            continue
        segments += _leg_segments(restriction, leg, points, located, backwards)
    if not segments:
        return [], [" ".join(part for part in (entry_fix, airway, exit_fix) if part)]
    return segments, gaps


def _off_airway(
    airway: str, data: AirwayData, entry_fix: str | None, exit_fix: str | None
) -> list[tuple[str, str]]:
    """Pair each given entry or exit that is not on the airway with that airway."""
    names = {fix.identifier for fix in data.airways.get(airway, [])}
    if not names:
        return []
    return [(fix, airway) for fix in (entry_fix, exit_fix) if fix and fix not in names]


def _collapsed_gap(
    airway: str, strays: list[tuple[str, str]], unclear: tuple[str, ...]
) -> str | None:
    """Describe the gaps of an airway counted whole for a fix or a junction.

    Returns None when the route asks for the whole airway itself, whose gaps are
    then named one by one.
    """
    if strays:
        fixes = list(dict.fromkeys(fix for fix, _ in strays))
        verb = "is" if len(fixes) == 1 else "are"
        reason = f"{' and '.join(fixes)} {verb} not on it"
    elif unclear:
        reason = f"where it meets {' and '.join(unclear)} is unclear"
    else:
        return None
    return f"{airway} ({reason}, and parts of {airway} have no MEA)"


def _is_safe(
    altitude: int | None, max_mea: int | None, missing: list[str]
) -> bool | None:
    """Judge an altitude, never calling it safe while part of the route is unknown."""
    if altitude is None or max_mea is None:
        return None
    if altitude < max_mea:
        return False
    return None if missing else True


def get_mea_for_route(route: str, altitude: int | None = None) -> MeaResult:
    """Get MEA requirements for airways in a route.

    Parses the route string, identifies airways used, and looks up
    MEA requirements for each airway segment.

    Args:
        route: Filed route string (e.g., "KSFO V25 SAC J80 RNO KRNO")
        altitude: Optional altitude in feet to check against MEA

    Returns:
        MeaResult with MEA information, the parts of the route without an MEA,
        the entry and exit fixes not on their airway, the junctions that could
        not be told, the airways counted with GNSS MEAs and the safety status. With an altitude, only the segments
        above it are listed.
    """
    data = load_airway_data()

    segments: list[MeaSegment] = []
    missing: list[str] = []
    off_airway: list[tuple[str, str]] = []
    unclear: list[tuple[str, str]] = []
    read_as: list[tuple[str, str, tuple[str, ...]]] = []
    for part in read_route(route, data):
        if isinstance(part, str):
            missing.append(part)
            continue
        airway, entry_fix, exit_fix, neighbours, choice = part
        read_as += [choice] if choice else []
        found, gaps = _airway_segments(airway, data, entry_fix, exit_fix)
        strays = _off_airway(airway, data, entry_fix, exit_fix)
        if found and gaps and (collapsed := _collapsed_gap(airway, strays, neighbours)):
            gaps = [collapsed]
        segments += found
        missing += gaps
        off_airway += strays
        if data.airways.get(airway):
            unclear += [(airway, neighbour) for neighbour in neighbours]

    max_mea = max((segment.mea for segment in segments), default=None)

    return MeaResult(
        route=route,
        altitude=altitude,
        max_mea=max_mea,
        segments=[s for s in segments if altitude is None or s.mea > altitude],
        is_safe=_is_safe(altitude, max_mea, missing),
        missing=missing,
        off_airway=list(dict.fromkeys(off_airway)),
        gnss_airways=list(dict.fromkeys(s.airway for s in segments if s.is_gnss)),
        unclear_junctions=list(dict.fromkeys(unclear)),
        read_as=list(dict.fromkeys(read_as)),
    )
