"""Run a downloaded version of the app in place of the installed one.

The installed program starts here. When ~/.zoa-ref/versions/pointer.json names a usable
version, that version runs as a child process and its exit code is passed on; otherwise the
installed command runs in this process.

The app can never update its installed copy of this module, so it stays small, uses only the
standard library, and answers every doubt by running the installed command.
"""

from __future__ import annotations

import errno
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import FrameType, TracebackType
from typing import Any, NamedTuple, TextIO

PROTOCOL = 1
HANDOVER_VARIABLE = "ZOA_REF_HANDOVER"
MARKER_VARIABLE = "ZOA_REF_START_MARKER"
# These two mean something only by the start marker. 75 with the marker gone asks for a
# restart; 76 with the marker still there says that nothing ran and that this version is
# not to blame. Any other pairing is a failed start or a command's own exit code.
RESTART_EXIT_CODE = 75
NOTHING_RAN_EXIT_CODE = 76
# How a child ends when the user or the system stops it: Windows' code for Ctrl+C, and
# SIGHUP, SIGINT, SIGQUIT and SIGTERM, which subprocess reports as negative numbers.
STOPPED_FROM_OUTSIDE = frozenset({0xC000013A, -1, -2, -3, -15})
# The spawn errors that are about the program file itself: missing, unreadable or no program.
# On Windows only winerror tells: a command line that is too long has the errno and the
# exception class of a missing file.
FILE_ERRORS = (
    {2, 3, 5, 193, 216}
    if sys.platform == "win32"
    else {errno.ENOENT, errno.EACCES, errno.ENOEXEC}
)
if sys.platform == "darwin":
    # EBADEXEC, EBADARCH and EBADMACHO, which errno has on macOS but does not document.
    FILE_ERRORS |= {85, 86, 88}
MARKER_DELETE_TRIES = 5
# Between two tries of the child to delete its marker, and two looks of the parent for it.
MARKER_PAUSE_SECONDS = 0.05
MAX_POINTER_BYTES = 4096
MARKER_LIFETIME_SECONDS = 24 * 60 * 60
DISTRIBUTION = "zoa-reference-cli"
OFFICIAL_URL = "https://github.com/leftos/zoa-reference-cli"
EXECUTABLE = "zoa-reference-cli.exe" if sys.platform == "win32" else "zoa-reference-cli"


class Pointer(NamedTuple):
    """The versions to try, in order, and the installed commit they were downloaded for."""

    made_for: str
    versions: list[str]


class Run(NamedTuple):
    """A finished run: its commit (None for the installed command) and exit code.

    started is False when an interruption ended a version before its command began.
    """

    commit: str | None
    code: int
    started: bool


class Launch:
    """What one launch of the installed program knows."""

    def __init__(self, environment: dict[str, str]) -> None:
        # The user's environment, from before the installed command could change it.
        self.environment = environment
        # Versions that did not start. Their marks wait until something else has started,
        # because a fault that stops everything, such as a full disk, is not theirs.
        self.pending: list[str] = []
        # Versions this launch does not try again.
        self.given_up: set[str] = set()
        # Versions this launch has marked. One whose mark is cleared gets one more try.
        self.marked: set[str] = set()
        self.faulted = False


def main() -> None:
    """Run the command in the newest version that starts."""
    launch = Launch(dict(os.environ))
    marker = launch.environment.get(MARKER_VARIABLE)
    if marker:
        _run_as_child(marker)
        return
    while True:
        ran = _run_newest(launch)
        if not _restart_is_earned(ran, launch):
            sys.exit(ran.code)


def _run_as_child(marker: str) -> None:
    """Report the start by deleting the marker, then run the command."""
    os.environ.pop(HANDOVER_VARIABLE, None)
    del os.environ[MARKER_VARIABLE]
    from zoa_ref.cli import main as command

    # The parent runs the command elsewhere when the marker is still there, so running it
    # here too would run it twice.
    error = _delete_marker(marker)
    if error is not None:
        _say(f"could not remove the start marker: {error}")
        sys.exit(NOTHING_RAN_EXIT_CODE)
    command()


def _delete_marker(marker: str) -> OSError | None:
    """Delete the start marker, which another program may hold for a moment."""
    failure = None
    for attempt in range(MARKER_DELETE_TRIES):
        if attempt:
            time.sleep(MARKER_PAUSE_SECONDS)
        try:
            os.unlink(marker)
            return None
        except OSError as error:
            failure = error
    return failure


def _run_newest(launch: Launch) -> Run:
    """Run the first downloaded version that starts, or else the installed command."""
    try:
        ran = _run_downloaded(launch)
    except Exception as error:  # noqa: BLE001 - a fault in here must never cost the user the command
        _say(
            f"could not use the downloaded version ({error}), running the installed one."
        )
        launch.faulted = True
        ran = None
    return _run_installed(launch) if ran is None else ran


def _run_installed(launch: Launch) -> Run:
    """Run the installed command in this process; return only if it finished or asks for a restart."""
    from zoa_ref.cli import main as command

    _write_marks(launch)
    try:
        command()
    except SystemExit as stop:
        if stop.code != RESTART_EXIT_CODE:
            raise
        return Run(None, RESTART_EXIT_CODE, started=True)
    return Run(None, 0, started=True)


def _run_downloaded(launch: Launch) -> Run | None:
    """Run the first version that starts, or return None when the installed one should run."""
    pointer = _approved_pointer()
    if pointer is None:
        return None
    versions = _versions_folder()
    commits = [
        c
        for c in dict.fromkeys(pointer.versions)
        if c not in launch.given_up and _is_startable(versions, c)
    ]
    for position, commit in enumerate(commits, start=1):
        ran = _run_version(launch, versions / commit, pointer.made_for)
        if ran is not None:
            return ran
        fallback = (
            commits[position][:7]
            if position < len(commits)
            else "the installed version"
        )
        _say(f"version {commit[:7]} did not start, using {fallback}.")
    return None


def _restart_is_earned(ran: Run, launch: Launch) -> bool:
    """Return whether the run asked for a restart and there is another version to start."""
    # After a fault the installed command would run, and could ask for a restart, forever.
    if ran.code != RESTART_EXIT_CODE or not ran.started or launch.faulted:
        return False
    try:
        pointer = _approved_pointer()
        if pointer is None:
            return False
        newest = pointer.versions[0]
        if newest in {*launch.given_up, ran.commit or pointer.made_for}:
            return False
        return _is_startable(_versions_folder(), newest)
    except Exception as error:  # noqa: BLE001 - the command is done, so its exit code is all that is left to pass on
        _say(f"could not restart ({error}).")
        return False


# What may be started


def _versions_folder() -> Path:
    return Path.home() / ".zoa-ref" / "versions"


def _approved_pointer() -> Pointer | None:
    """Return the pointer when this process may hand over to the versions it names."""
    versions = _versions_folder()
    # First, so an install without a pointer pays for none of the checks below.
    pointer = read_pointer(versions)
    if pointer is None:
        return None
    if (
        HANDOVER_VARIABLE in os.environ
        or versions.resolve() in Path(sys.executable).resolve().parents
    ):
        return None
    if _has_extra_privilege() or not _is_private_folder(versions):
        return None
    return pointer if installed_identity() == pointer.made_for else None


def read_pointer(versions: Path) -> Pointer | None:
    """Return the pointer in the versions folder, or None unless it is exactly as specified."""
    try:
        with open(versions / "pointer.json", "rb") as file:
            raw = file.read(MAX_POINTER_BYTES + 1)
        if len(raw) > MAX_POINTER_BYTES:
            return None
        return _parse_pointer(json.loads(raw))
    except (OSError, ValueError, RecursionError):
        return None


def _parse_pointer(data: object) -> Pointer | None:
    if not isinstance(data, dict) or data.keys() != {
        "protocol",
        "made_for",
        "versions",
    }:
        return None
    if type(data["protocol"]) is not int or data["protocol"] != PROTOCOL:
        return None
    made_for, versions = data["made_for"], data["versions"]
    if not isinstance(versions, list) or len(versions) not in (1, 2):
        return None
    return (
        Pointer(made_for, versions)
        if all(map(_is_commit, [made_for, *versions]))
        else None
    )


def _is_commit(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def installed_identity() -> str | None:
    """Return the commit of an official standalone or uv install, or None for a checkout."""
    if getattr(sys, "frozen", False):
        return _build_commit(Path(sys.executable).resolve().parent)
    # Imported here because it is slow and only a uv install with a pointer needs it.
    from importlib.metadata import distribution

    origin = json.loads(distribution(DISTRIBUTION).read_text("direct_url.json") or "{}")
    official = (OFFICIAL_URL, f"{OFFICIAL_URL}.git")
    if not isinstance(origin, dict) or origin.get("url") not in official:
        return None
    commit = origin.get("vcs_info", {}).get("commit_id")
    return commit if _is_commit(commit) else None


def _build_commit(folder: Path) -> str | None:
    """Return the commit recorded in a build's folder, or None without a valid one."""
    try:
        text = (folder / "BUILD_COMMIT").read_text(encoding="ascii").removesuffix("\n")
    except (OSError, ValueError):
        return None
    return text if _is_commit(text) else None


def _is_startable(versions: Path, commit: str) -> bool:
    """Return whether a version is complete and has no bad mark."""
    folder = versions / commit
    if os.path.lexists(versions / "bad" / commit):
        return False
    return _build_commit(folder) == commit and (folder / EXECUTABLE).is_file()


def _has_extra_privilege() -> bool:
    """Return whether this process can do more than whoever can write the versions folder."""
    if sys.platform == "win32":
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid() == 0


def _is_private_folder(folder: Path) -> bool:
    """Return whether this is a real folder that, on POSIX, only this user can write."""
    info = os.lstat(folder)
    if not stat.S_ISDIR(info.st_mode):
        return False
    if sys.platform == "win32":
        # A junction counts as a directory; only this attribute tells it apart.
        return not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return info.st_uid == os.geteuid() and not info.st_mode & (
        stat.S_IWGRP | stat.S_IWOTH
    )


# Running a version


class SignalRelay:
    """Handles the signals that reach this process while a version runs.

    SIGINT is only recorded, because a terminal sends it to the version as well. SIGTERM and
    SIGHUP may reach this process alone, so they are passed on.
    """

    def __init__(self) -> None:
        self.received: list[int] = []
        self._unsent: list[int] = []
        self._child: subprocess.Popen[bytes] | None = None
        self._previous: dict[int, Any] = {}

    def __enter__(self) -> None:
        self._handle(signal.SIGINT, self._record)
        if sys.platform != "win32":
            self._handle(signal.SIGTERM, self._pass_on)
            self._handle(signal.SIGHUP, self._pass_on)
            # Where it is ignored, the system discards the child's exit code.
            self._previous[signal.SIGCHLD] = signal.signal(
                signal.SIGCHLD, signal.SIG_DFL
            )

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        for number, previous in self._previous.items():
            signal.signal(number, previous or signal.SIG_DFL)

    def attach(self, child: subprocess.Popen[bytes]) -> None:
        """Pass signals on to child, first those that arrived before it existed."""
        self._child = child
        for number in self._unsent:
            child.send_signal(number)

    def _handle(self, number: int, handler: Any) -> None:
        previous = signal.getsignal(number)
        # A child inherits an ignored signal, so it is ignored only where it already was.
        if previous != signal.SIG_IGN:
            signal.signal(number, handler)
            self._previous[number] = previous

    def _record(self, number: int, _: FrameType | None) -> None:
        self.received.append(number)

    def _pass_on(self, number: int, _: FrameType | None) -> None:
        self.received.append(number)
        if self._child is None:
            self._unsent.append(number)
        else:
            self._child.send_signal(number)


def _run_version(launch: Launch, folder: Path, installed: str) -> Run | None:
    """Run a version and wait for it; return None when another one should run.

    Nothing after the spawn may raise: the caller would run the command a second time.
    """
    commit = folder.name
    marker = _create_marker(folder.parent / "run")
    environment = _child_environment(launch.environment, installed, marker)
    returncode, interrupted = _spawn_and_wait(
        launch, marker, folder / EXECUTABLE, environment
    )
    started = not os.path.lexists(marker)
    _sweep_markers(marker)
    if started:
        _write_marks(launch)  # For a version that ended between two looks.
    elif interrupted or returncode in STOPPED_FROM_OUTSIDE:
        _say(
            f"stopped before version {commit[:7]} had started. If it keeps hanging, "
            f"delete {folder.parent / 'pointer.json'} to use the installed version."
        )
    else:
        launch.given_up.add(commit)
        if returncode != NOTHING_RAN_EXIT_CODE:
            launch.pending.append(commit)
        return None
    return Run(commit, _exit_code(returncode), started)


def _create_marker(folder: Path) -> Path:
    """Create the file whose deletion by the child says that its command is about to run."""
    folder.mkdir(exist_ok=True)
    marker = folder / os.urandom(16).hex()
    os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    return marker


def _child_environment(
    users: dict[str, str], installed: str, marker: Path
) -> dict[str, str]:
    """Return the user's environment, without PyInstaller's changes, plus the protocol."""
    environment = {
        name: value
        for name, value in users.items()
        if not name.startswith("_PYI_") and name != "_MEIPASS2"
    }
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        # The bootloader saves the user's value only when there was one.
        original = environment.pop("LD_LIBRARY_PATH_ORIG", None)
        environment.pop("LD_LIBRARY_PATH", None)
        if original is not None:
            environment["LD_LIBRARY_PATH"] = original
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    environment[HANDOVER_VARIABLE] = f"{PROTOCOL}:{installed}"
    environment[MARKER_VARIABLE] = str(marker)
    return environment


def _spawn_and_wait(
    launch: Launch, marker: Path, executable: Path, environment: dict[str, str]
) -> tuple[int, bool]:
    """Run a version to its end; return its raw exit code and whether a signal came.

    Where the system could not start it, the code is the one a version would exit with.
    """
    signals = SignalRelay()
    with signals:
        try:
            child = _spawn(executable, environment)
        except OSError as error:
            if signals.received:
                returncode = -signals.received[0]
            else:
                returncode = 1 if _is_about_the_file(error) else NOTHING_RAN_EXIT_CODE
        else:
            signals.attach(child)
            try:
                _mark_once_started(launch, marker, child)
            except Exception as error:  # noqa: BLE001 - the version runs, so the caller must not run another
                # The marks still pending are written when the version ends.
                _say(f"could not check whether the version started ({error}).")
            returncode = child.wait()
    return returncode, bool(signals.received)


def _mark_once_started(
    launch: Launch, marker: Path, child: subprocess.Popen[bytes]
) -> None:
    """Write the pending marks as soon as child has started.

    When it ends is too late: a marked version may have been repaired by then, and a session
    closed with its console takes this process along.

    A signal handler may call child.send_signal, which also polls, in the middle of a poll
    here. On POSIX only one of them collects the exit code, because Popen guards that with a
    lock that poll never waits for, and send_signal ignores a child that is gone.
    """
    while launch.pending and child.poll() is None:
        if os.path.lexists(marker):
            time.sleep(MARKER_PAUSE_SECONDS)
        else:
            _write_marks(launch)


def _is_about_the_file(error: OSError) -> bool:
    code = error.winerror if sys.platform == "win32" else error.errno
    return code in FILE_ERRORS


def _spawn(executable: Path, environment: dict[str, str]) -> subprocess.Popen[bytes]:
    """Start a version under the name the user typed, which its messages repeat."""
    streams = [_inheritable(stream) for stream in (sys.stdin, sys.stdout, sys.stderr)]
    _flush(sys.stdout)
    _flush(sys.stderr)
    _set_dll_folder(None)
    try:
        return subprocess.Popen(
            sys.argv,
            executable=str(executable),
            env=environment,
            stdin=streams[0],
            stdout=streams[1],
            stderr=streams[2],
            creationflags=_creation_flags(),
        )
    finally:
        # The installed command may still have to run in this process.
        _set_dll_folder(getattr(sys, "_MEIPASS", None))


def _creation_flags() -> int:
    """Return the flag that keeps a window from opening when this process has no console."""
    if sys.platform != "win32":
        return 0
    import ctypes

    # The code page of the console, 0 without one. GetConsoleWindow is also 0 for a console
    # that has no window.
    has_console = ctypes.windll.kernel32.GetConsoleCP() != 0
    return 0 if has_console else subprocess.CREATE_NO_WINDOW


def _set_dll_folder(folder: str | None) -> None:
    """Set the DLL folder that a frozen program on Windows passes on to its children."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(folder)


def _inheritable(stream: TextIO | None) -> int:
    """Return the stream's file number, or DEVNULL when it has no usable one."""
    if stream is None:
        return subprocess.DEVNULL
    try:
        number = stream.fileno()
    except (OSError, ValueError):
        return subprocess.DEVNULL
    try:
        os.fstat(number)
    except OSError as error:
        # Any other error comes from the file system of a stream that is open.
        if error.errno == errno.EBADF:
            return subprocess.DEVNULL
    return number


def _flush(stream: TextIO | None) -> None:
    """Send what this process wrote on its way before a version writes."""
    if stream is None:
        return
    try:
        stream.flush()
    except (OSError, ValueError):
        pass  # A broken stream is the command's to report.


def _exit_code(returncode: int) -> int:
    """Return the value that makes sys.exit end this process as the child ended."""
    if returncode < 0:
        return 128 - returncode
    return returncode - 2**32 if returncode >= 2**31 else returncode


def _sweep_markers(own: Path) -> None:
    """Delete this launch's marker, and those that killed launches left behind."""
    _delete(own)
    expiry = time.time() - MARKER_LIFETIME_SECONDS
    try:
        for entry in os.scandir(own.parent):
            is_marker = re.fullmatch(r"[0-9a-f]{32}", entry.name)
            if is_marker and entry.stat(follow_symlinks=False).st_mtime < expiry:
                _delete(entry.path)
    except OSError:
        pass  # A marker left behind is harmless and the next launch tries again.


def _delete(path: str | Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass  # As above: harmless, and tried again.


def _write_marks(launch: Launch) -> None:
    """Mark the versions that did not start, now that something else has."""
    for commit in launch.pending:
        # Without a mark on disk only given_up keeps the version from being tried again,
        # and a version that failed after its mark was cleared has had its second try.
        if _mark_bad(_versions_folder(), commit) and commit not in launch.marked:
            launch.marked.add(commit)
            launch.given_up.discard(commit)
    launch.pending.clear()


def _mark_bad(versions: Path, commit: str) -> bool:
    """Record that a version does not start, so later launches skip it.

    Return whether its mark was written, now or before.
    """
    mark = versions / "bad" / commit
    try:
        mark.parent.mkdir(exist_ok=True)
        os.close(os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError:
        # Without a mark, the next launch fails once more and marks it then.
        return os.path.lexists(mark)
    return True


def _say(message: str) -> None:
    """Print one line on stderr, if there is one."""
    if sys.stderr is None:
        return  # print() would fall back to stdout.
    try:
        print(f"zoa: {message}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # A closed stderr must not stop the fallback.
