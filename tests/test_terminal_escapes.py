"""Terminal escape codes go to a terminal only, never into piped output."""

from __future__ import annotations

import io

import pytest

from zoa_ref.cli_utils import reset_terminal_state, set_console_title


class FakeStdout(io.StringIO):
    """A stdout that says whether it is a terminal."""

    def __init__(self, tty: bool) -> None:
        super().__init__()
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


CALLS = [
    (lambda: set_console_title("ZOA Ref CLI"), "\033]0;ZOA Ref CLI\007"),
    (reset_terminal_state, "\033[?1004l"),
]


@pytest.mark.parametrize(("call", "_sequence"), CALLS, ids=["title", "reset"])
def test_piped_output_gets_nothing(monkeypatch, call, _sequence):
    stdout = FakeStdout(tty=False)
    monkeypatch.setattr("sys.stdout", stdout)
    call()
    assert stdout.getvalue() == ""


@pytest.mark.parametrize(("call", "sequence"), CALLS, ids=["title", "reset"])
def test_terminal_gets_the_sequence(monkeypatch, call, sequence):
    stdout = FakeStdout(tty=True)
    monkeypatch.setattr("sys.stdout", stdout)
    call()
    assert stdout.getvalue() == sequence
