"""Lookups close the page they open, also when the fetch or the lookup fails."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from unittest.mock import MagicMock

import pytest

from zoa_ref import commands


@dataclass(frozen=True)
class Lookup:
    """One command that opens a page, and the name of the fetch it makes on it."""

    fetch: str
    run: Callable[[MagicMock | None], None]
    result: object = field(default_factory=MagicMock)


LOOKUPS = {
    "procedures list": Lookup(
        "list_all_procedures",
        lambda session: commands.list_procedures(headless_session=session),
        {"policy": []},
    ),
    "procedure lookup": Lookup(
        "fetch_procedures_list",
        lambda session: commands.handle_sop_command(("OAK",), headless_session=session),
    ),
    "code search": Lookup(
        "search_airline",
        lambda session: commands.do_icao_lookup(
            "airline", "united", no_cache=True, headless_session=session
        ),
    ),
    "routes": Lookup(
        "search_routes",
        lambda session: commands.do_route_lookup(
            "SFO", "LAX", headless_session=session
        ),
    ),
    "atis": Lookup(
        "fetch_atis",
        lambda session: commands.do_atis_lookup("SFO", headless_session=session),
    ),
    "atis all": Lookup(
        "fetch_all_atis",
        lambda session: commands.do_atis_lookup("all", headless_session=session),
    ),
    "positions": Lookup(
        "search_positions",
        lambda session: commands.do_position_lookup("oak", headless_session=session),
    ),
    "scratchpad list": Lookup(
        "list_facilities",
        lambda session: commands.do_scratchpad_lookup(
            None, list_facs=True, headless_session=session
        ),
    ),
    "scratchpad": Lookup(
        "get_scratchpads",
        lambda session: commands.do_scratchpad_lookup("OAK", headless_session=session),
    ),
}
# The lookups that also open their page this way on a session of their own
OWN_SESSION_LOOKUPS = ["procedures list", "procedure lookup", "atis", "atis all"]


@pytest.fixture(autouse=True)
def _no_side_effects(monkeypatch):
    """Keep lookups away from the browser, the usage record and the displays."""
    for name in (
        "BrowserSession",
        "record_airport",
        "display_airlines",
        "display_atis",
        "display_positions",
        "display_procedure_matches",
        "display_routes",
        "display_scratchpad_facilities",
        "display_scratchpads",
    ):
        monkeypatch.setattr(commands, name, MagicMock())
    monkeypatch.setattr(
        commands, "find_procedure_by_name", MagicMock(return_value=(None, []))
    )


@pytest.mark.parametrize("name", LOOKUPS)
def test_failed_fetch_closes_the_shared_page(monkeypatch, name):
    lookup = LOOKUPS[name]
    error = RuntimeError("fetch failed")
    monkeypatch.setattr(commands, lookup.fetch, MagicMock(side_effect=error))
    session = MagicMock()

    with pytest.raises(RuntimeError) as raised:
        lookup.run(session)

    assert raised.value is error
    session.new_page.return_value.close.assert_called_once_with()
    session.stop.assert_not_called()


@pytest.mark.parametrize("name", LOOKUPS)
def test_successful_fetch_closes_the_shared_page(monkeypatch, name):
    lookup = LOOKUPS[name]
    fetch = MagicMock(return_value=lookup.result)
    monkeypatch.setattr(commands, lookup.fetch, fetch)
    session = MagicMock()

    lookup.run(session)

    fetch.assert_called_once()
    session.new_page.return_value.close.assert_called_once_with()
    session.stop.assert_not_called()


def test_unknown_atis_airport_closes_the_shared_page():
    session = MagicMock()

    commands.do_atis_lookup("ZZZ", headless_session=session)

    session.new_page.return_value.close.assert_called_once_with()
    session.stop.assert_not_called()


def test_routes_are_displayed_after_the_page_is_closed(monkeypatch):
    order = MagicMock()
    session = MagicMock()
    order.attach_mock(session.new_page.return_value.close, "close")
    order.attach_mock(commands.display_routes, "display")
    monkeypatch.setattr(commands, "search_routes", MagicMock())

    commands.do_route_lookup("SFO", "LAX", headless_session=session)

    assert [call[0] for call in order.mock_calls] == ["close", "display"]


@pytest.mark.parametrize("name", OWN_SESSION_LOOKUPS)
def test_failed_fetch_closes_the_page_then_its_own_session(monkeypatch, name):
    lookup = LOOKUPS[name]
    monkeypatch.setattr(commands, lookup.fetch, MagicMock(side_effect=RuntimeError))
    session = commands.BrowserSession.return_value
    order = MagicMock()
    order.attach_mock(session.new_page.return_value.close, "close")
    order.attach_mock(session.stop, "stop")

    with pytest.raises(RuntimeError):
        lookup.run(None)

    assert [call[0] for call in order.mock_calls] == ["close", "stop"]
