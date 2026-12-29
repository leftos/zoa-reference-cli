"""Altitudes at a fix: minimum crossing (MCA) and minimum reception (MRA).

The FAA prints a crossing altitude on an airway record that is not always next
to the fix it applies at, so each altitude follows its fix. This module works out
which flown leg shows it.
"""

from collections.abc import Iterator
from dataclasses import dataclass

from zoa_ref.nasr import AirwayFix, AirwayRestriction, Crossing
from zoa_ref.waypoints import initial_bearing_deg

COMPASS_DEG = {
    "N": 0,
    "NE": 45,
    "E": 90,
    "SE": 135,
    "S": 180,
    "SW": 225,
    "W": 270,
    "NW": 315,
}

# A leg this close to perpendicular to a direction word doesn't say which way it
# means: the word is rounded to 45 degrees, and the bearing is true, not magnetic.
_PERPENDICULAR_MARGIN_DEG = 15

Leg = tuple[int, int]  # The sequence numbers of a leg's ends, lower one first


@dataclass(frozen=True)
class Reception:
    """A minimum reception altitude (MRA): the lowest at which a fix is identified."""

    altitude: int  # In feet
    fix: str


FixNote = Crossing | Reception


@dataclass
class AirwayPart:
    """The part of one airway that a route flies."""

    airway: str  # e.g., "V23"
    points: list[int]  # Every point's sequence number on the whole airway, sorted
    located: dict[int, AirwayFix]  # Fixes with coordinates, by sequence number
    restrictions: dict[int, AirwayRestriction]  # By sequence number
    legs: list[Leg]  # In the order flown
    backwards: bool | None  # Flown against sequence; None for a whole airway


@dataclass(frozen=True)
class PlacedNote:
    """An altitude at a fix, with the leg that shows it."""

    note: FixNote
    leg: Leg | None  # None when no flown leg at the fix has an MEA
    # On a leg listed once per direction, the entry that shows the note: True for
    # the one against sequence, None for both
    against_sequence: bool | None
    position: float  # Sorts the notes in the order flown


def angle_between(first_deg: float, second_deg: float) -> float:
    """Give the angle between two bearings, from 0 to 180 degrees."""
    return abs((first_deg - second_deg + 180) % 360 - 180)


def bearing_between(origin: AirwayFix, target: AirwayFix) -> float | None:
    """Give the bearing from one fix to another, None when they coincide."""
    if (origin.latitude, origin.longitude) == (target.latitude, target.longitude):
        return None
    return initial_bearing_deg(
        origin.latitude, origin.longitude, target.latitude, target.longitude
    )


def _ways_along(part: AirwayPart, leg: list[int], direction_deg: float) -> set[bool]:
    """Say which ways a direction means along a leg, True being against sequence.

    The set is empty when the leg tells nothing: it has no bearing to compare
    with, or one nearly perpendicular to the direction.
    """
    ends = [part.located[seq] for seq in leg if seq in part.located]
    bearing = bearing_between(*ends) if len(ends) == 2 else None
    if bearing is None:
        return set()
    angle = angle_between(bearing, direction_deg)
    if abs(angle - 90) <= _PERPENDICULAR_MARGIN_DEG:
        return set()
    return {angle > 90}


def _crossing_ways(part: AirwayPart, point: int, direction: str | None) -> set[bool]:
    """Say which ways a crossing altitude applies, True being against sequence.

    The legs on either side of the fix can disagree at a bend. It then applies
    both ways, as it does when neither leg tells the direction.
    """
    both = {False, True}
    direction_deg = COMPASS_DEG.get(direction)
    if direction_deg is None:
        return both
    index = part.points.index(point)
    arriving = part.points[max(index - 1, 0) : index + 1]
    leaving = part.points[index : index + 2]
    ways = _ways_along(part, arriving, direction_deg)
    return ways | _ways_along(part, leaving, direction_deg) or both


def _has_mea(part: AirwayPart, leg: Leg) -> bool:
    restriction = part.restrictions.get(leg[0])
    return restriction is not None and restriction.mea is not None


def _home_leg(part: AirwayPart, point: int, against_sequence: bool) -> Leg | None:
    """Pick the flown leg that shows an altitude at a fix.

    That is the leg arriving at the fix, or the one leaving it when the fix is
    the first point flown or the arriving leg has no MEA.
    """
    ending = [leg for leg in part.legs if leg[1] == point]
    starting = [leg for leg in part.legs if leg[0] == point]
    touching = starting + ending if against_sequence else ending + starting
    return next((leg for leg in touching if _has_mea(part, leg)), None)


def _place_at_fix(
    part: AirwayPart, point: int, note: FixNote, ways: set[bool]
) -> PlacedNote | None:
    """Place an altitude at a point, or return None when it does not apply."""
    if not any(point in leg for leg in part.legs):
        return None
    if part.backwards is None:
        against_sequence = False not in ways
    elif part.backwards in ways:
        against_sequence = part.backwards
    else:
        return None
    return PlacedNote(
        note=note,
        leg=_home_leg(part, point, against_sequence),
        against_sequence=against_sequence,
        position=-point if part.backwards else point,
    )


def _place_on_own_leg(
    part: AirwayPart, sequence: int, crossing: Crossing
) -> PlacedNote | None:
    """Place a crossing whose fix is not known on the leg of its own record."""
    leg = next((leg for leg in part.legs if leg[0] == sequence), None)
    if leg is None:
        return None
    middle = sum(leg) / 2
    return PlacedNote(
        note=crossing,
        leg=leg if _has_mea(part, leg) else None,
        against_sequence=None,
        position=-middle if part.backwards else middle,
    )


def _place_crossing(
    part: AirwayPart, sequence: int, crossing: Crossing
) -> PlacedNote | None:
    """Place a crossing at the first point with its fix from its record onwards."""
    for point in part.points:
        fix = part.located.get(point)
        if point >= sequence and fix and fix.identifier == crossing.fix:
            ways = _crossing_ways(part, point, crossing.direction)
            return _place_at_fix(part, point, crossing, ways)
    return _place_on_own_leg(part, sequence, crossing)


def _placements(part: AirwayPart) -> Iterator[PlacedNote | None]:
    for sequence, restriction in sorted(part.restrictions.items()):
        for crossing in restriction.crossings:
            yield _place_crossing(part, sequence, crossing)
    for point, fix in part.located.items():
        if fix.mra is not None:
            reception = Reception(fix.mra, fix.identifier)
            yield _place_at_fix(part, point, reception, {False, True})


def place_fix_notes(part: AirwayPart) -> list[PlacedNote]:
    """List the altitudes at the fixes of a flown part, in the order flown.

    Each one is listed once, though the FAA can repeat it on several records.
    """
    placed = dict.fromkeys(note for note in _placements(part) if note is not None)
    return sorted(placed, key=lambda note: note.position)
