"""Tests for how interactive mode reads options, and what 'xfer' and 'flow' refuse."""

from __future__ import annotations

from pathlib import Path

import pytest

from zoa_ref import interactive
from zoa_ref.cli_utils import parse_interactive_args
from zoa_ref.interactive import match_command


def _run(query: str) -> None:
    matched = match_command(query)
    assert matched is not None
    handler, args, needs_context = matched
    assert not needs_context
    handler(args)


@pytest.mark.parametrize("args", ["--flow=SJCE", "-fSJCE", "-f SJCE", "--flow SJCE"])
def test_option_takes_an_attached_value(args: str):
    parsed = parse_interactive_args(
        f"grove {args} SJC", option_defs={"flow": ("-f", "--flow")}
    )
    assert parsed.options == {"flow": "SJCE"}
    assert parsed.positional == ["grove", "SJC"]
    assert parsed.unknown == []


def test_repeated_option_keeps_every_value_and_answers_with_the_last():
    parsed = parse_interactive_args(
        "grove -f SFOE SJC --flow=SMFN -fRNON", option_defs={"flow": ("-f", "--flow")}
    )
    assert parsed.option_values == {"flow": ["SFOE", "SMFN", "RNON"]}
    assert parsed.options == {"flow": "RNON"}


@pytest.mark.parametrize("word", ["--flwo", "--flows=SJCE", "-x", "--entry=1", "-ef"])
def test_unknown_dash_words_are_collected(word: str):
    parsed = parse_interactive_args(
        f"grove {word} SJC",
        flag_defs={"entry": ("-e", "--entry")},
        option_defs={"flow": ("-f", "--flow")},
    )
    assert parsed.unknown == [word]
    assert parsed.options == {}
    assert parsed.flags == {}
    assert parsed.positional == ["grove", "SJC"]


@pytest.mark.parametrize("flow", ["--flow=SJCE", "-fSJCE", "-f SJCE"])
def test_xfer_uses_the_flow_in_every_form(
    flow: str, capsys: pytest.CaptureFixture[str]
):
    _run(f"xfer grove SJC J {flow}")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Licke 1L (SJCE), 2,000, RV to SJC 12R Localizer")
    assert lines[-1] == "Flows: SFOW SJCE SMFS RNOS"


def test_xfer_combines_repeated_flows(capsys: pytest.CaptureFixture[str]):
    _run("flow SFOW SMFS RNOS")
    capsys.readouterr()
    _run("xfer morgan SFO J --flow SFOE,SMFN")
    joined = capsys.readouterr()
    _run("xfer morgan SFO J -f SFOE -f SMFN")
    repeated = capsys.readouterr()
    assert repeated == joined
    assert repeated.out.splitlines()[-1] == "Flows: SFOE SMFN RNOS"


def test_xfer_refuses_repeated_flows_that_cant_run_together(
    capsys: pytest.CaptureFixture[str],
):
    _run("xfer morgan SFO J -f SFOE -f SFOW")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "can't run together" in captured.err


@pytest.mark.parametrize(
    ("query", "word"),
    [
        ("xfer grove SJC J --flwo SJCE", "--flwo"),
        ("xfer grove SJC --flwo=SJCE", "--flwo=SJCE"),
        ("flow --reset", "--reset"),
        ("flow SFOE --reset", "--reset"),
    ],
)
def test_unknown_option_is_refused(
    query: str, word: str, capsys: pytest.CaptureFixture[str], nct_flows_file: Path
):
    _run(query)
    captured = capsys.readouterr()
    assert captured.err == f"Unknown option '{word}'.\n"
    assert captured.out == ""
    assert not nct_flows_file.exists()


def test_help_wins_over_an_unknown_option(capsys: pytest.CaptureFixture[str]):
    _run("xfer --flwo --help")
    captured = capsys.readouterr()
    assert "Usage:" in captured.out
    assert captured.err == ""


def test_other_handlers_ignore_an_unknown_option(monkeypatch: pytest.MonkeyPatch):
    looked_up: list[list[str]] = []
    monkeypatch.setattr(interactive, "do_metar_lookup", looked_up.append)
    _run("metar SFO --wide")
    assert looked_up == [["SFO"]]


@pytest.mark.parametrize("args", ["-zoom 5 SFO", "--zoom=wide SFO", "-z wide SFO"])
def test_vr_refuses_a_zoom_that_is_no_number(
    args: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    opened: list[object] = []
    monkeypatch.setattr(
        interactive, "do_vatsim_radar", lambda *seen: opened.append(seen)
    )
    interactive._handle_vr_interactive(args)
    assert opened == []
    assert "--zoom" in capsys.readouterr().err


def test_chart_refuses_a_rotation_that_is_no_number(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    opened: list[object] = []
    monkeypatch.setattr(
        interactive, "do_chart_lookup", lambda *seen, **_: opened.append(seen)
    )
    context = interactive.InteractiveContext(None, None, use_playwright=False)
    interactive._handle_chart_interactive("OAK CNDEL5 --rotate=left", context)
    assert opened == []
    assert "--rotate" in capsys.readouterr().err
