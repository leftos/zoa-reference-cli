"""Point coordinate lookups try every identifier before an exact navaid name."""

from __future__ import annotations

import pytest

from zoa_ref.nasr import NavaidInfo
from zoa_ref.waypoints import get_point_coordinates


def navaid(ident: str, name: str, latitude: float) -> NavaidInfo:
    """Build a navaid at a latitude that identifies it."""
    return NavaidInfo(
        ident=ident,
        navaid_type="VOR",
        name=name,
        city="",
        state="",
        latitude=latitude,
        longitude=-120.0,
    )


@pytest.fixture(autouse=True)
def _data(monkeypatch):
    """Serve fixed data, so a test doesn't depend on the AIRAC cycle."""
    navaids = [
        navaid("FMG", "MUSTANG", 39.0),
        navaid("SFO", "SAN FRANCISCO", 37.0),
        navaid("TU", "TURNO", 35.0),
        navaid("KOA", "KONA", 19.0),
        navaid("AAA", "TERMN", 34.0),
        navaid("BBB", "ENRTE", 33.0),
    ]
    indexes = (
        {n.ident: [n] for n in navaids},
        {n.name: [n] for n in navaids},
    )
    monkeypatch.setattr("zoa_ref.nasr._build_navaid_indexes", lambda: indexes)
    monkeypatch.setattr("zoa_ref.nasr._load_navaid_data", lambda: navaids)
    monkeypatch.setattr(
        "zoa_ref.waypoints._load_airport_references",
        lambda: {
            "RNO": (39.5, -119.8),
            "SFO": (37.6, -122.4),
            "KONA": (44.1, -91.7),
        },
    )
    monkeypatch.setattr(
        "zoa_ref.waypoints._load_terminal_waypoints",
        lambda: {"TERMN": (38.0, -121.0)},
    )
    monkeypatch.setattr(
        "zoa_ref.waypoints._load_enroute_waypoints",
        lambda: {"ENRTE": (38.5, -121.5)},
    )


def test_airport_code_inside_a_navaid_name_gives_the_airport():
    result = get_point_coordinates("RNO")
    assert result is not None
    assert result.point_type == "AIRPORT"


@pytest.mark.parametrize("query", ["FMG", "MUSTANG", "mustang"])
def test_exact_navaid_ident_or_name(query):
    result = get_point_coordinates(query)
    assert result is not None
    assert (result.ident, result.point_type) == ("FMG", "NAVAID")


def test_navaid_wins_over_an_airport_with_the_same_code():
    result = get_point_coordinates("SFO")
    assert result is not None
    assert result.point_type == "NAVAID"


def test_airport_code_wins_over_a_navaid_name():
    result = get_point_coordinates("KONA")
    assert result is not None
    assert (result.ident, result.point_type) == ("KONA", "AIRPORT")


@pytest.mark.parametrize("query", ["TERMN", "ENRTE"])
def test_fix_identifier_wins_over_a_navaid_name(query):
    result = get_point_coordinates(query)
    assert result is not None
    assert (result.ident, result.point_type) == (query, "FIX")


def test_partial_match_only_gives_nothing():
    assert get_point_coordinates("TUR") is None
