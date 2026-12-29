"""MEA (Minimum Enroute Altitude) lookup for route analysis.

This module analyzes routes to determine MEA/MOCA altitude requirements
using airway data from the NASR module.
"""

import re
from dataclasses import dataclass
from itertools import pairwise

from zoa_ref.nasr import (
    AirwayFix,
    AirwayRestriction,
    load_airway_restrictions,
    load_airways,
)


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


def _airway_segments(
    airway: str,
    restrictions: dict[int, AirwayRestriction],
    fixes: list[AirwayFix],
    entry_fix: str | None,
    exit_fix: str | None,
) -> list[MeaSegment]:
    """List the segments of one airway that carry an MEA, in sequence order.

    A restriction applies from its point to the next point of the airway. A point
    with no parsed fix is a U.S. border crossing, listed without coordinates.
    The segments are limited to those between the entry and exit fixes only when
    both are on the airway.
    """
    names = {fix.sequence: fix.identifier for fix in fixes}
    sequences = {fix.identifier: fix.sequence for fix in fixes}
    points = sorted(names.keys() | restrictions.keys())

    entry_seq = sequences.get(entry_fix)
    exit_seq = sequences.get(exit_fix)
    if entry_seq is not None and exit_seq is not None:
        first, last = sorted((entry_seq, exit_seq))
        points = [seq for seq in points if first <= seq <= last]

    segments: list[MeaSegment] = []
    for start, end in pairwise(points):
        restriction = restrictions.get(start)
        if restriction is None or restriction.mea is None:
            continue
        segments.append(
            MeaSegment(
                airway=airway,
                segment_start=names.get(start, "U.S. border"),
                segment_end=names.get(end, "U.S. border"),
                mea=restriction.mea,
                moca=restriction.moca,
            )
        )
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

    restrictions = load_airway_restrictions()
    airways_data = load_airways()

    if not restrictions:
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
            if airway in restrictions and airway in airways_data:
                segments += _airway_segments(
                    airway,
                    restrictions[airway],
                    airways_data[airway],
                    entry_fix,
                    exit_fix,
                )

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
