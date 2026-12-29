"""Tests for how interactive mode finds a command's handler."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest

from zoa_ref import interactive
from zoa_ref.cli_utils import InteractiveContext
from zoa_ref.interactive import INTERACTIVE_COMMANDS, interactive_mode, match_command

SPACED = [prefix for prefix in INTERACTIVE_COMMANDS if prefix.endswith(" ")]
UNSPACED = [prefix for prefix in INTERACTIVE_COMMANDS if not prefix.endswith(" ")]


class _NoSession:
    """A browser session or page that fails the test when a handler touches it."""

    def __getattr__(self, name: str):
        raise AssertionError(f"used the browser: {name}")


@pytest.fixture()
def ctx() -> InteractiveContext:
    no_session: Any = _NoSession()
    return InteractiveContext(
        headless_session=no_session, codes_page=no_session, use_playwright=False
    )


@pytest.fixture()
def type_lines(monkeypatch: pytest.MonkeyPatch) -> Callable[..., MagicMock]:
    """Run the interactive loop over typed lines and return the chart lookup it called."""

    def run(*lines: str) -> MagicMock:
        chart = MagicMock()
        typed = iter([*lines, "quit"])
        context = MagicMock(hotkey_manager=None, visible_session=None)
        monkeypatch.setattr(interactive, "_handle_chart_interactive", chart)
        monkeypatch.setattr(
            interactive, "_start_interactive", lambda _playwright: (context, None)
        )
        monkeypatch.setattr(
            interactive, "prompt_with_history", lambda _session: next(typed)
        )
        interactive_mode()
        return chart

    return run


def test_flow_is_registered():
    assert "flow " in SPACED


@pytest.mark.parametrize("prefix", SPACED)
def test_bare_word_matches_with_empty_arguments(prefix: str):
    handler, _, needs_context = INTERACTIVE_COMMANDS[prefix]
    word = prefix.strip()
    assert match_command(word) == (handler, "", needs_context)
    assert match_command(word.upper()) == (handler, "", needs_context)


@pytest.mark.parametrize("prefix", SPACED)
def test_arguments_keep_their_case(prefix: str):
    handler, _, needs_context = INTERACTIVE_COMMANDS[prefix]
    assert match_command(f"{prefix}Abc dEf") == (handler, "Abc dEf", needs_context)


@pytest.mark.parametrize("prefix", UNSPACED)
def test_prefix_without_a_space_still_matches_any_continuation(prefix: str):
    handler, _, needs_context = INTERACTIVE_COMMANDS[prefix]
    assert match_command(prefix) == (handler, "", needs_context)
    assert match_command(f"{prefix} SFO") == (handler, " SFO", needs_context)
    assert match_command(f"{prefix}x") == (handler, "x", needs_context)


@pytest.mark.parametrize(
    ("query", "prefix", "args"),
    [
        ("zoa flow", "flow ", ""),
        ("ZOA flow", "flow ", ""),
        ("zoa  flow SFOE", "flow ", "SFOE"),
        ("zoa xfer morgan SFO J", "xfer ", "morgan SFO J"),
        ("zoa atis SFO", "atis", " SFO"),
    ],
)
def test_leading_zoa_is_dropped_before_a_command(query: str, prefix: str, args: str):
    handler, _, needs_context = INTERACTIVE_COMMANDS[prefix]
    assert match_command(query) == (handler, args, needs_context)


@pytest.mark.parametrize(
    "query",
    [
        *("flows", "meals", "xfe", "OAK CNDEL5", "OAK flow"),
        *("zoa", "zoa cndel5", "zoa flows", "zoaflow", "zoa zoa flow"),
        *("zoa sop 2-2", "ZOA proc 2-2", "zoa sop"),
    ],
)
def test_other_words_match_no_command(query: str):
    assert match_command(query) is None


@pytest.mark.parametrize("prefix", SPACED)
def test_handler_prints_something_for_empty_arguments(
    prefix: str, ctx: InteractiveContext, capsys: pytest.CaptureFixture[str]
):
    handler, _, needs_context = INTERACTIVE_COMMANDS[prefix]
    if needs_context:
        handler("", ctx)
    else:
        handler("")
    assert capsys.readouterr().out.strip()


@pytest.mark.parametrize("query", ["mea", "xfer", "flow", "zoa flow"])
def test_loop_runs_a_bare_command_word(query: str, type_lines):
    type_lines(query).assert_not_called()


@pytest.mark.parametrize("query", ["flows", "meals", "zoa", "zoa cndel5"])
def test_loop_looks_up_a_chart_for_other_words(query: str, type_lines):
    chart = type_lines(query)
    assert [call.args[0] for call in chart.call_args_list] == [query]


@pytest.mark.parametrize(
    ("query", "sop_args"),
    [
        ("zoa sop 2-2", "zoa 2-2"),
        ("ZOA proc 2-2", "ZOA 2-2"),
        ("zoa sop", "zoa"),
        ("OAK sop 2-2", "OAK 2-2"),
    ],
)
def test_loop_looks_up_a_facilitys_sop(
    query: str, sop_args: str, type_lines, monkeypatch: pytest.MonkeyPatch
):
    sop = MagicMock()
    monkeypatch.setattr(interactive, "_handle_sop_interactive", sop)
    monkeypatch.setitem(INTERACTIVE_COMMANDS, "sop ", (sop, 4, True))
    monkeypatch.setitem(INTERACTIVE_COMMANDS, "proc ", (sop, 5, True))
    type_lines(query).assert_not_called()
    assert [call.args[0] for call in sop.call_args_list] == [sop_args]
