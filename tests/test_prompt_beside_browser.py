"""Tests for reading a prompt while the calling thread runs an event loop, as Playwright's sync API does."""

from __future__ import annotations

import asyncio
import ctypes
import itertools
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from typing import TypeVar
from unittest.mock import MagicMock
from urllib.request import urlopen

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from prompt_toolkit import PromptSession
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import PipeInput, create_pipe_input
from prompt_toolkit.output import DummyOutput

from zoa_ref import input as zoa_input
from zoa_ref import interactive
from zoa_ref.browser import BrowserSession
from zoa_ref.config import PLAYWRIGHT_BROWSERS_DIR

Prompt = tuple[PromptSession, PipeInput]
T = TypeVar("T")


@pytest.fixture
def prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Prompt]:
    monkeypatch.setattr(zoa_input, "HISTORY_FILE", tmp_path / "history")
    with (
        create_pipe_input() as pipe,
        create_app_session(input=pipe, output=DummyOutput()),
    ):
        yield zoa_input.create_prompt_session(), pipe


def _under_a_running_loop(call: Callable[[], T]) -> T:
    async def main() -> T:
        return call()

    return asyncio.run(main())


def _read(prompt: Prompt, keys: str) -> str | None:
    session, pipe = prompt
    pipe.send_text(keys)
    return _under_a_running_loop(lambda: zoa_input.prompt_with_history(session))


def test_returns_the_typed_line_while_a_loop_runs(prompt: Prompt) -> None:
    assert _read(prompt, "oak cndel5\r") == "oak cndel5"


@pytest.mark.parametrize("key", ["\x03", "\x04"], ids=["ctrl-c", "ctrl-d"])
def test_ctrl_c_and_ctrl_d_give_none(prompt: Prompt, key: str) -> None:
    assert _read(prompt, key) is None


def test_an_exception_a_key_binding_exits_with_reaches_the_caller(
    prompt: Prompt,
) -> None:
    session, _ = prompt
    assert session.key_bindings is not None

    @session.key_bindings.add("c-t")
    def fail(event) -> None:
        event.app.exit(exception=RuntimeError("binding failed"))

    with pytest.raises(RuntimeError, match="binding failed"):
        _read(prompt, "\x14")


def test_two_prompts_in_a_row(prompt: Prompt) -> None:
    assert _read(prompt, "first\r") == "first"
    assert _read(prompt, "second\r") == "second"


def test_the_typed_line_is_in_the_history(prompt: Prompt) -> None:
    _read(prompt, "descent 100 20\r")

    assert list(prompt[0].history.load_history_strings()) == ["descent 100 20"]


@pytest.fixture(scope="module")
def playwright():
    with pytest.MonkeyPatch.context() as env:
        # Only the app's startup points Playwright at where it installs Chromium.
        if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            env.setenv("PLAYWRIGHT_BROWSERS_PATH", str(PLAYWRIGHT_BROWSERS_DIR))
        with sync_playwright() as p:
            try:
                p.chromium.launch().close()
            except PlaywrightError as exc:
                pytest.skip(f"Chromium is not installed: {exc}")
            yield p


def test_prompts_beside_a_live_browser(playwright, prompt: Prompt) -> None:
    session, pipe = prompt
    browser = playwright.chromium.launch()
    page = browser.new_page()
    for line in ("one", "two", "three"):
        pipe.send_text(f"{line}\r")
        assert zoa_input.prompt_with_history(session) == line
        page.set_content(f"<title>{line}</title>")
        assert page.title() == line
    browser.close()


CHART_URL = "data:text/html,chart"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def start_session(
    playwright, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[], tuple[BrowserSession, int]]]:
    """Start headless sessions whose browser also takes orders on a local port.

    The port lets the prompt's thread close things without calling Playwright.
    """
    launch = playwright.chromium.launch
    started: list[BrowserSession] = []

    def start() -> tuple[BrowserSession, int]:
        port = _free_port()
        debugging = [f"--remote-debugging-port={port}"]
        monkeypatch.setattr(
            playwright.chromium, "launch", lambda **kw: launch(args=debugging, **kw)
        )
        session = BrowserSession(headless=True, playwright=playwright)
        session.start()
        started.append(session)
        return session, port

    yield start
    for session in started:
        session.stop()


def _devtools(port: int, path: str) -> str | None:
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/{path}", timeout=5) as reply:
            return reply.read().decode()
    except OSError:
        return None


def _wait_until(done: Callable[[], bool]) -> None:
    hang_guard = time.monotonic() + 30
    while not done():
        assert time.monotonic() < hang_guard, "hung waiting for the browser"
        time.sleep(0.01)


def _read_command_while(
    prompt: Prompt, ctx: SimpleNamespace, happen: Callable[[], None]
) -> None:
    """Read one command, running ``happen`` while the prompt waits for it."""
    session, pipe = prompt
    assert session.key_bindings is not None
    failures: list[BaseException] = []

    @session.key_bindings.add("c-t")
    def act(event) -> None:
        # prompt_toolkit would report a raise here and wait for ENTER
        try:
            happen()
        except (AssertionError, OSError) as exc:
            failures.append(exc)
        event.app.exit(result="next")

    pipe.send_text("\x14")
    assert interactive._read_command(session, ctx) == "next"
    assert not failures


@pytest.mark.parametrize("killed", ["headless_session", "visible_session"])
def test_a_browser_killed_during_the_prompt_reads_as_disconnected(
    start_session, prompt: Prompt, killed: str
) -> None:
    (headless, headless_port), (visible, visible_port) = (
        start_session(),
        start_session(),
    )
    ctx = SimpleNamespace(headless_session=headless, visible_session=visible)
    victim = getattr(ctx, killed)
    port = headless_port if victim is headless else visible_port
    pid = _browser_pid(victim)

    def kill() -> None:
        os.kill(pid, signal.SIGTERM)
        _wait_until(lambda: _devtools(port, "version") is None)

    _read_command_while(prompt, ctx, kill)

    assert not victim.is_connected


def test_a_tab_closed_during_the_prompt_is_not_reused(
    start_session, prompt: Prompt
) -> None:
    session, port = start_session()
    ctx = SimpleNamespace(headless_session=session, visible_session=None)
    page = session.new_page()
    page.goto(CHART_URL)
    cdp = page.context.new_cdp_session(page)
    target = cdp.send("Target.getTargetInfo")["targetInfo"]["targetId"]

    def close() -> None:
        _devtools(port, f"close/{target}")
        _wait_until(lambda: target not in (_devtools(port, "list") or target))

    _read_command_while(prompt, ctx, close)
    new_page, was_existing = session.get_or_create_page(CHART_URL)

    assert not was_existing
    assert new_page is not page


def test_a_quiet_prompt_leaves_the_browser_as_it_was(
    start_session, prompt: Prompt
) -> None:
    session, _ = start_session()
    ctx = SimpleNamespace(headless_session=session, visible_session=None)
    page = session.new_page()
    page.goto(CHART_URL)

    _read_command_while(prompt, ctx, lambda: None)

    assert session.is_connected
    assert session.get_or_create_page(CHART_URL) == (page, True)


def test_reading_a_command_needs_no_started_browser(prompt: Prompt) -> None:
    ctx = SimpleNamespace(headless_session=BrowserSession(), visible_session=None)

    _read_command_while(prompt, ctx, lambda: None)


def _browser_pid(session: BrowserSession) -> int:
    cdp = session._browser.new_browser_cdp_session()
    processes = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
    return next(p["id"] for p in processes if p["type"] == "browser")


def _set_frozen(pid: int, frozen: bool) -> None:
    """Suspend or resume one process, so that it answers nothing."""
    if sys.platform != "win32":
        os.kill(pid, signal.SIGSTOP if frozen else signal.SIGCONT)
        return
    handle = ctypes.windll.kernel32.OpenProcess(0x0800, False, pid)
    ntdll = ctypes.windll.ntdll
    (ntdll.NtSuspendProcess if frozen else ntdll.NtResumeProcess)(handle)
    ctypes.windll.kernel32.CloseHandle(handle)


@pytest.mark.parametrize("command", ["", "metar KOAK"], ids=["empty", "no-browser"])
def test_a_hung_browser_does_not_hold_the_command(
    start_session, prompt: Prompt, command: str
) -> None:
    session, _ = start_session()
    ctx = SimpleNamespace(headless_session=session, visible_session=None)
    pid = _browser_pid(session)
    hung: list[bool] = []

    def unhang() -> None:
        hung.append(True)
        _set_frozen(pid, False)

    prompt[1].send_text(f"{command}\r")
    guard = threading.Timer(30, unhang)
    _set_frozen(pid, True)
    try:
        guard.start()
        line = interactive._read_command(prompt[0], ctx)
    finally:
        guard.cancel()
        _set_frozen(pid, False)

    assert not hung, "hung on the suspended browser"
    assert line == command


@pytest.mark.parametrize(
    "line", ["\r", "quit\r", " Q \r", "\x04"], ids=["empty", "quit", "q", "ctrl-d"]
)
def test_no_round_trip_for_an_empty_line_or_on_the_way_out(
    prompt: Prompt, line: str
) -> None:
    ctx = SimpleNamespace(headless_session=MagicMock(), visible_session=None)
    prompt[1].send_text(line)

    interactive._read_command(prompt[0], ctx)

    ctx.headless_session.deliver_events.assert_not_called()


def test_an_interrupt_while_delivering_events_leaves(prompt: Prompt) -> None:
    ctx = SimpleNamespace(headless_session=MagicMock(), visible_session=None)
    ctx.headless_session.deliver_events.side_effect = KeyboardInterrupt
    prompt[1].send_text("metar KOAK\r")

    assert interactive._read_command(prompt[0], ctx) is None


def _interrupt_the_first_wait(
    monkeypatch: pytest.MonkeyPatch,
    first: Callable[[threading.Thread], None],
    later: Callable[[], None],
) -> list[threading.Thread]:
    """Make the caller's first wait for the prompt's thread raise KeyboardInterrupt.

    Returns:
        A list that receives the thread waited for.
    """
    join = threading.Thread.join
    waited: list[threading.Thread] = []

    def interrupting(thread: threading.Thread, timeout: float | None = None) -> None:
        if not waited:
            waited.append(thread)
            first(thread)
            raise KeyboardInterrupt
        later()
        join(thread, timeout)

    monkeypatch.setattr(threading.Thread, "join", interrupting)
    return waited


def test_an_interrupt_just_after_enter_is_no_error(
    prompt: Prompt, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, pipe = prompt
    join = threading.Thread.join
    waited = _interrupt_the_first_wait(
        monkeypatch, lambda thread: join(thread, 30), lambda: None
    )
    pipe.send_text("line\r")

    assert zoa_input.prompt_with_history(session) in (None, "line")
    assert not waited[0].is_alive()


def test_stopping_a_session_whose_browser_is_gone_raises_nothing(start_session) -> None:
    session, port = start_session()
    pid = _browser_pid(session)
    os.kill(pid, signal.SIGTERM)
    _wait_until(lambda: _devtools(port, "version") is None)

    session.stop()

    assert not session.is_connected


# Interactive mode waiting at its prompt, beside a live Playwright as in the app.
# The Windows child raises the console's Ctrl+C event itself, from a key binding,
# since that event cannot be aimed at another process group.
INTERRUPTED_CHILD = """
import ctypes, sys, threading
from pathlib import Path
from unittest.mock import MagicMock

windows = sys.platform == "win32"
if windows:
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)

from playwright.sync_api import Error, sync_playwright
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from zoa_ref import input as zoa_input, interactive
from zoa_ref.browser import BrowserSession

zoa_input.HISTORY_FILE = Path(sys.argv[1])

def run(p):
    ctx = MagicMock(hotkey_manager=None, visible_session=None)
    browser = BrowserSession(headless=True, playwright=p)
    try:
        browser.start()
        ctx.headless_session = browser
    except Error:
        pass
    session = zoa_input.create_prompt_session()

    @session.key_bindings.add("c-t")
    def interrupt(event):
        ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)

    interactive._start_interactive = lambda use_playwright: (ctx, session)
    interactive.interactive_mode()

with sync_playwright() as p:
    if windows:
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text("\\x14")
            run(p)
    else:
        run(p)
left = [t.name for t in threading.enumerate() if not t.daemon and t is not threading.main_thread()]
print("left alive:", left, flush=True)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals and terminals")
def test_sigint_at_the_prompt_says_goodbye_and_exits(tmp_path: Path) -> None:
    import pty
    import termios

    controller, terminal = pty.openpty()
    before = termios.tcgetattr(terminal)
    child = subprocess.Popen(
        [sys.executable, "-c", INTERRUPTED_CHILD, str(tmp_path / "history")],
        stdin=terminal,
        stdout=terminal,
        stderr=terminal,
        start_new_session=True,
    )
    seen = bytearray()
    hang_guard = time.monotonic() + 30

    def read_until(done: Callable[[], bool]) -> None:
        while not done():
            assert time.monotonic() < hang_guard, f"hung after {bytes(seen)!r}"
            if select.select([controller], [], [], 0.05)[0]:
                seen.extend(os.read(controller, 4096))

    try:
        read_until(lambda: b"zoa>" in seen)
        child.send_signal(signal.SIGINT)
        read_until(lambda: child.poll() is not None and b"left alive:" in seen)
        after = termios.tcgetattr(terminal)
    finally:
        child.kill()
        os.close(controller)
        os.close(terminal)

    assert b"Goodbye!" in seen
    assert b"left alive: []" in seen
    assert child.returncode == 0
    # PENDIN is the kernel's note that typed input awaits a reprint, not a mode
    after[3] &= ~termios.PENDIN
    before[3] &= ~termios.PENDIN
    assert after == before


@pytest.mark.skipif(sys.platform != "win32", reason="Windows console events")
def test_a_console_ctrl_c_at_the_prompt_says_goodbye_and_exits(tmp_path: Path) -> None:
    child = subprocess.Popen(
        [sys.executable, "-c", INTERRUPTED_CHILD, str(tmp_path / "history")],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        out, _ = child.communicate(timeout=30)
    finally:
        child.kill()

    assert "Goodbye!" in out, out
    assert "left alive: []" in out, out
    assert child.returncode == 0, out


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals and terminals")
def test_sigint_at_a_dumb_terminal_says_goodbye_and_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TERM", "dumb")

    test_sigint_at_the_prompt_says_goodbye_and_exits(tmp_path)


@pytest.mark.parametrize("term", ["xterm-256color", "dumb"])
def test_an_interrupt_while_the_prompt_runs_ends_it(
    prompt: Prompt, monkeypatch: pytest.MonkeyPatch, term: str
) -> None:
    monkeypatch.setenv("TERM", term)
    session, pipe = prompt
    assert session.key_bindings is not None
    running = threading.Event()
    session.key_bindings.add("c-t")(lambda event: running.set())
    hung: list[bool] = []

    def unhang() -> None:
        hung.append(True)
        pipe.send_text("\r")

    waited = _interrupt_the_first_wait(
        monkeypatch, lambda _: running.wait(10), lambda: None
    )
    guard = threading.Timer(10, unhang)
    pipe.send_text("\x14")
    guard.start()
    try:
        assert zoa_input.prompt_with_history(session) is None
        assert not waited[0].is_alive()
    finally:
        guard.cancel()

    assert running.is_set()
    assert not hung


def test_an_interrupt_before_the_task_exists_never_starts_the_prompt(
    prompt: Prompt, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _ = prompt
    cancelled = threading.Event()
    run = zoa_input.PromptThread._run

    def held_back(self) -> None:
        cancelled.wait(10)
        run(self)

    monkeypatch.setattr(zoa_input.PromptThread, "_run", held_back)
    prompt_async = MagicMock()
    monkeypatch.setattr(session, "prompt_async", prompt_async)
    # The caller waits again only once it has asked the prompt to end
    waited = _interrupt_the_first_wait(monkeypatch, lambda _: None, cancelled.set)

    assert zoa_input.prompt_with_history(session) is None
    assert not waited[0].is_alive()
    prompt_async.assert_not_called()


def test_a_prompt_that_ignores_its_cancel_is_left_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()

    class Deaf:
        async def prompt_async(self, message: str) -> str:
            while not release.is_set():
                with suppress(asyncio.CancelledError):
                    await asyncio.sleep(0.01)
            return message

    join = threading.Thread.join
    waited: list[threading.Thread] = []

    def interrupting(thread: threading.Thread, timeout: float | None = None) -> None:
        waited.append(thread)
        # A wait with no bound of its own would go on for ever
        if len(waited) > 100:
            release.set()
            join(thread, 10)
        raise KeyboardInterrupt

    monkeypatch.setattr(threading.Thread, "join", interrupting)
    seconds = itertools.count()
    monkeypatch.setattr(zoa_input.PromptThread, "clock", lambda self: next(seconds))

    try:
        assert zoa_input.prompt_with_history(Deaf()) is None
        assert waited[0].is_alive()
        assert waited[0].daemon
    finally:
        release.set()
        join(waited[0], 10)


STARTUP_PROBE = """
import asyncio, sys
from pathlib import Path
from unittest.mock import MagicMock

def patchable():
    loop = asyncio.BaseEventLoop
    return (asyncio.run, loop.run_until_complete, loop.run_forever, asyncio.Task)

original = patchable()

from prompt_toolkit.application import create_app_session
from prompt_toolkit.output import DummyOutput
from zoa_ref import input as zoa_input, interactive

assert patchable() == original, "importing patched asyncio"

for name in ("ChartListCache", "BrowserSession", "CodesPage",
             "ensure_chromium_installed", "_restore_saved_hotkey"):
    setattr(interactive, name, MagicMock())
interactive.HISTORY_FILE = zoa_input.HISTORY_FILE = Path(sys.argv[1])
with create_app_session(output=DummyOutput()):
    interactive._start_interactive(use_playwright=False)

assert patchable() == original, "starting interactive mode patched asyncio"
"""


def test_import_and_interactive_startup_leave_asyncio_unpatched(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", STARTUP_PROBE, str(tmp_path / "history")],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
