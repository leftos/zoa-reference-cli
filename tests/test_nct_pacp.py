"""Tests for the P-ACP lines of a handoff answer, on the packaged data."""

from __future__ import annotations

import re

import pytest
from click.testing import CliRunner, Result

from zoa_ref.display import format_pacp_lines
from zoa_ref.nct_routes import XferQuery, load_data, lookup, pacp_lines

SFOW = frozenset({"SFOW", "SMFS", "RNOS"})
SJCE = SFOW | {"SJCE"}
SFOE = frozenset({"SFOE", "SMFS", "RNOS"})
SFO10 = SFOE | {"SFO10"}
SFO19 = SFOE | {"SFO19"}


@pytest.fixture()
def run(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Invoke the command line without a browser download or the group's terminal escapes."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.setattr("zoa_ref.cli.set_console_title", lambda _title: None)
    monkeypatch.setattr("zoa_ref.cli.reset_terminal_state", lambda: None)
    from zoa_ref.cli import main

    def invoke(*args: str) -> Result:
        return CliRunner().invoke(main, ["xfer", *args])

    return invoke


def _row(
    sender: str,
    receiver: str,
    items: tuple[str, ...] = (),
    route: tuple[str, ...] = (),
) -> dict:
    return {
        "from": sender,
        "to": receiver,
        "dest_or_route": list(items),
        "route": list(route),
    }


def _found(
    rows: list[dict], target: str, chosen: frozenset[str] = SFOW
) -> list[tuple[str, int, str]]:
    query = XferQuery("any", target, "", False, False)
    return [
        (entry["sector"], entry["page"], entry["letter"])
        for entry in pacp_lines(rows, query, chosen)
    ]


def test_a_line_naming_the_other_sector_counts_from_either_side() -> None:
    assert _found([_row("Licke", "Toga")], "ZZZ") == [
        ("Licke", 25, "a"),
        ("Toga", 34, "b"),
        ("Toga", 34, "d"),
        ("Toga", 34, "f"),
        ("Toga", 34, "g"),
    ]


def test_a_line_naming_the_typed_target_counts() -> None:
    assert _found([_row("grove", "")], "hwd") == [
        ("Grove", 92, "g"),
        ("Grove", 92, "h"),
        ("Grove", 92, "i"),
        ("Grove", 92, "m"),
    ]


def test_a_line_naming_a_destination_or_route_item_counts() -> None:
    by_item = _row("Grove", "", items=("TRUKN DP",))
    by_route = _row("Grove", "", route=("Dumbarton Bridge",))
    assert _found([by_item], "ZZZ") == [("Grove", 92, "e")]
    assert _found([by_route], "ZZZ") == [("Grove", 92, "l")]


def test_an_item_all_is_no_term() -> None:
    row = _row("Richmond", "Cedar", items=("All",))
    assert ("Richmond", 106, "j") not in _found([row], "XYZ")


def test_an_item_all_others_is_no_term(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = {"sector": "Grove", "flows": [], "text": "Vector all others.", "page": 1}
    entry["letter"] = "a"
    data = {**load_data(), "pacp": [entry]}
    monkeypatch.setattr("zoa_ref.nct_routes.load_data", lambda: data)
    row = _row("Grove", "", items=("All Others",), route=("All others",))
    assert _found([row], "XYZ") == []


def test_a_target_with_its_k_counts_the_same_lines() -> None:
    short = lookup(XferQuery("seca", "SFO", "", False, False), SFOW).pacp
    assert lookup(XferQuery("seca", "KSFO", "", False, False), SFOW).pacp == short


def test_a_longer_word_does_not_hold_the_target() -> None:
    found = _found([_row("Woodside", "")], "SFO")
    assert ("Woodside", 72, "b") in found
    assert ("Woodside", 72, "i") not in found


def test_a_line_of_another_flow_is_left_out() -> None:
    found = _found([_row("Licke", "Toga")], "ZZZ", SFOE)
    assert ("Licke", 28, "a") in found
    assert ("Licke", 25, "a") not in found


@pytest.mark.parametrize(
    ("chosen", "count"), [(SFO10, 1), (SFOE, 1), (SFOW, 0), (SFO19, 0)]
)
def test_a_specific_flows_line_shows_under_it_and_plain_sfoe(
    chosen: frozenset[str], count: int
) -> None:
    row = _row("Boulder", "", items=("Oakland Center",))
    assert _found([row], "ZZZ", chosen).count(("Boulder", 53, "a")) == count


def test_sjce_keeps_the_sfow_lines() -> None:
    assert ("Woodside", 72, "b") in _found([_row("Woodside", "")], "SFO", SJCE)


def test_a_line_matched_by_two_rows_is_counted_once() -> None:
    one = _row("Licke", "Toga")
    other = _row("Licke", "", items=("Toga",))
    assert _found([one, other], "ZZZ") == _found([one], "ZZZ")


def test_no_rows_no_line() -> None:
    assert _found([], "SFO") == []
    assert lookup(XferQuery("silver", "SFO", "", False, False), SFOW).pacp == []


@pytest.mark.parametrize(
    ("args", "count"),
    [
        (("grove", "SJC", "J", "--flow", "SJCE"), 13),
        (("licke", "SFO", "J", "--flow", "SFOW"), 3),
    ],
)
def test_the_count_line(run, args: tuple[str, ...], count: int) -> None:
    lines = run(*args).stdout.splitlines()
    assert lines[-2] == f"P-ACP: {count} may apply, add --pacp to read them"


def test_one_entry_is_counted_in_the_singular(run) -> None:
    lines = run("morgan", "SFO", "J", "--flow", "SFOW").stdout.splitlines()
    assert lines[-2] == "P-ACP: 1 may apply, add --pacp to read it"


def test_pacp_prints_an_entry_without_flows(run) -> None:
    lines = run("morgan", "SFO", "J", "--flow", "SFOW", "--pacp").stdout.splitlines()
    assert lines[-2] == (
        "P-ACP Morgan c: Protect SFO/OAK departures between 12,000 and FL190 with a "
        "requested altitude above FL190. SOP §3-4 p23"
    )
    assert not any(line.startswith("P-ACP:") for line in lines)


def test_pacp_prints_an_entry_with_its_flows(run) -> None:
    result = run("grove", "SJC", "J", "--flow", "SFOW", "--pacp")
    assert (
        "P-ACP Toga (SFOW) g: Coordinate with Licke for SJC departures issued a left turn. "
        "SOP §3-8 p34" in result.stdout.splitlines()
    )


def test_an_entry_with_two_flows_joins_them() -> None:
    entry = {
        "sector": "Grove",
        "flows": ["SFOW", "OAKE"],
        "letter": "i",
        "text": "Text.",
        "section": "5-7",
        "page": 92,
    }
    query = XferQuery("grove", "SJC", "", False, True)
    answer = lookup(query, SFOW)._replace(pacp=[entry])
    assert format_pacp_lines(query, answer) == [
        "P-ACP Grove (SFOW/OAKE) i: Text. SOP §5-7 p92"
    ]


def test_interactive_takes_the_pacp_flag(capsys: pytest.CaptureFixture[str]) -> None:
    from zoa_ref.interactive import _handle_xfer_interactive

    _handle_xfer_interactive("grove SJC J --pacp -f SFOW")
    out = capsys.readouterr().out
    assert "P-ACP Toga (SFOW) g: " in out
    assert "add --pacp" not in out


def test_a_flow_that_changes_only_the_pacp_part_is_named(run) -> None:
    result = run("sutro", "PYE", "--flow", "SMFS,RNOS")
    assert result.stderr == "Bay flow not set: assuming SFOW.\n"


def _looked_up(
    sector: str,
    target: str,
    chosen: frozenset[str] = SFOW,
    entry: bool = False,
) -> list[tuple[str, int, str]]:
    query = XferQuery(sector, target, "", entry, False)
    return [
        (line["sector"], line["page"], line["letter"])
        for line in lookup(query, chosen).pacp
    ]


def test_an_airport_filed_row_ties_the_asked_sectors_line_by_target() -> None:
    assert ("Sutro", 115, "i") in _looked_up("sutro", "NTELL")


def test_an_airport_filed_row_ties_the_asked_sectors_line_by_item() -> None:
    assert ("Seca", 20, "c") in _looked_up("seca", "SERFR")


def test_a_target_is_searched_without_its_trailing_dp() -> None:
    assert ("Grove", 94, "a") in _looked_up("grove", "SFO DP", SFOE)


def test_a_target_is_searched_without_its_trailing_star() -> None:
    assert ("Boulder", 47, "d") in _looked_up("boulder", "BRIXX STAR", entry=True)


def test_an_item_is_searched_without_its_trailing_dp() -> None:
    row = _row("Richmond", "", items=("LOUPE DP",))
    assert ("Richmond", 106, "c") in _found([row], "ZZZ")


def test_a_bare_dp_or_star_item_gives_no_empty_term() -> None:
    row = _row("Sutro", "", items=("DP", "STAR", "RV"))
    found = _found([row], "ZZZ")
    texts = {
        (line["sector"], line["page"], line["letter"]): line["text"].lower()
        for line in load_data()["pacp"]
    }
    assert all(re.search(r"\b(dp|star|rv)\b", texts[key]) for key in found), found


def test_an_item_is_searched_without_its_leading_rv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = {"sector": "Grove", "flows": [], "text": "Protect MOD.", "page": 1}
    entry["letter"] = "a"
    data = {**load_data(), "pacp": [entry]}
    monkeypatch.setattr("zoa_ref.nct_routes.load_data", lambda: data)
    row = _row("Grove", "", items=("RV MOD",))
    assert _found([row], "ZZZ") == [("Grove", 1, "a")]


def test_a_complex_its_airport_and_its_alias_count_the_same_lines() -> None:
    by_complex = _looked_up("elkhorn", "Napa")
    assert {("Elkhorn", 126, "a"), ("Paradise", 131, "d")} <= set(by_complex)
    assert _looked_up("elkhorn", "APC") == by_complex
    assert _looked_up("elkhorn", "Wine Country") == by_complex


@pytest.mark.parametrize(("sector", "entry"), [("grove", True), ("zoa", False)])
def test_a_blank_sender_adds_no_sector_to_an_entry_or_zoa_lookup(
    sector: str, entry: bool
) -> None:
    row = _row("", "Area South", items=("HWD",))
    query = XferQuery(sector, "HWD", "", entry, False)
    assert pacp_lines([row], query, SFOW) == []


def test_a_line_tied_by_several_spellings_is_listed_once() -> None:
    found = _looked_up("sutro", "NTELL")
    assert len(found) == len(set(found))
