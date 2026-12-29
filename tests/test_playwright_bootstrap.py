"""Tests for deciding whether the downloaded Chromium is complete."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from zoa_ref import browser, interactive, playwright_bootstrap
from zoa_ref.cli import main

REQUIRED = ["chromium-1", "chromium_headless_shell-1"]


@pytest.fixture
def browsers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(playwright_bootstrap, "PLAYWRIGHT_BROWSERS_DIR", tmp_path)
    monkeypatch.setattr(
        playwright_bootstrap, "_required_chromium_dirs", lambda: REQUIRED
    )
    return tmp_path


def make_browser(browsers: Path, name: str, *, complete: bool) -> None:
    folder = browsers / name
    folder.mkdir()
    if complete:
        (folder / "INSTALLATION_COMPLETE").touch()


@pytest.mark.parametrize(
    ("markers", "expected"),
    [
        pytest.param([False, False], False, id="no-marker"),
        pytest.param([True, False], False, id="one-marker"),
        pytest.param([True, True], True, id="both-markers"),
    ],
)
def test_required_folders_need_the_marker(
    browsers: Path, markers: list[bool], expected: bool
):
    for name, complete in zip(REQUIRED, markers, strict=True):
        make_browser(browsers, name, complete=complete)

    assert playwright_bootstrap._chromium_already_installed() is expected


def test_missing_required_folder_is_not_installed(browsers: Path):
    make_browser(browsers, REQUIRED[0], complete=True)

    assert playwright_bootstrap._chromium_already_installed() is False


@pytest.mark.parametrize("complete", [False, True])
def test_unknown_revision_needs_a_marked_chromium_folder(
    browsers: Path, monkeypatch: pytest.MonkeyPatch, complete: bool
):
    monkeypatch.setattr(playwright_bootstrap, "_required_chromium_dirs", lambda: None)
    make_browser(browsers, "chromium-1", complete=complete)

    assert playwright_bootstrap._chromium_already_installed() is complete


@pytest.mark.parametrize(("complete", "installs"), [(False, 1), (True, 0)])
def test_ensure_installs_only_when_incomplete(
    browsers: Path, monkeypatch: pytest.MonkeyPatch, complete: bool, installs: int
):
    for name in REQUIRED:
        make_browser(browsers, name, complete=complete)
    calls: list[None] = []
    monkeypatch.setattr(
        playwright_bootstrap, "_run_playwright_install", lambda: calls.append(None)
    )
    # Set before deleting so monkeypatch restores what the function writes.
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "")
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")

    playwright_bootstrap.ensure_chromium_installed()

    assert len(calls) == installs


def test_a_command_without_a_browser_downloads_nothing(
    browsers: Path, monkeypatch: pytest.MonkeyPatch
):
    def download() -> None:
        raise AssertionError("descent needs no browser")

    monkeypatch.setattr(playwright_bootstrap, "_run_playwright_install", download)
    monkeypatch.setattr("zoa_ref.cli.set_console_title", MagicMock())
    monkeypatch.setattr("zoa_ref.cli.reset_terminal_state", MagicMock())
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "")
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")

    result = CliRunner().invoke(main, ["descent", "100", "20"])

    assert result.exit_code == 0, result.output


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the Chromium check and Playwright's start, running neither."""
    recorded: list[str] = []

    def playwright() -> MagicMock:
        recorded.append("playwright")
        return MagicMock()

    monkeypatch.setattr(browser, "sync_playwright", playwright)
    monkeypatch.setattr(
        browser,
        "ensure_chromium_installed",
        lambda: recorded.append("ensure"),
        raising=False,
    )
    return recorded


def test_session_checks_chromium_before_starting_playwright(events: list[str]):
    browser.BrowserSession(headless=True).start()

    assert events == ["ensure", "playwright"]


def test_child_session_does_not_check_chromium_again(events: list[str]):
    parent = browser.BrowserSession(headless=True, playwright=MagicMock())
    parent.start()

    parent.create_child_session()

    assert events == []


def test_ensure_called_twice_installs_once(
    browsers: Path, monkeypatch: pytest.MonkeyPatch
):
    calls: list[None] = []
    monkeypatch.setattr(
        playwright_bootstrap, "_run_playwright_install", lambda: calls.append(None)
    )
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "")
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH")

    playwright_bootstrap.ensure_chromium_installed()
    playwright_bootstrap.ensure_chromium_installed()

    assert len(calls) == 1


def test_interactive_checks_chromium_before_the_browser_step(
    monkeypatch: pytest.MonkeyPatch,
):
    class Reached(Exception):
        pass

    events: list[str] = []

    def step(label: str) -> MagicMock:
        events.append(label)
        return MagicMock()

    monkeypatch.setattr(interactive, "enable_nested_event_loops", MagicMock())
    monkeypatch.setattr(interactive, "ChartListCache", MagicMock())
    monkeypatch.setattr(interactive, "BrowserSession", MagicMock())
    monkeypatch.setattr(interactive, "CodesPage", MagicMock(side_effect=Reached))
    monkeypatch.setattr(interactive, "StartupStep", step)
    monkeypatch.setattr(
        interactive,
        "ensure_chromium_installed",
        lambda: events.append("ensure"),
        raising=False,
    )

    with pytest.raises(Reached):
        interactive._start_interactive(use_playwright=False)

    launch = events.index("Launching headless browser")
    assert events[launch - 1] == "ensure"
