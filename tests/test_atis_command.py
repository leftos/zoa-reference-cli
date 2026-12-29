"""The word "all" asks for every ATIS, from the command line and interactive mode."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from zoa_ref.cli import main
from zoa_ref.interactive import _handle_atis_interactive


@pytest.fixture
def fetches(monkeypatch) -> SimpleNamespace:
    """Replace the browser and the ATIS fetches, keeping what was asked for."""
    fakes = SimpleNamespace(
        all=MagicMock(return_value=None), one=MagicMock(return_value=None)
    )
    monkeypatch.setattr("zoa_ref.commands.BrowserSession", MagicMock())
    monkeypatch.setattr("zoa_ref.commands.fetch_all_atis", fakes.all)
    monkeypatch.setattr("zoa_ref.commands.fetch_atis", fakes.one)
    monkeypatch.setattr("zoa_ref.commands.record_airport", MagicMock())
    monkeypatch.setattr("zoa_ref.cli.set_console_title", MagicMock())
    monkeypatch.setattr("zoa_ref.cli.reset_terminal_state", MagicMock())
    monkeypatch.setattr("zoa_ref.cli.ensure_chromium_installed", MagicMock())
    return fakes


@pytest.mark.parametrize("word", ["all", "ALL"])
def test_command_line_all(fetches, word):
    result = CliRunner().invoke(main, ["atis", word])
    assert result.exit_code == 0, result.output
    fetches.all.assert_called_once()
    fetches.one.assert_not_called()


def test_interactive_all(fetches):
    _handle_atis_interactive("all", SimpleNamespace(headless_session=MagicMock()))
    fetches.all.assert_called_once()
    fetches.one.assert_not_called()


def test_command_line_one_airport(fetches):
    result = CliRunner().invoke(main, ["atis", "SFO"])
    assert result.exit_code == 0, result.output
    fetches.one.assert_called_once()
    assert fetches.one.call_args.args[1] == "SFO"
    fetches.all.assert_not_called()
