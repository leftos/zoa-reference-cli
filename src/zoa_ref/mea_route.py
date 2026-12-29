"""Read a typed route into the airways it flies and their entry and exit fixes.

Anything in a route that is not understood is reported as missing, so that no
verdict is called safe because of a token nobody read.
"""

import re
from collections.abc import Iterable
from typing import NamedTuple

from zoa_ref.nasr import AirwayData
from zoa_ref.waypoints import _load_airport_references

_SEPARATORS = re.compile(r"[\s.,;-]+")
_SPEED_OR_LEVEL = re.compile(
    r"^(?:(?:[NK]\d{4}|M\d{3})(?:[FA]\d{3}|[SM]\d{4}|VFR)?|[FA]\d{3}|[SM]\d{4})$"
)
# A450 or M200 on its own is an oceanic route; a level or Mach that low is written
# with a leading zero
_ROUTE_LIKE_A_LEVEL = re.compile(r"^[AM][1-9]\d\d$")
_DESIGNATOR = re.compile(r"^[A-Z]{1,2}\d{1,4}[A-Z]?$")
_PROCEDURE = re.compile(r"^[A-Z]{3,}\d{1,2}[A-Z]?$")
# A fix, a radial from it and a distance along the radial, such as SAC090025
_FIX_RADIAL_DISTANCE = re.compile(r"^[A-Z]{2,5}\d{6}$")
# The region suffix of the airways around an airport, by the start of its ICAO code
_REGION_SUFFIXES = (("PH", "H"), ("PA", "A"))
_COORDINATE = re.compile(r"^\d{2}(?:\d{2}){0,2}[NS]\d{3}(?:\d{2}){0,2}[EW]$")


class RouteAirway(NamedTuple):
    """One airway as a route flies it."""

    airway: str  # The data's key, or the designator as typed when it has none
    entry_fix: str | None
    exit_fix: str | None
    # Neighbouring airways in the route where the junction could not be told
    unclear: tuple[str, ...] = ()
    # (designator typed, key used, other keys), when the fixes did not decide
    read_as: tuple[str, str, tuple[str, ...]] | None = None


class _Token(NamedTuple):
    """One part of a route. With no fix or airway it is skipped or is a break."""

    name: str
    fix: str | None = None
    keys: tuple[str, ...] | None = None  # An airway's candidate keys in the data
    is_break: bool = False  # DCT, or text not understood: no search crosses it
    is_unread: bool = False


class _End(NamedTuple):
    """What a search from an airway towards one side of the route finds."""

    fix: str | None = None
    junction: int | None = None  # Position of another airway met before any fix


def _split_route(route: str) -> list[str]:
    """Split a route into tokens, leaving out speeds, Mach numbers and levels."""
    words: list[str] = []
    for chunk in _SEPARATORS.split(route.upper()):
        first, *after_slash = chunk.split("/")
        if first and not (
            _SPEED_OR_LEVEL.match(first) and not _ROUTE_LIKE_A_LEVEL.match(first)
        ):
            words.append(first)
        words += [
            part for part in after_slash if part and not _SPEED_OR_LEVEL.match(part)
        ]
    return words


def _fix_names(data: AirwayData, key: str) -> set[str]:
    return {fix.identifier for fix in data.airways.get(key, [])}


def _candidate_keys(name: str, data: AirwayData) -> tuple[str, ...]:
    """List the data's airways a name may stand for: itself, Alaska's or Hawaii's."""
    return tuple(
        key
        for key in (name, f"{name}A", f"{name}H")
        if key in data.sequences or key in data.airways or key in data.restrictions
    )


def _is_fix(name: str, data: AirwayData) -> bool:
    """Say whether some airway of the data has a fix of this name."""
    return any(
        fix.identifier == name for fixes in data.airways.values() for fix in fixes
    )


def _is_procedure(name: str, data: AirwayData) -> bool:
    """Say whether a word names a SID or STAR.

    A known fix run together with a designator, such as SACV6, is not one.
    """
    return _PROCEDURE.match(name) is not None and not any(
        _candidate_keys(name[cut:], data) and _is_fix(name[:cut], data)
        for cut in range(1, len(name))
    )


class _Reader:
    """Reads the words of one route against the airway data and airport list."""

    def __init__(self, data: AirwayData):
        self.data = data

    def read(self, words: list[str], position: int) -> _Token:
        """Say what the word at a position of the route is."""
        name = words[position]
        if name == "DCT":
            return _Token(name, is_break=True)
        has_digit = any(char.isdigit() for char in name)
        if not has_digit:
            return _Token(name, fix=name)
        at_an_end = position in (0, len(words) - 1) or "DCT" in (
            words[position - 1],
            words[position + 1],
        )
        if at_an_end and name in _load_airport_references():
            return _Token(name, fix=name)
        keys = _candidate_keys(name, self.data)
        if keys or _DESIGNATOR.match(name):
            return _Token(name, keys=keys)
        return self._read_other(name)

    def _read_other(self, name: str) -> _Token:
        """Read a word with a digit that is neither an airport nor an airway."""
        if _is_procedure(name, self.data):
            return _Token(name)
        if (
            _FIX_RADIAL_DISTANCE.match(name)
            or _COORDINATE.match(name)
            or _is_fix(name, self.data)
        ):
            return _Token(name, fix=name)
        return _Token(name, is_break=True, is_unread=True)


def _search(tokens: list[_Token], positions: Iterable[int]) -> _End:
    """Find the first fix or airway among the positions, stopping at a break."""
    for position in positions:
        token = tokens[position]
        if token.fix:
            return _End(fix=token.fix)
        if token.keys is not None:
            return _End(junction=position)
        if token.is_break:
            break
    return _End()


def _narrow(
    keys: tuple[str, ...], ends: Iterable[str | None], data: AirwayData
) -> tuple[str, ...]:
    """Keep the keys whose fixes hold the most of the entry and exit fixes."""
    given = [fix for fix in ends if fix]
    held = {key: len(_fix_names(data, key).intersection(given)) for key in keys}
    return tuple(key for key in keys if held[key] == max(held.values()))


def _label(token: _Token, keys: tuple[str, ...]) -> str:
    return keys[0] if len(keys) == 1 else token.name


def _preferred_key(
    name: str, keys: tuple[str, ...], tokens: list[_Token]
) -> str | None:
    """Choose among keys the fixes do not decide between.

    A Hawaiian or Alaskan airport in the route picks that region's airway, and
    otherwise the designator stands as typed. Returns None when neither is a key.
    """
    airports = [token.name for token in tokens if len(token.name) == 4]
    for prefix, suffix in _REGION_SUFFIXES:
        regional = f"{name}{suffix}"
        if regional in keys and any(code.startswith(prefix) for code in airports):
            return regional
    return name if name in keys else None


class _Airways:
    """Settles the key, entry and exit of each airway token of a route."""

    def __init__(self, tokens: list[_Token], data: AirwayData):
        self.tokens = tokens
        self.data = data
        self.ends = {
            i: (
                _search(tokens, range(i - 1, -1, -1)),
                _search(tokens, range(i + 1, len(tokens))),
            )
            for i, token in enumerate(tokens)
            if token.keys is not None
        }
        # Candidates left by the fixes typed next to each airway
        self.keys = {
            i: _narrow(tokens[i].keys, (before.fix, after.fix), data)
            for i, (before, after) in self.ends.items()
        }

    def _junction(self, first: int, second: int) -> str | None:
        """Name the one fix where two adjoining airways meet, if there is just one."""
        sides = [
            set().union(*(_fix_names(self.data, key) for key in self.keys[position]))
            for position in (first, second)
        ]
        shared = sides[0] & sides[1]
        return shared.pop() if len(shared) == 1 else None

    def _ends_of(self, position: int) -> tuple[list[str | None], tuple[str, ...]]:
        """Give an airway's entry and exit fixes, and the unclear neighbours."""
        fixes: list[str | None] = []
        unclear: list[str] = []
        for end in self.ends[position]:
            if end.junction is None:
                fixes.append(end.fix)
                continue
            fixes.append(self._junction(position, end.junction))
            if fixes[-1] is None:
                other = end.junction
                unclear.append(_label(self.tokens[other], self.keys[other]))
        return fixes, tuple(dict.fromkeys(unclear))

    def settle(self, position: int) -> RouteAirway | str:
        """Give an airway of the route, or its entry for the missing parts."""
        token = self.tokens[position]
        fixes, unclear = self._ends_of(position)
        keys = self.keys[position]
        if keys:
            keys = _narrow(keys, fixes, self.data)
        read_as = None
        if len(keys) > 1:
            key = _preferred_key(token.name, keys, self.tokens)
            if key is None:
                choices = f"{', '.join(keys[:-1])} or {keys[-1]}"
                return f"{token.name} ({choices}?)"
            others = tuple(other for other in token.keys if other != key)
            keys, read_as = (key,), (token.name, key, others)
        return RouteAirway(_label(token, keys), *fixes, unclear, read_as)


def read_route(route: str, data: AirwayData) -> list[RouteAirway | str]:
    """List, in route order, the airways a route flies and the text not understood.

    Args:
        route: Typed route (e.g., "KSFO V25 SAC J80 RNO KRNO")
        data: Airway data the designators and junctions are looked up in

    Returns:
        A RouteAirway for each airway, and a string to report as missing for
        each token not understood or designator that fits only several regional
        airways.
    """
    words = _split_route(route)
    reader = _Reader(data)
    tokens = [reader.read(words, position) for position in range(len(words))]
    airways = _Airways(tokens, data)

    parts: list[RouteAirway | str] = []
    for position, token in enumerate(tokens):
        if token.keys is not None:
            parts.append(airways.settle(position))
        elif token.is_unread:
            parts.append(token.name)
    return parts
