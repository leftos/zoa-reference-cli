"""Tests for the stored NCT flows and the 'flow' command."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner, Result
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from zoa_ref.autocomplete import ZoaCompleter
from zoa_ref.commands import do_flow, do_xfer_lookup, resolve_xfer_flows
from zoa_ref.flow_setting import FlowSettingError, describe_age, load_flow_setting
from zoa_ref.nct_routes import DEFAULT_FLOWS, FLOW_ORDER, FlowError, XferQuery, lookup

NOW = datetime(2026, 3, 10, 18, 0, tzinfo=timezone.utc)
STORED = frozenset({"SFOW", "OAKE", "SMFS", "RNOS"})
FRESH = timedelta(hours=12)
OLD = timedelta(days=2, hours=5)
THREE_DAYS = timedelta(days=3)
NOT_SET_LINE = "Flow not set: assuming SFOW, SMFS, RNOS."
OLD_LINE = "Flows were set 2 days ago. Change them with: zoa flow"
OLD_BAY_AND_RENO_LINE = (
    "Bay and Reno flows were set 2 days ago. Change them with: zoa flow"
)
BAY_LINE = "Bay flow not set: assuming SFOW."
SACRAMENTO_LINE = "Sacramento flow not set: assuming SMFS."
RENO_LINE = "Reno flow not set: assuming RNOS."
MORGAN = ("xfer", "morgan", "SFO", "J")


@pytest.fixture(autouse=True)
def _fixed_time(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("zoa_ref.flow_setting.current_time", lambda: NOW)


@pytest.fixture()
def zoa(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Invoke the command line without a browser download or the group's terminal escapes."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.setattr("zoa_ref.cli.set_console_title", lambda _title: None)
    monkeypatch.setattr("zoa_ref.cli.reset_terminal_state", lambda: None)
    from zoa_ref.cli import main

    def invoke(*args: str) -> Result:
        return CliRunner().invoke(main, list(args))

    return invoke


def _write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def _area(flows: list[str], set_at: datetime = NOW) -> dict:
    return {"flows": flows, "set_at": set_at.isoformat()}


STORED_AREAS = {
    "bay": _area(["SFOW", "OAKE"]),
    "sacramento": _area(["SMFS"]),
    "reno": _area(["RNOS"]),
}


def _set_flows(text: str, age: timedelta, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run 'flow' as it would have run some time ago."""
    with monkeypatch.context() as earlier:
        earlier.setattr("zoa_ref.flow_setting.current_time", lambda: NOW - age)
        assert do_flow(text)


def _store(age: timedelta, monkeypatch: pytest.MonkeyPatch) -> None:
    """Store the STORED flows, every area set some time ago."""
    _set_flows("SFOW OAKE SMFS RNOS", age, monkeypatch)


def _content(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_no_file_is_no_setting():
    assert load_flow_setting() == {}


def test_setting_every_area_writes_each_with_its_time(nct_flows_file: Path):
    assert do_flow("SFOW OAKE SMFS RNOS")
    assert _content(nct_flows_file) == STORED_AREAS


def test_setting_again_replaces_the_file_and_leaves_no_temporary(nct_flows_file: Path):
    assert do_flow("SFOW OAKE SMFS RNOS")
    assert do_flow("SFOE SMFN RNON")
    assert _content(nct_flows_file) == {
        "bay": _area(["SFOE"]),
        "sacramento": _area(["SMFN"]),
        "reno": _area(["RNON"]),
    }
    lock = nct_flows_file.with_name("nct_flows.lock")
    assert set(nct_flows_file.parent.iterdir()) == {nct_flows_file, lock}


def test_setting_time_is_utc(nct_flows_file: Path):
    local = NOW.astimezone(timezone(timedelta(hours=-7)))
    _write(nct_flows_file, json.dumps(STORED_AREAS | {"bay": _area(["SFOE"], local)}))
    set_at = load_flow_setting()["bay"].set_at
    assert set_at == NOW
    assert set_at.tzinfo is timezone.utc


@pytest.mark.parametrize("areas", [["bay"], ["reno"], ["bay", "sacramento"]])
def test_a_file_with_some_areas_is_valid(nct_flows_file: Path, areas: list[str]):
    _write(nct_flows_file, json.dumps({area: STORED_AREAS[area] for area in areas}))
    assert list(load_flow_setting()) == areas


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"\xff\xfe",
        "[]",
        "{}",
        json.dumps({"flows": sorted(STORED), "set_at": NOW.isoformat()}),
        json.dumps(STORED_AREAS | {"fresno": _area(["RNOS"])}),
        json.dumps({"reno": _area(["RNOS", "RNON"])}),
        json.dumps(STORED_AREAS | {"bay": ["SFOW"]}),
        json.dumps(STORED_AREAS | {"bay": {"set_at": NOW.isoformat()}}),
        json.dumps(STORED_AREAS | {"bay": {"flows": ["SFOW"]}}),
        json.dumps(STORED_AREAS | {"bay": {**_area([]), "flows": "SFOW"}}),
        json.dumps(STORED_AREAS | {"bay": {**_area([]), "flows": [["SFOW"]]}}),
        json.dumps(STORED_AREAS | {"bay": _area(["SFOE", "OAKE"])}),
        json.dumps(STORED_AREAS | {"bay": _area([])}),
        json.dumps(STORED_AREAS | {"reno": _area(["RNOS", "RNON"])}),
        json.dumps(
            STORED_AREAS | {"bay": _area(["SFOW", "SMFS"]), "sacramento": _area([])}
        ),
        json.dumps(STORED_AREAS | {"bay": {"flows": ["SFOW"], "set_at": 5}}),
        json.dumps(STORED_AREAS | {"bay": {"flows": ["SFOW"], "set_at": "yesterday"}}),
        json.dumps(
            STORED_AREAS | {"bay": {"flows": ["SFOW"], "set_at": "2026-03-10T18:00:00"}}
        ),
        json.dumps(
            STORED_AREAS
            | {"bay": {"flows": ["SFOW"], "set_at": "0001-01-01T00:00:00+05:00"}}
        ),
    ],
)
def test_unusable_setting_names_the_file(nct_flows_file: Path, content: str | bytes):
    _write(nct_flows_file, content)
    with pytest.raises(FlowSettingError) as caught:
        load_flow_setting()
    path, _, reason = str(caught.value).partition(f"{nct_flows_file}: ")
    assert path == ""
    assert reason


def test_unreadable_setting_names_the_file(nct_flows_file: Path):
    nct_flows_file.mkdir(parents=True)
    with pytest.raises(FlowSettingError) as caught:
        load_flow_setting()
    assert str(nct_flows_file) in str(caught.value)


def _unusable_line(path: Path) -> str:
    return (
        f"Can't use the stored flows: {path}: it isn't a JSON object. "
        "Set them again with: zoa flow SFOW SMFS RNOS"
    )


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(hours=-3), "just now"),
        (timedelta(0), "just now"),
        (timedelta(seconds=59), "just now"),
        (timedelta(minutes=1), "1 minute ago"),
        (timedelta(minutes=1, seconds=59), "1 minute ago"),
        (timedelta(minutes=2), "2 minutes ago"),
        (timedelta(minutes=59, seconds=59), "59 minutes ago"),
        (timedelta(hours=1), "1 hour ago"),
        (timedelta(hours=1, minutes=59), "1 hour ago"),
        (timedelta(hours=2), "2 hours ago"),
        (timedelta(hours=47, minutes=59), "47 hours ago"),
        (timedelta(hours=48), "2 days ago"),
        (timedelta(days=3, hours=23), "3 days ago"),
    ],
)
def test_describe_age(age: timedelta, expected: str):
    assert describe_age(NOW - age, NOW) == expected


@pytest.mark.parametrize("typed", [None, "", ","])
def test_lookup_with_nothing_typed_or_stored_assumes(typed: str | None):
    assert resolve_xfer_flows(typed) == (DEFAULT_FLOWS, [NOT_SET_LINE], [])


@pytest.mark.parametrize("typed", [None, ","])
@pytest.mark.parametrize(
    ("age", "notices"),
    [
        (timedelta(hours=-1), []),
        (FRESH, []),
        (
            FRESH + timedelta(seconds=1),
            ["Flows were set 12 hours ago. Change them with: zoa flow"],
        ),
        (OLD, [OLD_LINE]),
    ],
)
def test_lookup_with_nothing_typed_uses_the_stored_flows(
    typed: str | None,
    age: timedelta,
    notices: list[str],
    monkeypatch: pytest.MonkeyPatch,
):
    _store(age, monkeypatch)
    assert resolve_xfer_flows(typed) == (STORED, notices, [])


def test_lookup_with_some_areas_typed_and_none_stored_takes_the_defaults():
    flows = {"SFOW", "SMFN", "RNOS"}
    assert resolve_xfer_flows("SMFN") == (flows, [], ["bay", "reno"])


@pytest.mark.parametrize(
    ("age", "notices"), [(FRESH, []), (OLD, [OLD_BAY_AND_RENO_LINE])]
)
def test_lookup_with_some_areas_typed_keeps_the_other_stored_flows(
    age: timedelta, notices: list[str], monkeypatch: pytest.MonkeyPatch
):
    _store(age, monkeypatch)
    flows = {"SFOW", "OAKE", "SMFN", "RNOS"}
    assert resolve_xfer_flows("SMFN") == (flows, notices, [])


@pytest.mark.parametrize(
    ("typed", "flows", "notices"),
    [
        (
            None,
            {"SFOE", "SMFN", "RNOS"},
            ["Bay and Reno flows were set 3 days ago. Change them with: zoa flow"],
        ),
        (
            "SFOW",
            {"SFOW", "SMFN", "RNOS"},
            ["Reno flow was set 3 days ago. Change it with: zoa flow"],
        ),
        ("SFOW,RNOS", {"SFOW", "SMFN", "RNOS"}, []),
        ("SFOW,SMFS,RNOS", {"SFOW", "SMFS", "RNOS"}, []),
    ],
)
def test_lookup_age_names_the_old_areas_it_took_from_the_file(
    typed: str | None,
    flows: set[str],
    notices: list[str],
    monkeypatch: pytest.MonkeyPatch,
):
    _set_flows("SFOE SMFS RNOS", THREE_DAYS, monkeypatch)
    assert do_flow("SMFN")
    assert resolve_xfer_flows(typed) == (flows, notices, [])


@pytest.mark.parametrize(
    ("typed", "line"),
    [
        (None, "Flows were set 3 days ago. Change them with: zoa flow"),
        (
            "SMFS",
            "Bay and Reno flows were set 3 days ago. Change them with: zoa flow",
        ),
        ("SFOW,SMFS", "Reno flow was set 2 days ago. Change it with: zoa flow"),
    ],
)
def test_lookup_age_is_the_oldest_of_the_areas_named(
    typed: str | None, line: str, monkeypatch: pytest.MonkeyPatch
):
    _set_flows("SFOE SMFN", THREE_DAYS, monkeypatch)
    _set_flows("RNON", OLD, monkeypatch)
    assert resolve_xfer_flows(typed)[1] == [line]


def test_lookup_with_every_area_typed_ignores_an_old_setting(
    monkeypatch: pytest.MonkeyPatch,
):
    _store(OLD, monkeypatch)
    assert resolve_xfer_flows("SFOE,SMFN,RNON") == ({"SFOE", "SMFN", "RNON"}, [], [])


def test_lookup_with_every_area_typed_never_reads_the_file(nct_flows_file: Path):
    _write(nct_flows_file, "[]")
    assert resolve_xfer_flows("SFOE,SMFN,RNON") == ({"SFOE", "SMFN", "RNON"}, [], [])


def test_lookup_with_an_unusable_file_says_so(nct_flows_file: Path):
    _write(nct_flows_file, "[]")
    unusable = _unusable_line(nct_flows_file)
    assert resolve_xfer_flows(None) == (DEFAULT_FLOWS, [unusable, NOT_SET_LINE], [])
    flows = {"SFOW", "SMFN", "RNOS"}
    assert resolve_xfer_flows("SMFN") == (flows, [unusable], ["bay", "reno"])


def test_lookup_refuses_flows_that_cant_run_together():
    assert do_flow("SFOW OAKE")
    with pytest.raises(FlowError):
        resolve_xfer_flows("SFOE OAKE")


def test_xfer_prints_the_age_on_stderr_and_the_stored_flows(
    zoa, monkeypatch: pytest.MonkeyPatch
):
    _store(OLD, monkeypatch)
    result = zoa("xfer", "morgan", "SFO", "J")
    assert result.exit_code == 0
    assert result.stderr == f"{OLD_LINE}\n"
    assert result.stdout.splitlines()[-1] == "Flows: SFOW OAKE SMFS RNOS"


@pytest.mark.parametrize(
    ("stored", "query", "lines"),
    [
        ("", MORGAN, [NOT_SET_LINE]),
        ("SMFN", MORGAN, [BAY_LINE]),
        ("SFOE", MORGAN, []),
        ("SFOE", ("xfer", "elkhorn", "SAC"), [SACRAMENTO_LINE]),
        ("SFOE SMFS", ("xfer", "silver", "RNO"), [RENO_LINE]),
        ("RNOS", ("xfer", "paradise", "SFO"), [BAY_LINE, SACRAMENTO_LINE]),
        ("", (*MORGAN, "--flow", "RNON"), [BAY_LINE]),
        ("", (*MORGAN, "--flow", "SFOW"), []),
        ("SMFS", (*MORGAN, "--flow", "SFOE"), []),
        ("SFOW SMFS RNOS", MORGAN, []),
        ("SFOW SMFS RNOS", ("xfer", "elkhorn", "SAC"), []),
        ("SFOW SMFS RNOS", ("xfer", "silver", "RNO"), []),
    ],
)
def test_xfer_names_an_assumed_flow_that_matters(
    zoa, stored: str, query: tuple[str, ...], lines: list[str]
):
    if stored:
        assert zoa("flow", *stored.split()).exit_code == 0
    result = zoa(*query)
    assert result.exit_code == 0
    assert result.stderr.splitlines() == lines


def test_xfer_names_the_bay_after_a_set_over_a_broken_file(zoa, nct_flows_file: Path):
    _write(nct_flows_file, "{")
    assert zoa("flow", "SMFN").exit_code == 0
    assert _content(nct_flows_file) == {"sacramento": _area(["SMFN"])}
    assert zoa(*MORGAN).stderr == f"{BAY_LINE}\n"


def test_xfer_names_only_the_old_area(zoa, monkeypatch: pytest.MonkeyPatch):
    _set_flows("RNOS", THREE_DAYS, monkeypatch)
    assert do_flow("SFOW")
    assert zoa(*MORGAN).stderr == (
        "Reno flow was set 3 days ago. Change it with: zoa flow\n"
    )


@pytest.mark.parametrize(
    ("stored", "typed", "count"),
    [
        ("", None, 1),
        ("SFOW SMFS RNOS", None, 1),
        ("SFOW", "SMFS,RNOS", 1),
        ("SFOW", "SMFS", 2),
        ("", "SMFS", 8),
    ],
)
def test_xfer_looks_up_again_only_for_assumed_areas(
    stored: str, typed: str | None, count: int, monkeypatch: pytest.MonkeyPatch
):
    if stored:
        assert do_flow(stored)
    looked_up: list[object] = []
    monkeypatch.setattr(
        "zoa_ref.commands.lookup",
        lambda query, chosen: (looked_up.append(chosen), lookup(query, chosen))[1],
    )
    assert do_xfer_lookup(XferQuery("elkhorn", "SAC", "", False, False), typed)
    assert len(looked_up) == count


def test_xfer_combines_repeated_flow_options(zoa):
    assert zoa("flow", "SFOW", "SMFS", "RNOS").exit_code == 0
    joined = zoa(*MORGAN, "--flow", "SFOE,SMFN")
    repeated = zoa(*MORGAN, "--flow", "SFOE", "--flow", "SMFN")
    assert repeated.exit_code == 0
    assert repeated.stdout == joined.stdout
    assert repeated.stdout.splitlines()[-1] == "Flows: SFOE SMFN RNOS"


def test_xfer_refuses_repeated_flows_that_cant_run_together(zoa):
    result = zoa(*MORGAN, "--flow", "SFOE", "--flow", "SFOW")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "can't run together" in result.stderr


def test_flow_shows_the_setting(zoa, monkeypatch: pytest.MonkeyPatch):
    _store(timedelta(hours=3), monkeypatch)
    result = zoa("flow")
    assert result.exit_code == 0
    assert result.stdout == "Flows: SFOW OAKE SMFS RNOS (set 3 hours ago)\n"
    assert result.stderr == ""


def test_flow_shows_each_age_when_they_differ(zoa, monkeypatch: pytest.MonkeyPatch):
    _set_flows("SFOE SMFS RNOS", THREE_DAYS, monkeypatch)
    result = zoa("flow", "SMFN")
    assert result.exit_code == 0
    assert result.stdout == "Flows: SFOE SMFN RNOS\n"
    assert zoa("flow").stdout == (
        "Flows: SFOE SMFN RNOS "
        "(Bay set 3 days ago, Sacramento set just now, Reno set 3 days ago)\n"
    )


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        (
            "SMFN",
            "SFOW SMFN RNOS (Sacramento set 3 hours ago; Bay and Reno not set, assumed)",
        ),
        (
            "SFOE RNON",
            (
                "SFOE SMFS RNON "
                "(Bay set 3 hours ago, Reno set 3 hours ago; Sacramento not set, assumed)"
            ),
        ),
    ],
)
def test_flow_shows_the_areas_not_set(
    zoa, stored: str, shown: str, monkeypatch: pytest.MonkeyPatch
):
    _set_flows(stored, timedelta(hours=3), monkeypatch)
    assert zoa("flow").stdout == f"Flows: {shown}\n"


def test_flow_shows_one_age_when_the_times_differ_but_read_the_same(
    zoa, monkeypatch: pytest.MonkeyPatch
):
    _store(timedelta(hours=3, minutes=20), monkeypatch)
    _set_flows("SMFN", timedelta(hours=3), monkeypatch)
    assert zoa("flow").stdout == "Flows: SFOW OAKE SMFN RNOS (set 3 hours ago)\n"


@pytest.mark.parametrize("text", ["", " , "])
def test_flow_shows_that_none_is_set(text: str, capsys, nct_flows_file: Path):
    assert do_flow(text)
    assert capsys.readouterr().out == "Flow not set: xfer assumes SFOW, SMFS, RNOS.\n"
    assert not nct_flows_file.parent.exists()


def test_flow_cant_show_an_unusable_file(zoa, nct_flows_file: Path):
    _write(nct_flows_file, "[]")
    result = zoa("flow")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == f"{_unusable_line(nct_flows_file)}\n"


def test_flow_stores_only_the_areas_named(zoa, nct_flows_file: Path):
    result = zoa("flow", "smfn")
    assert result.exit_code == 0
    assert result.stdout == "Flows: SFOW SMFN RNOS (Bay and Reno not set, assumed)\n"
    assert _content(nct_flows_file) == {"sacramento": _area(["SMFN"])}
    result = zoa("flow", "oake")
    assert result.stdout == "Flows: SFOW OAKE SMFN RNOS (Reno not set, assumed)\n"
    assert _content(nct_flows_file) == {
        "bay": _area(["SFOW", "OAKE"]),
        "sacramento": _area(["SMFN"]),
    }


def test_flow_keeps_the_flows_and_time_of_the_areas_not_named(
    nct_flows_file: Path, monkeypatch: pytest.MonkeyPatch
):
    _store(OLD, monkeypatch)
    assert do_flow("SMFN")
    assert _content(nct_flows_file) == {
        "bay": _area(["SFOW", "OAKE"], NOW - OLD),
        "sacramento": _area(["SMFN"], NOW),
        "reno": _area(["RNOS"], NOW - OLD),
    }


def test_flow_replaces_an_unusable_file(zoa, nct_flows_file: Path):
    _write(nct_flows_file, "[]")
    result = zoa("flow", "SFOE")
    assert result.exit_code == 0
    assert result.stdout == (
        "Flows: SFOE SMFS RNOS (Sacramento and Reno not set, assumed)\n"
    )
    assert result.stderr == f"{_unusable_line(nct_flows_file)}\n"
    assert _content(nct_flows_file) == {"bay": _area(["SFOE"])}


def _leftover(path: Path, process: int, age: timedelta) -> Path:
    """Leave the temporary file of a zoa killed in the middle of a save."""
    leftover = path.with_name(f"{path.name}.{process}.tmp")
    _write(leftover, "{")
    _set_file_age(leftover, age)
    return leftover


def _set_file_age(path: Path, age: timedelta) -> None:
    changed = (NOW - age).timestamp()
    os.utime(path, (changed, changed))


def test_flow_deletes_leftover_temporaries_older_than_a_minute(nct_flows_file: Path):
    old = _leftover(nct_flows_file, 1, timedelta(seconds=61))
    recent = _leftover(nct_flows_file, 2, timedelta(seconds=59))
    other = nct_flows_file.with_name("other.1.tmp")
    _write(other, "")
    _set_file_age(other, OLD)
    assert do_flow("")
    assert old.exists()
    assert do_flow("SFOE")
    assert not old.exists()
    assert recent.exists()
    assert other.exists()


def test_flow_saves_when_a_leftover_cant_be_deleted(
    nct_flows_file: Path, caplog: pytest.LogCaptureFixture
):
    stuck = nct_flows_file.with_name(f"{nct_flows_file.name}.1.tmp")
    stuck.mkdir(parents=True)
    _set_file_age(stuck, OLD)
    with caplog.at_level(logging.WARNING):
        assert do_flow("SFOE")
    assert _content(nct_flows_file) == {"bay": _area(["SFOE"])}
    assert str(stuck) in caplog.text


@pytest.mark.parametrize("names", [("OAKE", "SFOE"), ("SFO10", "SFO19"), ("ZZZ",)])
def test_flow_refuses_and_saves_nothing(
    zoa,
    names: tuple[str, ...],
    nct_flows_file: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _store(OLD, monkeypatch)
    before = nct_flows_file.read_bytes()
    result = zoa("flow", *names)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "flow" in result.stderr
    assert nct_flows_file.read_bytes() == before


def test_flow_says_when_it_cant_save(zoa, nct_flows_file: Path):
    nct_flows_file.mkdir(parents=True)
    result = zoa("flow", "SFOE")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert f"Can't save the flows to {nct_flows_file}: " in result.stderr
    assert not list(nct_flows_file.parent.glob("*.tmp"))


def test_interactive_flow_sets_and_shows_help(capsys, nct_flows_file: Path):
    from zoa_ref.interactive import _handle_flow_interactive

    _handle_flow_interactive("SFOW, OAKE")
    assert capsys.readouterr().out == (
        "Flows: SFOW OAKE SMFS RNOS (Sacramento and Reno not set, assumed)\n"
    )
    _handle_flow_interactive("SFOE --help")
    assert "Usage:" in capsys.readouterr().out
    assert _content(nct_flows_file) == {"bay": STORED_AREAS["bay"]}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("flow ", list(FLOW_ORDER)),
        ("flow sfo1", ["SFO10", "SFO19"]),
        ("flow SFOW o", ["OAKE"]),
        ("flow SFOW OAKE rn", ["RNOS", "RNON"]),
        ("flo", ["flow"]),
    ],
)
def test_flow_completes(text: str, expected: list[str]):
    found = ZoaCompleter().get_completions(Document(text), CompleteEvent())
    assert [completion.text for completion in found] == expected
