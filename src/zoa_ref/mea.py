"""MEA (Minimum Enroute Altitude) lookup for route analysis.

This module analyzes routes to determine MEA/MOCA altitude requirements
and the other altitudes the FAA gives, using airway data from the NASR module.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import pairwise

from zoa_ref.mea_fixes import (
    COMPASS_DEG,
    AirwayPart,
    FixNote,
    Leg,
    PlacedNote,
    Reception,
    angle_between,
    bearing_between,
    place_fix_notes,
)
from zoa_ref.mea_route import RouteAirway, read_route
from zoa_ref.nasr import (
    AirwayData,
    AirwayFix,
    AirwayRestriction,
    Crossing,
    DirectedAltitude,
    load_airway_data,
)


_USUAL_MAAS = (17500, 45000)  # The tops of the low and high altitude airways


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
    gnss_beside: int | None  # GNSS MEA in feet where mea is a conventional one
    dme: int | None  # DME/DME/IRU MEA in feet
    maa: int | None  # Maximum authorized altitude in feet, None for a usual one
    signal_gap: bool  # The MEA has a gap in navigation signal coverage
    crossings: tuple[Crossing, ...]  # MCAs that apply in the direction shown
    receptions: tuple[Reception, ...]  # MRAs of the fixes shown on this segment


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
    # (airway, altitude at a fix) pairs where no segment at the fix has an MEA
    loose_notes: list[tuple[str, FixNote]]
    # Crossings in the part flown above the altitude asked about, in route order
    crossings_above: list[Crossing]


@dataclass
class _Tally:
    """What the airways of a route add up to, before an altitude is compared."""

    segments: list[MeaSegment] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    off_airway: list[tuple[str, str]] = field(default_factory=list)
    unclear: list[tuple[str, str]] = field(default_factory=list)
    read_as: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)
    notes: list[tuple[str, PlacedNote]] = field(default_factory=list)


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
    return bearing_between(origin, target)


def _applicable_altitude(value: DirectedAltitude, bearing: float | None) -> int:
    """Choose the altitude for a segment flown on the given bearing.

    Falls back to the higher one when the two cannot be told apart.
    """
    if value.opposite is None:
        return value.altitude
    higher = max(value.altitude, value.opposite)
    first = COMPASS_DEG.get(value.direction)
    second = COMPASS_DEG.get(value.opposite_direction)
    if bearing is None or first is None or second is None:
        return higher
    margin = angle_between(bearing, second) - angle_between(bearing, first)
    if margin == 0:
        return higher
    return value.altitude if margin > 0 else value.opposite


def _applicable_extra(
    value: DirectedAltitude | None, bearing: float | None
) -> int | None:
    """Choose the altitude as for an MEA, None where the FAA gives none."""
    return None if value is None else _applicable_altitude(value, bearing)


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


def _notes_on(
    notes: list[PlacedNote], leg: Leg, entries: list[bool], against_sequence: bool
) -> list[FixNote]:
    """List the altitudes at a fix that one entry of a leg shows."""
    shown = (against_sequence, None)
    return [
        placed.note
        for placed in notes
        if placed.leg == leg and (len(entries) == 1 or placed.against_sequence in shown)
    ]


def _leg_segments(
    part: AirwayPart, leg: Leg, notes: list[PlacedNote]
) -> list[MeaSegment]:
    """Build the segments for one leg with an MEA, one per direction reported."""
    restriction = part.restrictions[leg[0]]
    pair = _bearing_pair(part.points, leg[0], part.located)
    ends = _end_names(leg, part.located)
    mea = DirectedAltitude(
        restriction.mea,
        restriction.mea_direction,
        restriction.mea_opposite,
        restriction.mea_opposite_direction,
    )
    entries = _directions(restriction, part.backwards)

    segments: list[MeaSegment] = []
    for against_sequence in entries:
        start, end = ends[::-1] if against_sequence else ends
        bearing = _flown_bearing(pair, against_sequence)
        shown = _notes_on(notes, leg, entries, against_sequence)
        segments.append(
            MeaSegment(
                airway=restriction.airway,
                segment_start=start,
                segment_end=end,
                mea=_applicable_altitude(mea, bearing),
                moca=restriction.moca,
                is_gnss=restriction.is_gnss,
                gnss_beside=_applicable_extra(restriction.gnss_beside, bearing),
                dme=_applicable_extra(restriction.dme, bearing),
                maa=None if restriction.maa in _USUAL_MAAS else restriction.maa,
                signal_gap=restriction.signal_gap,
                crossings=tuple(n for n in shown if isinstance(n, Crossing)),
                receptions=tuple(n for n in shown if isinstance(n, Reception)),
            )
        )
    return segments


def _airway_part(
    airway: str, data: AirwayData, entry_fix: str | None, exit_fix: str | None
) -> AirwayPart:
    """Find the legs of an airway that a route flies.

    When both the entry and exit fixes are on the airway, those are the legs
    between them, in the order flown. Otherwise the whole airway counts, in
    sequence order.
    """
    fixes = data.airways.get(airway, [])
    sequences = {fix.identifier: fix.sequence for fix in fixes}
    points = data.sequences.get(airway, []) if fixes else []
    legs, backwards = _legs_flown(
        points, sequences.get(entry_fix), sequences.get(exit_fix)
    )
    return AirwayPart(
        airway=airway,
        points=points,
        located={fix.sequence: fix for fix in fixes},
        restrictions=data.restrictions.get(airway, {}),
        legs=legs,
        backwards=backwards,
    )


def _part_segments(
    part: AirwayPart, notes: list[PlacedNote]
) -> tuple[list[MeaSegment], list[str]]:
    """List the segments of a flown part with an MEA, and the legs without one.

    A restriction applies from its point to the next point of the airway. A point
    with no parsed fix is a U.S. border crossing, listed without coordinates.

    On a whole airway a segment with two MEAs appears once per direction. A leg
    without an MEA is named by its ends.
    """
    segments: list[MeaSegment] = []
    gaps: list[str] = []
    for leg in part.legs:
        restriction = part.restrictions.get(leg[0])
        if restriction is None or restriction.mea is None:
            ends = _end_names(leg, part.located)
            gaps.append(
                f"{part.airway} {'-'.join(ends[::-1] if part.backwards else ends)}"
            )
            continue
        segments += _leg_segments(part, leg, notes)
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


def _asked_for(airway: str, entry_fix: str | None, exit_fix: str | None) -> str:
    """Name an airway with the entry and exit fixes the route gives."""
    return " ".join(name for name in (entry_fix, airway, exit_fix) if name)


def _count_airway(tally: _Tally, data: AirwayData, route_part: RouteAirway) -> None:
    """Add one airway of a route to the tally.

    When the airway is not in the data, or none of the segments asked for has an
    MEA, it is named once as missing, with the entry and exit fixes the route gives.
    """
    airway, entry_fix, exit_fix, neighbours, choice = route_part
    tally.read_as += [choice] if choice else []
    part = _airway_part(airway, data, entry_fix, exit_fix)
    notes = place_fix_notes(part)
    found, gaps = _part_segments(part, notes)
    strays = _off_airway(airway, data, entry_fix, exit_fix)
    tally.segments += found
    if found:
        collapsed = _collapsed_gap(airway, strays, neighbours) if gaps else None
        tally.missing += [collapsed] if collapsed else gaps
    else:
        tally.missing.append(_asked_for(airway, entry_fix, exit_fix))
    tally.off_airway += strays
    tally.notes += [(airway, placed) for placed in notes]
    if data.airways.get(airway):
        tally.unclear += [(airway, neighbour) for neighbour in neighbours]


def _segments_above(
    segments: list[MeaSegment], altitude: int | None
) -> list[MeaSegment]:
    """List the segments with an MEA above the altitude, all without an altitude."""
    return [s for s in segments if altitude is None or s.mea > altitude]


def _loose_notes(notes: list[tuple[str, PlacedNote]]) -> list[tuple[str, FixNote]]:
    """List once each altitude at a fix that no segment shows, with its airway."""
    loose = [(airway, placed.note) for airway, placed in notes if placed.leg is None]
    return list(dict.fromkeys(loose))


def _crossings_above(
    notes: Iterable[PlacedNote], altitude: int | None
) -> list[Crossing]:
    """List each crossing above the altitude once, none without an altitude."""
    if altitude is None:
        return []
    crossings = [placed.note for placed in notes if isinstance(placed.note, Crossing)]
    return list(dict.fromkeys(c for c in crossings if c.altitude > altitude))


def get_mea_for_route(route: str, altitude: int | None = None) -> MeaResult:
    """Get MEA requirements for airways in a route.

    Parses the route string, identifies airways used, and looks up
    the altitudes the FAA gives for each airway segment.

    Args:
        route: Filed route string (e.g., "KSFO V25 SAC J80 RNO KRNO")
        altitude: Optional altitude in feet to check against MEA

    Returns:
        MeaResult with MEA information, the parts of the route without an MEA,
        the entry and exit fixes not on their airway, the junctions that could
        not be told, the airways counted with GNSS MEAs, the crossings above the
        altitude and the safety status, which only the MEAs decide. With an
        altitude, only the segments above it are listed.
    """
    data = load_airway_data()
    tally = _Tally()
    for route_part in read_route(route, data):
        if isinstance(route_part, str):
            tally.missing.append(route_part)
        else:
            _count_airway(tally, data, route_part)

    segments = tally.segments
    max_mea = max((segment.mea for segment in segments), default=None)

    return MeaResult(
        route=route,
        altitude=altitude,
        max_mea=max_mea,
        segments=_segments_above(segments, altitude),
        is_safe=_is_safe(altitude, max_mea, tally.missing),
        missing=tally.missing,
        off_airway=list(dict.fromkeys(tally.off_airway)),
        gnss_airways=list(dict.fromkeys(s.airway for s in segments if s.is_gnss)),
        unclear_junctions=list(dict.fromkeys(tally.unclear)),
        read_as=list(dict.fromkeys(tally.read_as)),
        loose_notes=_loose_notes(tally.notes),
        crossings_above=_crossings_above(
            (placed for _, placed in tally.notes), altitude
        ),
    )
