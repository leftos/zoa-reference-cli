"""MEA (Minimum Enroute Altitude) lookup for route analysis.

This module analyzes routes to determine MEA/MOCA altitude requirements
using airway data from the NASR module.
"""

import re
from dataclasses import dataclass
from itertools import pairwise

from zoa_ref.nasr import (
    AirwayData,
    AirwayFix,
    AirwayRestriction,
    load_airway_data,
    load_airways,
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


@dataclass
class MeaResult:
    """Result of MEA analysis for a route."""

    route: str  # Original route string
    altitude: int | None  # Filed/specified altitude in feet (if provided)
    max_mea: int | None  # Maximum MEA required across all airways
    segments: list[MeaSegment]  # All segments with MEA data
    is_safe: bool | None  # True if altitude >= max_mea, None if no altitude given


# --- Backwards compatibility aliases ---
# These are kept for any code that imports from mea directly

AirwaySegmentRestriction = AirwayRestriction
AirwayFixNasr = AirwayFix


def load_airways_nasr() -> dict[str, list[AirwayFix]]:
    """Load all airways from NASR data.

    Deprecated: Use nasr.load_airways() directly.
    """
    return load_airways()


def clear_nasr_cache() -> None:
    """Clear the LRU caches for NASR lookups.

    Deprecated: Use nasr.clear_nasr_cache() directly.
    """
    from zoa_ref.nasr import clear_nasr_cache as _clear

    _clear()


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


def _leg_segments(
    restriction: AirwayRestriction,
    leg: tuple[int, int],
    points: list[int],
    located: dict[int, AirwayFix],
    backwards: bool | None,
) -> list[MeaSegment]:
    """Build the segments for one leg, one per direction reported."""
    pair = _bearing_pair(points, leg[0], located)
    ends = [located[seq].identifier if seq in located else "U.S. border" for seq in leg]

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
            )
        )
    return segments


def _airway_segments(
    airway: str,
    data: AirwayData,
    entry_fix: str | None,
    exit_fix: str | None,
) -> list[MeaSegment]:
    """List the segments of one airway that carry an MEA.

    A restriction applies from its point to the next point of the airway. A point
    with no parsed fix is a U.S. border crossing, listed without coordinates.

    When both the entry and exit fixes are on the airway, the segments between
    them are listed in the order flown. Otherwise the whole airway is listed in
    sequence order, and a segment with two MEAs appears once per direction.
    """
    fixes = data.airways[airway]
    restrictions = data.restrictions[airway]
    located = {fix.sequence: fix for fix in fixes}
    sequences = {fix.identifier: fix.sequence for fix in fixes}
    points = data.sequences.get(airway, [])
    legs, backwards = _legs_flown(
        points, sequences.get(entry_fix), sequences.get(exit_fix)
    )

    segments: list[MeaSegment] = []
    for leg in legs:
        restriction = restrictions.get(leg[0])
        if restriction is None or restriction.mea is None:
            continue
        segments += _leg_segments(restriction, leg, points, located, backwards)
    return segments


def get_mea_for_route(route: str, altitude: int | None = None) -> MeaResult:
    """Get MEA requirements for airways in a route.

    Parses the route string, identifies airways used, and looks up
    MEA requirements for each airway segment.

    Args:
        route: Filed route string (e.g., "KSFO V25 SAC J80 RNO KRNO")
        altitude: Optional altitude in feet to check against MEA

    Returns:
        MeaResult with MEA information and safety status
    """
    if not route:
        return MeaResult(
            route=route, altitude=altitude, max_mea=None, segments=[], is_safe=None
        )

    data = load_airway_data()

    if not data.restrictions:
        return MeaResult(
            route=route, altitude=altitude, max_mea=None, segments=[], is_safe=None
        )

    # Parse route to find airways and their entry/exit points
    parts = route.upper().split()
    segments: list[MeaSegment] = []

    i = 0
    while i < len(parts):
        part = parts[i]

        # Check if this is an airway (V##, J##, T##, Q##)
        if re.match(r"^[VJTQ]\d+$", part):
            airway = part

            # Find entry fix (previous non-airway, non-DCT part)
            entry_fix = None
            for j in range(i - 1, -1, -1):
                prev = parts[j]
                if prev != "DCT" and not re.match(r"^[VJTQ]\d+$", prev):
                    # Skip SID/STAR names
                    if not (re.match(r"^[A-Z]+\d+[A-Z]*$", prev) and len(prev) > 5):
                        entry_fix = prev
                        break

            # Find exit fix (next non-airway, non-DCT part)
            exit_fix = None
            for j in range(i + 1, len(parts)):
                next_part = parts[j]
                if next_part != "DCT" and not re.match(r"^[VJTQ]\d+$", next_part):
                    # Skip SID/STAR names
                    if not (
                        re.match(r"^[A-Z]+\d+[A-Z]*$", next_part) and len(next_part) > 5
                    ):
                        exit_fix = next_part
                        break

            # Look up MEA for this airway
            if airway in data.restrictions and airway in data.airways:
                segments += _airway_segments(airway, data, entry_fix, exit_fix)

        i += 1

    max_mea = max((segment.mea for segment in segments), default=None)

    # Determine safety if altitude provided
    is_safe = None
    if altitude is not None and max_mea is not None:
        is_safe = altitude >= max_mea

    # If altitude provided, filter out segments at or below that altitude
    if altitude is not None:
        segments = [s for s in segments if s.mea > altitude]

    return MeaResult(
        route=route,
        altitude=altitude,
        max_mea=max_mea,
        segments=segments,
        is_safe=is_safe,
    )
