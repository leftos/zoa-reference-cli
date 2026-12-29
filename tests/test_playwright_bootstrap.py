"""Tests for deciding whether the downloaded Chromium is complete."""

from __future__ import annotations

from pathlib import Path

import pytest

from zoa_ref import playwright_bootstrap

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
