"""Tests for the hand-over from the installed program to a downloaded version.

A version's program is replaced by this Python running a script, so each test decides what
"the downloaded version" does. Every run, the installed one included, adds a line to one log,
which shows what ran and in which order.
"""

from __future__ import annotations

import errno
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import zoa_ref.cli
from zoa_ref import handover

PYTHON = sys.executable
INSTALLED = "1" * 40
CURRENT = "c" * 40
PREVIOUS = "b" * 40
OFFICIAL_URL = "https://github.com/leftos/zoa-reference-cli"
EXECUTABLE = "zoa-reference-cli.exe" if sys.platform == "win32" else "zoa-reference-cli"
REAL_PRIVILEGE_CHECK = handover._has_extra_privilege
REAL_POPEN = subprocess.Popen
REAL_SLEEP = time.sleep
# More runs than any launch here needs, so a launch that loops fails instead of hanging.
MAX_RUNS = 10
# How long something may stay stuck before a test gives it up as hung.
HANG_GUARD_SECONDS = 120
CRASHES = [-signal.SIGSEGV, -9] if sys.platform != "win32" else [0xC0000005]
FILE_ERRORS = (
    [2, 3, 5, 193, 216]
    if sys.platform == "win32"
    else [errno.ENOENT, errno.EACCES, errno.ENOEXEC]
    + ([85, 86, 88] if sys.platform == "darwin" else [])
)
# On Windows: a bad handle, too little memory, and a command line that is too long.
OTHER_SPAWN_ERRORS = (
    [6, 8, 206]
    if sys.platform == "win32"
    else [errno.EAGAIN, errno.E2BIG, errno.EMFILE]
)

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX")

# A version that ends as one stopped with Ctrl+C does, and the exit code to pass on.
STOPPED, STOPPED_CODE = (
    ("import ctypes\nctypes.windll.kernel32.ExitProcess(0xC000013A)", -1073741510)
    if sys.platform == "win32"
    else ("os.kill(os.getpid(), 2)", 130)
)

PRELUDE = """
import json, os, sys, time
sys.argv = sys.argv[1:]  # The name the version was started under, and its arguments.
with open({log!r}, "a") as log:
    log.write({name!r} + "\\n")

def start():
    os.unlink(os.environ["ZOA_REF_START_MARKER"])

def wait_for(path):
    deadline = time.monotonic() + {guard}
    while not os.path.exists(path):
        if time.monotonic() > deadline:
            sys.exit("hung: " + path + " never appeared")
        time.sleep(0.01)

def clear(path):
    wait_for(path)
    while os.path.exists(path):
        try:
            os.unlink(path)
        except PermissionError:
            time.sleep(0.01)  # On Windows, whoever creates it may still have it open.

def point(*commits):
    with open({pointer!r}, "w") as pointer:
        json.dump(dict(protocol=1, made_for={made_for!r}, versions=commits), pointer)

"""


class Install:
    """A temporary home with downloaded versions and a stand-in installed command."""

    def __init__(self, root: Path) -> None:
        self.versions = root / ".zoa-ref" / "versions"
        self.versions.mkdir(parents=True)
        self.versions.chmod(0o755)
        self.pointer = self.versions / "pointer.json"
        self.log = root / "runs.txt"
        self.installed_code: object = 0
        # What happens just before a version is started, and the options it is started with.
        self.on_spawn: dict[str, Callable[[], object]] = {}
        self.spawned: list[dict[str, Any]] = []
        self.children: list[subprocess.Popen[bytes]] = []

    def add(self, commit: str, body: str) -> Path:
        """Add a complete version whose program is body, and return its folder."""
        folder = self.versions / commit
        folder.mkdir(exist_ok=True)
        (folder / "BUILD_COMMIT").write_bytes(f"{commit}\n".encode("ascii"))
        (folder / EXECUTABLE).touch()
        prelude = PRELUDE.format(
            log=str(self.log),
            name=commit,
            pointer=str(self.pointer),
            made_for=INSTALLED,
            guard=HANG_GUARD_SECONDS,
        )
        (folder / "version.py").write_text(
            prelude + body, encoding="utf-8", newline="\n"
        )
        return folder

    def point(self, *commits: str, made_for: str = INSTALLED) -> None:
        """Write a pointer naming commits."""
        self.pointer.write_text(
            json.dumps({"protocol": 1, "made_for": made_for, "versions": commits}),
            encoding="utf-8",
        )

    def installed_command(self) -> None:
        """Stand in for the command of the installed copy."""
        with self.log.open("a") as log:
            log.write("installed\n")
        self.stop_a_loop()
        raise SystemExit(self.installed_code)

    def spawn(
        self, args: list[str], *, executable: str | None = None, **options: Any
    ) -> subprocess.Popen[bytes]:
        """Stand in for Popen: run the script beside the version's program."""
        script = Path(executable or args[0]).with_name("version.py")
        self.spawned.append(options)
        self.stop_a_loop()
        self.on_spawn.get(script.parent.name, lambda: None)()
        child = REAL_POPEN([PYTHON, str(script), *args], **options)
        self.children.append(child)
        return child

    def stop_a_loop(self) -> None:
        if len(self.runs) > MAX_RUNS or len(self.spawned) > MAX_RUNS:
            pytest.fail(f"the launch loops: {self.runs}")

    def mark(self, commit: str) -> Path:
        """Return where the bad mark of a version is."""
        return self.versions / "bad" / commit

    @property
    def runs(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    @property
    def bad(self) -> list[str]:
        folder = self.versions / "bad"
        return sorted(os.listdir(folder)) if folder.exists() else []

    @property
    def markers(self) -> list[str]:
        folder = self.versions / "run"
        return sorted(os.listdir(folder)) if folder.exists() else []


def write_direct_url(site: Path, content: object) -> None:
    """Make the distribution found first on sys.path record this origin."""
    info = site / "zoa_reference_cli-0.1.0.dist-info"
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: zoa-reference-cli\nVersion: 0.1.0\n"
    )
    if content is not None:
        (info / "direct_url.json").write_text(json.dumps(content))


def git_origin(url: str) -> dict[str, object]:
    return {"url": url, "vcs_info": {"vcs": "git", "commit_id": INSTALLED}}


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Install:
    """A uv install from GitHub, without extra privilege, in a temporary home."""
    made = Install(tmp_path)
    write_direct_url(tmp_path / "site", git_origin(OFFICIAL_URL + ".git"))
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["zoa"])
    monkeypatch.delenv("ZOA_REF_HANDOVER", raising=False)
    monkeypatch.delenv("ZOA_REF_START_MARKER", raising=False)
    monkeypatch.setattr(zoa_ref.cli, "main", made.installed_command)
    monkeypatch.setattr(handover, "_has_extra_privilege", lambda: False)
    monkeypatch.setattr(subprocess, "Popen", made.spawn)
    return made


def launch() -> object:
    """Run the entry point and return what it exits with."""
    with pytest.raises(SystemExit) as stop:
        handover.main()
    return stop.value.code


def fail_with_a_bug(*_: object) -> None:
    raise RuntimeError("a bug")


def make_frozen(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / EXECUTABLE))


# The pointer


def test_no_pointer_runs_the_installed_command(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "start()")
    install.installed_code = 3

    assert launch() == 3
    assert install.runs == ["installed"]
    assert capfd.readouterr() == ("", "")


def test_no_pointer_never_looks_up_the_identity(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked_up: list[bool] = []
    monkeypatch.setattr(handover, "installed_identity", lambda: looked_up.append(True))

    launch()

    assert looked_up == []


def pointer_text(**changes: object) -> str:
    fields: dict[str, object] = {
        "protocol": 1,
        "made_for": INSTALLED,
        "versions": [CURRENT],
    }
    return json.dumps(fields | changes)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("not json", id="garbage"),
        pytest.param("", id="empty"),
        pytest.param("[" * 4000, id="deeply-nested"),
        pytest.param("[]", id="not-an-object"),
        pytest.param(pointer_text() + " " * 4096, id="oversized"),
        pytest.param(pointer_text(protocol=2), id="wrong-protocol"),
        pytest.param(pointer_text(protocol=True), id="boolean-protocol"),
        pytest.param(pointer_text(extra=1), id="extra-key"),
        pytest.param(
            json.dumps({"protocol": 1, "versions": [CURRENT]}), id="missing-key"
        ),
        pytest.param(pointer_text(made_for=1), id="made-for-wrong-type"),
        pytest.param(pointer_text(versions=CURRENT), id="versions-wrong-type"),
        pytest.param(pointer_text(versions=[1]), id="version-wrong-type"),
        pytest.param(pointer_text(versions=[]), id="no-versions"),
        pytest.param(
            pointer_text(versions=[CURRENT, PREVIOUS, "a" * 40]), id="three-versions"
        ),
        pytest.param(pointer_text(versions=[".."]), id="parent-folder"),
        pytest.param(
            pointer_text(versions=["../versions/" + CURRENT]), id="relative-path"
        ),
        pytest.param(pointer_text(versions=[CURRENT[:7]]), id="short-sha"),
        pytest.param(pointer_text(versions=[CURRENT.upper()]), id="uppercase-sha"),
        pytest.param(pointer_text(versions=[CURRENT + "\n"]), id="sha-with-newline"),
    ],
)
def test_an_unusable_pointer_runs_the_installed_command(
    install: Install, capfd: pytest.CaptureFixture[str], text: str
) -> None:
    install.add(CURRENT, "start()")
    install.pointer.write_text(text)

    assert handover.read_pointer(install.versions) is None
    assert launch() == 0
    assert install.runs == ["installed"]
    assert capfd.readouterr() == ("", "")


def test_a_pointer_as_specified_is_read(install: Install) -> None:
    install.point(CURRENT, PREVIOUS)

    pointer = handover.read_pointer(install.versions)

    assert pointer == (INSTALLED, [CURRENT, PREVIOUS])


def test_a_pointer_made_for_another_commit_runs_the_installed_command(
    install: Install,
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT, made_for="2" * 40)

    launch()

    assert install.runs == ["installed"]


def test_an_absolute_path_in_the_pointer_is_refused(install: Install) -> None:
    install.point(str(install.add(CURRENT, "start()")))

    assert handover.read_pointer(install.versions) is None
    launch()

    assert install.runs == ["installed"]


def test_a_directory_as_pointer_runs_the_installed_command(install: Install) -> None:
    install.add(CURRENT, "start()")
    install.pointer.mkdir()

    assert handover.read_pointer(install.versions) is None
    launch()

    assert install.runs == ["installed"]


# The identity of the installed copy


@pytest.mark.parametrize(
    "origin",
    [
        pytest.param(
            {"url": "file:///checkout", "dir_info": {"editable": True}},
            id="editable-checkout",
        ),
        pytest.param({"url": "file:///checkout", "dir_info": {}}, id="install-py"),
        pytest.param(
            {"url": "https://example.com/a.tar.gz", "archive_info": {}}, id="sdist"
        ),
        pytest.param(
            git_origin("https://github.com/someone/zoa-reference-cli"), id="fork"
        ),
        pytest.param(
            git_origin("http://github.com/leftos/zoa-reference-cli"), id="plain-http"
        ),
        pytest.param(git_origin(OFFICIAL_URL + ".git.example.com"), id="lookalike"),
        pytest.param([], id="not-an-object"),
        pytest.param(None, id="no-origin"),
    ],
)
def test_any_other_install_never_hands_over(
    install: Install, tmp_path: Path, capfd: pytest.CaptureFixture[str], origin: object
) -> None:
    site = tmp_path / "site" / "zoa_reference_cli-0.1.0.dist-info"
    (site / "direct_url.json").unlink()
    write_direct_url(tmp_path / "site", origin)
    install.add(CURRENT, "start()")
    install.point(CURRENT)

    assert handover.installed_identity() is None
    launch()

    assert install.runs == ["installed"]
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize("url", [OFFICIAL_URL, OFFICIAL_URL + ".git"])
def test_a_uv_install_from_github_hands_over(
    install: Install, tmp_path: Path, url: str
) -> None:
    write_direct_url(tmp_path / "site", git_origin(url))
    install.add(CURRENT, "start()")
    install.point(CURRENT)

    assert handover.installed_identity() == INSTALLED
    launch()

    assert install.runs == [CURRENT]


def test_a_frozen_build_with_its_commit_hands_over(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_frozen(monkeypatch, tmp_path / "app")
    (tmp_path / "app" / "BUILD_COMMIT").write_text("2" * 40 + "\n")
    install.add(CURRENT, "start()")
    install.point(CURRENT, made_for="2" * 40)

    assert handover.installed_identity() == "2" * 40
    launch()

    assert install.runs == [CURRENT]


@pytest.mark.parametrize("content", [None, "", INSTALLED[:7], INSTALLED + "\nmore\n"])
def test_a_frozen_build_without_a_valid_commit_never_hands_over(
    install: Install,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str | None,
) -> None:
    make_frozen(monkeypatch, tmp_path / "app")
    if content is not None:
        (tmp_path / "app" / "BUILD_COMMIT").write_text(content)
    install.add(CURRENT, "start()")
    install.point(CURRENT)

    assert handover.installed_identity() is None
    launch()

    assert install.runs == ["installed"]


# No second hand-over


def test_an_already_handed_over_process_runs_its_own_command(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setenv("ZOA_REF_HANDOVER", f"1:{INSTALLED}")

    launch()

    assert install.runs == ["installed"]


def test_a_downloaded_version_started_by_hand_never_hands_over(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT, made_for=PREVIOUS)
    make_frozen(monkeypatch, install.add(PREVIOUS, ""))

    launch()

    assert install.runs == ["installed"]


# Running the current version


def test_the_current_version_gets_arguments_and_streams_and_its_exit_code_passes(
    install: Install,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    install.add(
        CURRENT,
        "start()\n"
        "print(json.dumps(sys.argv[1:]))\n"
        "print(sys.stdin.read())\n"
        "print('to stderr', file=sys.stderr)\n"
        "sys.exit(7)\n",
    )
    install.point(CURRENT, PREVIOUS)
    arguments = ["chart", "two words", "", 'quo"te', "back\\slash\\"]
    monkeypatch.setattr(sys, "argv", ["zoa", *arguments])
    (tmp_path / "input.txt").write_text("typed text")

    with (tmp_path / "input.txt").open() as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        code = launch()

    captured = capfd.readouterr()
    assert code == 7
    assert captured.out.splitlines() == [json.dumps(arguments), "typed text"]
    assert captured.err.splitlines() == ["to stderr"]
    assert install.runs == [CURRENT]
    assert install.markers == []


def test_the_child_gets_the_protocol_and_the_users_environment(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "print(json.dumps(dict(os.environ)))\nstart()")
    install.point(CURRENT)
    monkeypatch.setenv("USERS_OWN", "kept")
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "the parent's")
    monkeypatch.setenv("_MEIPASS2", "the parent's")

    launch()

    environment = json.loads(capfd.readouterr().out)
    marker = Path(environment["ZOA_REF_START_MARKER"])
    assert environment["ZOA_REF_HANDOVER"] == f"1:{INSTALLED}"
    assert marker.is_absolute()
    assert marker.parent == install.versions / "run"
    assert environment["USERS_OWN"] == "kept"
    assert environment["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert "_PYI_ARCHIVE_FILE" not in environment
    assert "_MEIPASS2" not in environment


@pytest.mark.parametrize(
    ("frozen", "original", "expected"),
    [(True, "/users/own", "/users/own"), (True, None, None), (False, None, "/bundle")],
)
def test_the_library_path_is_restored_where_pyinstaller_changed_it(
    monkeypatch: pytest.MonkeyPatch,
    frozen: bool,
    original: str | None,
    expected: str | None,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    if original is not None:
        monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", original)

    environment = handover._child_environment(
        dict(os.environ), INSTALLED, Path("marker")
    )

    assert environment.get("LD_LIBRARY_PATH") == expected
    assert "LD_LIBRARY_PATH_ORIG" not in environment


def test_a_command_that_fails_after_starting_runs_once_and_is_not_marked(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "start()\nsys.exit(1)")
    install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 1
    assert install.runs == [CURRENT]
    assert install.bad == []
    assert capfd.readouterr() == ("", "")


def test_a_restart_from_the_installed_command_passes_on_the_users_own_environment(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "start()\nprint(os.environ.get('CHANGED'))")
    monkeypatch.setenv("CHANGED", "by the user")

    def update() -> None:
        os.environ["CHANGED"] = "by the installed command"
        install.point(CURRENT)
        raise SystemExit(75)

    monkeypatch.setattr(zoa_ref.cli, "main", update)

    launch()

    assert capfd.readouterr().out.splitlines() == ["by the user"]


@pytest.mark.parametrize("name", ["zoa", os.path.join("some folder", "zoa.exe")])
def test_a_version_gets_the_name_the_user_typed(
    install: Install,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    name: str,
) -> None:
    install.add(CURRENT, "start()\nprint(sys.argv[0])")
    install.point(CURRENT)
    monkeypatch.setattr(sys, "argv", [name])

    launch()

    assert capfd.readouterr().out.splitlines() == [name]


def test_the_system_starts_the_versions_program_under_the_typed_name(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    python = getattr(sys, "_base_executable", PYTHON)
    code = (
        "import os, sys\n"
        "os.unlink(os.environ['ZOA_REF_START_MARKER'])\n"
        "print(sys.orig_argv[0])"
    )
    install.add(CURRENT, "")
    install.point(CURRENT)
    # An absolute path replaces the folder it is joined to, so the version is Python itself.
    monkeypatch.setattr(handover, "EXECUTABLE", python)
    monkeypatch.setattr(subprocess, "Popen", REAL_POPEN)
    monkeypatch.setattr(sys, "argv", ["zoa", "-c", code])
    # Under another name Python can't find its own library.
    monkeypatch.setenv("PYTHONHOME", sys.base_prefix)

    assert launch() == 0
    captured = capfd.readouterr()
    assert captured.out.splitlines() == ["zoa"]
    assert captured.err == ""


def test_shell_completion_works_in_a_version(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(
        CURRENT,
        "import zoa_ref.cli\n"
        "zoa_ref.cli.interactive_mode = lambda **_: print('interactive mode')\n"
        "start()\n"
        "zoa_ref.cli.main()",
    )
    install.point(CURRENT)
    monkeypatch.setattr(sys, "argv", [os.path.join("bin", "zoa")])
    monkeypatch.setenv("_ZOA_COMPLETE", "zsh_complete")
    monkeypatch.setenv("COMP_WORDS", "zoa ")
    monkeypatch.setenv("COMP_CWORD", "1")

    launch()

    lines = capfd.readouterr().out.splitlines()
    assert "descent" in lines
    assert "interactive mode" not in lines


def test_what_the_installed_command_printed_comes_before_the_new_versions_output(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()\nprint('second')\nprint('second', file=sys.stderr)")

    def update() -> None:
        print("first")
        print("first", file=sys.stderr)
        install.point(CURRENT)
        raise SystemExit(75)

    monkeypatch.setattr(zoa_ref.cli, "main", update)
    out, err = tmp_path / "out.txt", tmp_path / "err.txt"
    with out.open("a") as stdout, err.open("a", buffering=4096) as stderr:
        monkeypatch.setattr(sys, "stdout", stdout)
        monkeypatch.setattr(sys, "stderr", stderr)
        launch()

    assert out.read_text().split() == ["first", "second"]
    assert err.read_text().split() == ["first", "second"]


class BrokenStream(io.StringIO):
    """A stream whose file number is no open file and that can't be written to."""

    def fileno(self) -> int:
        return 9999

    def flush(self) -> None:
        raise OSError("broken")


@pytest.mark.parametrize(
    "stream", [None, io.StringIO(), BrokenStream()], ids=["none", "no-number", "bad"]
)
@pytest.mark.parametrize("name", ["stdin", "stdout", "stderr"])
def test_an_unusable_stream_is_replaced_by_the_null_device(
    install: Install, monkeypatch: pytest.MonkeyPatch, name: str, stream: object
) -> None:
    install.add(CURRENT, "start()\nsys.exit(7)")
    install.point(CURRENT)
    monkeypatch.setattr(sys, name, stream)

    assert launch() == 7
    assert install.runs == [CURRENT]
    assert install.spawned[0][name] == subprocess.DEVNULL


@pytest.mark.parametrize(
    ("code", "dropped"),
    [(errno.EBADF, True), (errno.EIO, False)],
    ids=["not-open", "other"],
)
def test_a_stream_is_dropped_only_when_its_file_is_not_open(
    install: Install,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    dropped: bool,
) -> None:
    real_fstat = os.fstat
    install.add(CURRENT, "start()\nprint('output')")
    install.point(CURRENT)
    out = tmp_path / "out.txt"
    with out.open("w") as stdout:
        number = stdout.fileno()

        def fstat(file: int) -> os.stat_result:
            if file == number:
                raise OSError(code, "refused")
            return real_fstat(file)

        monkeypatch.setattr(sys, "stdout", stdout)
        monkeypatch.setattr(os, "fstat", fstat)
        launch()

    assert install.runs == [CURRENT]
    assert out.read_text().split() == ([] if dropped else ["output"])


@windows_only
@pytest.mark.parametrize(
    ("code_page", "flags"), [(0, 0x08000000), (437, 0)], ids=["none", "console"]
)
def test_a_launcher_without_a_console_opens_no_window(
    install: Install, monkeypatch: pytest.MonkeyPatch, code_page: int, flags: int
) -> None:
    import ctypes

    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setattr(ctypes.windll.kernel32, "GetConsoleCP", lambda: code_page)

    launch()

    assert install.runs == [CURRENT]
    assert install.spawned[0].get("creationflags", 0) == flags


@windows_only
def test_a_version_is_started_without_the_launchers_dll_folder(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    kernel32 = ctypes.windll.kernel32

    def dll_folder() -> str:
        text = ctypes.create_unicode_buffer(1024)
        kernel32.GetDllDirectoryW(1024, text)
        return text.value

    bundle = str(tmp_path / "bundle")
    during: list[str] = []
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    install.on_spawn[CURRENT] = lambda: during.append(dll_folder())
    monkeypatch.setattr(sys, "_MEIPASS", bundle, raising=False)
    kernel32.SetDllDirectoryW(bundle)
    try:
        launch()
        after = dll_folder()
    finally:
        kernel32.SetDllDirectoryW(None)

    assert during == [""]
    assert after == bundle


# Falling back


def spawn_error(code: int) -> Callable[[], None]:
    """Return a function that fails as Popen does with this system error."""

    def fail() -> None:
        if sys.platform == "win32":
            raise OSError(0, "refused", None, code)
        raise OSError(code, "refused")

    return fail


def ending(code: int) -> str:
    """Return a script that ends with this exit code, or by this signal if negative."""
    if code < 0:
        return f"os.kill(os.getpid(), {-code})"
    if code > 255:
        return f"import ctypes\nctypes.windll.kernel32.ExitProcess({code})"
    return f"sys.exit({code})"


@pytest.mark.parametrize("code", [85, 86, 88])
def test_a_program_of_a_wrong_format_is_about_the_file_on_macos(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    spec = importlib.util.spec_from_file_location("on_macos", handover.__file__)
    assert spec is not None and spec.loader is not None
    on_macos = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(on_macos)

    assert on_macos._is_about_the_file(OSError(code, "refused"))


@pytest.mark.parametrize("code", FILE_ERRORS)
def test_a_spawn_error_about_the_file_marks_the_version_and_falls_back(
    install: Install, code: int
) -> None:
    install.add(CURRENT, "")
    install.add(PREVIOUS, "start()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)
    install.on_spawn[CURRENT] = spawn_error(code)

    assert launch() == 4
    assert install.runs == [PREVIOUS]
    assert install.bad == [CURRENT]


@pytest.mark.parametrize("code", OTHER_SPAWN_ERRORS)
def test_any_other_spawn_error_falls_back_without_a_mark(
    install: Install, capfd: pytest.CaptureFixture[str], code: int
) -> None:
    install.add(CURRENT, "")
    install.add(PREVIOUS, "start()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)
    install.on_spawn[CURRENT] = spawn_error(code)

    assert launch() == 4
    assert install.runs == [PREVIOUS]
    assert install.bad == []
    assert install.markers == []
    assert capfd.readouterr() == (
        "",
        "zoa: version ccccccc did not start, using bbbbbbb.\n",
    )


def test_arguments_too_long_for_the_system_mark_no_version(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setattr(sys, "argv", ["zoa", "x" * 3_000_000])

    launch()

    assert install.runs == ["installed"]
    assert install.bad == []


def test_exit_76_before_the_marker_falls_back_without_a_mark(install: Install) -> None:
    install.add(CURRENT, "sys.exit(76)")
    install.add(PREVIOUS, "start()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 4
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == []


@pytest.mark.parametrize("code", [0, 1, 75, *CRASHES])
def test_any_other_end_before_the_marker_marks_the_version_and_falls_back(
    install: Install, code: int
) -> None:
    install.add(CURRENT, ending(code))
    install.add(PREVIOUS, "start()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 4
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == [CURRENT]


@pytest.mark.parametrize("code", [0, 1, 7, 75, 76])
def test_any_exit_code_after_the_marker_passes_through(
    install: Install, code: int
) -> None:
    install.add(CURRENT, f"start()\nsys.exit({code})")
    install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)

    assert launch() == code
    assert install.runs == [CURRENT]
    assert install.bad == []


def test_a_mark_is_written_while_the_later_version_runs(install: Install) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(
        PREVIOUS, f"start()\nwait_for({str(install.mark(CURRENT))!r})\nsys.exit(4)"
    )
    install.point(CURRENT, PREVIOUS)

    assert launch() == 4
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == [CURRENT]


def test_a_version_repaired_by_the_later_one_runs_after_its_restart(
    install: Install,
) -> None:
    script = install.add(CURRENT, "start()\nsys.exit(5)") / "version.py"
    repaired = script.replace(script.with_name("repaired.py"))
    install.add(CURRENT, "sys.exit(1)")
    install.add(
        PREVIOUS,
        "start()\n"
        f"wait_for({str(install.mark(CURRENT))!r})\n"
        f"os.replace({str(repaired)!r}, {str(script)!r})\n"
        f"clear({str(install.mark(CURRENT))!r})\n"
        "sys.exit(75)",
    )
    install.point(CURRENT, PREVIOUS)

    assert launch() == 5
    assert install.runs == [CURRENT, PREVIOUS, CURRENT]
    assert install.bad == []


def test_a_mark_cleared_by_another_process_stays_gone(install: Install) -> None:
    mark = str(install.mark(CURRENT))
    install.add(CURRENT, "sys.exit(1)")
    install.add(
        PREVIOUS,
        "import subprocess\n"
        "if sys.argv[1:] == ['repair']:\n"
        f"    clear({mark!r})\n"
        "    sys.exit()\n"
        "start()\n"
        f"wait_for({mark!r})\n"
        "again = [sys.executable, __file__, 'zoa', 'repair']\n"
        "sys.exit(subprocess.run(again).returncode)",
    )
    install.point(CURRENT, PREVIOUS)

    assert launch() == 0
    assert install.runs == [CURRENT, PREVIOUS, PREVIOUS]
    assert install.bad == []


def test_a_later_version_that_starts_and_ends_between_two_looks_writes_the_mark(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = tmp_path / "release"
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, f"wait_for({str(release)!r})\nstart()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)

    def run_to_the_end_between_looks(_: float) -> None:
        release.touch()
        install.children[-1].wait()

    monkeypatch.setattr(time, "sleep", run_to_the_end_between_looks)

    assert launch() == 4
    assert install.bad == [CURRENT]


def test_a_mark_already_written_by_another_launch_does_not_block_a_repaired_version(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark, tried = install.mark(CURRENT), tmp_path / "tried"
    script = install.add(CURRENT, "start()\nsys.exit(5)") / "version.py"
    repaired = script.replace(script.with_name("repaired.py"))
    install.add(CURRENT, "sys.exit(1)")
    install.add(
        PREVIOUS,
        "start()\n"
        f"wait_for({str(tried)!r})\n"
        f"os.replace({str(repaired)!r}, {str(script)!r})\n"
        f"clear({str(mark)!r})\n"
        "sys.exit(75)",
    )
    install.point(CURRENT, PREVIOUS)
    mark_bad = handover._mark_bad

    def another_launch_marks_it() -> None:
        mark.parent.mkdir()
        mark.touch()

    def mark_and_tell(versions: Path, commit: str) -> bool:
        marked = mark_bad(versions, commit)
        tried.touch()
        return marked

    install.on_spawn[PREVIOUS] = another_launch_marks_it
    monkeypatch.setattr(handover, "_mark_bad", mark_and_tell)

    assert launch() == 5
    assert install.runs == [CURRENT, PREVIOUS, CURRENT]
    assert install.bad == []


def test_a_fault_while_looking_for_the_start_does_not_run_the_command_again(
    install: Install,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    release = tmp_path / "release"
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, f"wait_for({str(release)!r})\nstart()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)

    def fail(_: float) -> None:
        release.touch()
        fail_with_a_bug()

    monkeypatch.setattr(time, "sleep", fail)

    assert launch() == 4
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == [CURRENT]
    assert capfd.readouterr().err.splitlines()[1:] == [
        "zoa: could not check whether the version started (a bug)."
    ]


def test_a_start_with_nothing_pending_never_looks(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    looks: list[float] = []
    install.add(CURRENT, "start()\nsys.exit(4)")
    install.point(CURRENT)
    monkeypatch.setattr(time, "sleep", looks.append)

    assert launch() == 4
    assert looks == []


def test_a_mark_that_cannot_be_written_while_the_later_version_runs_is_no_error(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, "start()\nsys.exit(75)")
    install.point(CURRENT, PREVIOUS)
    (install.versions / "bad").write_text("in the way")

    assert launch() == 75
    assert install.runs == [CURRENT, PREVIOUS]
    assert capfd.readouterr() == (
        "",
        "zoa: version ccccccc did not start, using bbbbbbb.\n",
    )


@pytest.mark.parametrize(
    "end",
    [
        pytest.param(FILE_ERRORS[0], id="spawn-error-about-the-file"),
        pytest.param(OTHER_SPAWN_ERRORS[0], id="other-spawn-error"),
        *(ending(code) for code in (76, 0, 1, 75, *CRASHES)),
    ],
)
def test_a_later_version_that_never_starts_writes_no_mark(
    install: Install, monkeypatch: pytest.MonkeyPatch, end: int | str
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, end if isinstance(end, str) else "")
    if isinstance(end, int):
        install.on_spawn[PREVIOUS] = spawn_error(end)
    install.point(CURRENT, PREVIOUS)
    monkeypatch.setitem(sys.modules, "zoa_ref.cli", None)

    with pytest.raises(ImportError):
        handover.main()

    assert len(install.spawned) == 2
    assert install.bad == []


def test_a_later_version_interrupted_before_it_starts_leaves_no_mark(
    install: Install,
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, STOPPED)
    install.point(CURRENT, PREVIOUS)

    assert launch() == STOPPED_CODE
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == []


def test_marks_are_written_after_the_installed_import_and_before_its_command(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, "sys.exit(1)")
    install.point(CURRENT, PREVIOUS)
    seen: list[list[str]] = []
    monkeypatch.setattr(zoa_ref.cli, "main", lambda: seen.append(install.bad))

    launch()

    assert seen == [[PREVIOUS, CURRENT]]


def test_nothing_is_marked_when_the_installed_command_cannot_start_either(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, "sys.exit(1)")
    install.point(CURRENT, PREVIOUS)
    monkeypatch.setitem(sys.modules, "zoa_ref.cli", None)

    with pytest.raises(ImportError):
        handover.main()

    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == []


def test_a_fault_after_a_failed_version_still_marks_it(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, "")
    install.point(CURRENT, PREVIOUS)
    install.on_spawn[PREVIOUS] = fail_with_a_bug

    assert launch() == 0
    assert install.runs == [CURRENT, "installed"]
    assert install.bad == [CURRENT]
    assert capfd.readouterr().err.splitlines() == [
        "zoa: version ccccccc did not start, using bbbbbbb.",
        "zoa: could not use the downloaded version (a bug), running the installed one.",
    ]


def remove_executable(install: Install) -> None:
    (install.versions / CURRENT / EXECUTABLE).unlink()


def record_another_commit(install: Install) -> None:
    (install.versions / CURRENT / "BUILD_COMMIT").write_text("d" * 40 + "\n")


def remove_commit_file(install: Install) -> None:
    (install.versions / CURRENT / "BUILD_COMMIT").unlink()


@pytest.mark.parametrize(
    "damage", [remove_executable, record_another_commit, remove_commit_file]
)
@pytest.mark.parametrize("has_previous", [True, False])
def test_an_incomplete_version_is_passed_over_without_a_mark(
    install: Install,
    capfd: pytest.CaptureFixture[str],
    damage: Callable[[Install], None],
    has_previous: bool,
) -> None:
    install.add(CURRENT, "start()")
    damage(install)
    if has_previous:
        install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 0
    assert install.runs == [PREVIOUS if has_previous else "installed"]
    assert install.bad == []
    assert capfd.readouterr() == ("", "")


def test_a_version_that_dies_before_its_marker_falls_back_to_the_previous_one(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.add(PREVIOUS, "start()\nsys.exit(4)")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 4
    captured = capfd.readouterr()
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == [CURRENT]
    assert install.markers == []
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "zoa: version ccccccc did not start, using bbbbbbb."
    ]


def test_two_versions_that_do_not_start_fall_back_to_the_installed_one(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(0)")
    install.add(PREVIOUS, "sys.exit(1)")
    install.point(CURRENT, PREVIOUS)
    install.installed_code = 5

    assert launch() == 5
    captured = capfd.readouterr()
    assert install.runs == [CURRENT, PREVIOUS, "installed"]
    assert install.bad == [PREVIOUS, CURRENT]
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "zoa: version ccccccc did not start, using bbbbbbb.",
        "zoa: version bbbbbbb did not start, using the installed version.",
    ]


def test_an_executable_the_system_cannot_start_is_marked_and_falls_back(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "")
    install.point(CURRENT)
    monkeypatch.setattr(subprocess, "Popen", REAL_POPEN)

    launch()

    captured = capfd.readouterr()
    assert install.runs == ["installed"]
    assert install.bad == [CURRENT]
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "zoa: version ccccccc did not start, using the installed version."
    ]


def test_a_marked_version_is_skipped(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "start()")
    install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)
    (install.versions / "bad").mkdir()
    (install.versions / "bad" / CURRENT).touch()

    launch()

    assert install.runs == [PREVIOUS]
    assert capfd.readouterr() == ("", "")


def test_a_mark_that_cannot_be_written_is_not_an_error(
    install: Install, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.point(CURRENT)
    (install.versions / "bad").write_text("in the way")

    assert launch() == 0
    assert install.runs == [CURRENT, "installed"]
    assert capfd.readouterr().out == ""


def test_a_version_that_started_before_but_dies_today_falls_back(
    install: Install,
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    launch()
    install.add(CURRENT, "sys.exit(1)")

    launch()

    assert install.runs == [CURRENT, CURRENT, "installed"]
    assert install.bad == [CURRENT]


def test_the_fallback_line_never_reaches_stdout_without_a_stderr(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.point(CURRENT)
    monkeypatch.setattr(sys, "stderr", None)

    launch()

    assert install.runs == [CURRENT, "installed"]
    assert capfd.readouterr().out == ""


# Interruptions


def interruption_line(install: Install, commit: str) -> str:
    return (
        f"zoa: stopped before version {commit[:7]} had started. If it keeps hanging, "
        f"delete {install.pointer} to use the installed version.\n"
    )


def send_to_main_thread(number: int) -> None:
    if sys.platform == "win32":
        signal.raise_signal(number)
    else:
        # Only a signal to the thread that waits for the version ends its system call.
        signal.pthread_kill(threading.main_thread().ident or 0, number)


def launch_and_signal(
    monkeypatch: pytest.MonkeyPatch, number: int, *, reaches_version: bool
) -> tuple[object, list[int]]:
    """Launch a version, and send this process a signal once the version says "running".

    The version's stdin then ends, unless the signal has to reach the version and end it.
    Return the exit code, and the signals that reached the handler from before the launch.
    """
    child_stdin, release = os.pipe()
    said, child_stdout = os.pipe()
    reached: list[int] = []
    hung: list[bool] = []
    released = threading.Event()
    lock = threading.Lock()

    def let_go() -> None:
        with lock:
            if not released.is_set():
                released.set()
                os.close(release)

    def handler_from_before(received: int, _: object) -> None:
        reached.append(received)
        let_go()

    def interrupt_once_running() -> None:
        if os.read(said, 7) == b"running":
            send_to_main_thread(number)
            if reaches_version and not released.wait(HANG_GUARD_SECONDS):
                hung.append(True)
        let_go()

    helper = threading.Thread(target=interrupt_once_running)
    before = signal.signal(number, handler_from_before)
    try:
        with os.fdopen(child_stdin) as stdin, os.fdopen(child_stdout, "w") as stdout:
            monkeypatch.setattr(sys, "stdin", stdin)
            monkeypatch.setattr(sys, "stdout", stdout)
            helper.start()
            code = launch()
            let_go()
        helper.join()
    finally:
        signal.signal(number, before)
        os.close(said)
    assert not hung, "hung: the signal never reached the version"
    return code, reached


def test_an_interrupted_start_is_neither_marked_nor_run_again(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(CURRENT, "print('running', flush=True)\nsys.stdin.read()\nsys.exit(9)")
    install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)

    code, reached = launch_and_signal(monkeypatch, signal.SIGINT, reaches_version=False)

    assert code == 9
    assert install.runs == [CURRENT]
    assert install.bad == []
    assert install.markers == []
    assert reached == []
    assert capfd.readouterr().err == interruption_line(install, CURRENT)


def test_an_interruption_after_the_start_says_nothing(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    install.add(
        CURRENT,
        "start()\nprint('running', flush=True)\nsys.stdin.read()\nsys.exit(9)",
    )
    install.point(CURRENT)

    code, _ = launch_and_signal(monkeypatch, signal.SIGINT, reaches_version=False)

    assert code == 9
    assert capfd.readouterr().err == ""


@posix_only
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_signal_to_the_launcher_alone_is_passed_on(
    install: Install, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    number = int(getattr(signal, name))
    install.add(
        CURRENT,
        f"import signal\nsignal.signal({number}, lambda *_: os._exit(33))\n"
        "start()\nprint('running', flush=True)\nsys.stdin.read()\nsys.exit(9)",
    )
    install.point(CURRENT)

    assert launch_and_signal(monkeypatch, number, reaches_version=True) == (33, [])


@pytest.fixture
def own_handler() -> Iterator[Callable[[int], Any]]:
    """Give this process a handler of its own for a signal, until the test ends."""
    before: dict[int, Any] = {}

    def refuse(number: int, _: object) -> None:
        raise RuntimeError(f"signal {number} reached the handler from before")

    def install_handler(number: int) -> Any:
        before[number] = signal.signal(number, refuse)
        return refuse

    yield install_handler
    for number, previous in before.items():
        signal.signal(number, previous)


@posix_only
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_signal_before_the_version_exists_is_sent_once_it_does(
    install: Install, own_handler: Callable[[int], Any], name: str
) -> None:
    number = int(getattr(signal, name))
    own_handler(number)
    install.add(
        CURRENT, f"import signal\nsignal.alarm({HANG_GUARD_SECONDS})\nsignal.pause()"
    )
    install.point(CURRENT)
    install.on_spawn[CURRENT] = lambda: signal.raise_signal(number)

    assert launch() == 128 + number
    assert install.bad == []
    assert "installed" not in install.runs


@pytest.mark.parametrize(
    "name", ["SIGINT", *([] if os.name == "nt" else ["SIGTERM", "SIGHUP"])]
)
def test_a_signal_while_the_launcher_looks_for_the_start_leaves_no_mark(
    install: Install,
    tmp_path: Path,
    own_handler: Callable[[int], Any],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    name: str,
) -> None:
    number = int(getattr(signal, name))
    own_handler(number)
    ready, release = tmp_path / "ready", tmp_path / "release"
    install.add(CURRENT, "sys.exit(1)")
    install.add(
        PREVIOUS,
        "import signal\n"
        f"signal.signal({number}, lambda *_: os._exit(33))\n"
        f"open({str(ready)!r}, 'w').close()\n"
        f"wait_for({str(release)!r})\n"
        "sys.exit(9)",
    )
    install.point(CURRENT, PREVIOUS)
    sent: list[int] = []

    def signal_once_ready(seconds: float) -> None:
        if ready.exists() and not sent:
            sent.append(number)
            signal.raise_signal(number)
            if name == "SIGINT":  # The version does not get this one, so it goes on.
                release.touch()
        REAL_SLEEP(seconds)

    monkeypatch.setattr(time, "sleep", signal_once_ready)

    assert launch() == (9 if name == "SIGINT" else 33)
    assert sent == [number]
    assert install.runs == [CURRENT, PREVIOUS]
    assert install.bad == []
    assert capfd.readouterr().err.endswith(interruption_line(install, PREVIOUS))


@pytest.mark.parametrize("name", ["SIGINT", *([] if os.name == "nt" else ["SIGTERM"])])
def test_a_signal_before_a_spawn_that_fails_ends_the_launch(
    install: Install,
    own_handler: Callable[[int], Any],
    capfd: pytest.CaptureFixture[str],
    name: str,
) -> None:
    number = int(getattr(signal, name))
    own_handler(number)
    install.add(CURRENT, "")
    install.point(CURRENT)

    def interrupted_and_refused() -> None:
        signal.raise_signal(number)
        spawn_error(FILE_ERRORS[0])()

    install.on_spawn[CURRENT] = interrupted_and_refused

    assert launch() == 128 + number
    assert install.runs == []
    assert install.bad == []
    assert capfd.readouterr() == ("", interruption_line(install, CURRENT))


@pytest.mark.parametrize(
    "name",
    ["SIGINT", *([] if os.name == "nt" else ["SIGTERM", "SIGHUP", "SIGCHLD"])],
)
def test_every_signal_handler_is_put_back(
    install: Install, own_handler: Callable[[int], Any], name: str
) -> None:
    number = int(getattr(signal, name))
    handler = own_handler(number)
    during: list[object] = []
    install.add(CURRENT, "start()\nsys.exit(7)")
    install.point(CURRENT)
    install.on_spawn[CURRENT] = lambda: during.append(signal.getsignal(number))

    assert launch() == 7
    assert during != [handler]
    assert signal.getsignal(number) is handler


@posix_only
def test_the_exit_code_survives_a_caller_that_ignores_sigchld(install: Install) -> None:
    install.add(CURRENT, "start()\nsys.exit(7)")
    install.point(CURRENT)
    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        code = launch()
        after = signal.getsignal(signal.SIGCHLD)
    finally:
        signal.signal(signal.SIGCHLD, before)

    assert code == 7
    assert after == signal.SIG_IGN


@windows_only
@pytest.mark.parametrize("starts", ["", "start()\n"])
def test_a_child_ended_by_ctrl_c_passes_its_code_through(
    install: Install, capfd: pytest.CaptureFixture[str], starts: str
) -> None:
    install.add(CURRENT, starts + STOPPED)
    install.point(CURRENT)

    assert launch() == STOPPED_CODE
    assert install.runs == [CURRENT]
    assert install.bad == []
    assert capfd.readouterr().err == (
        "" if starts else interruption_line(install, CURRENT)
    )


@posix_only
@pytest.mark.parametrize("name", ["SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM"])
def test_a_child_ended_from_outside_before_its_marker_passes_its_code_through(
    install: Install, capfd: pytest.CaptureFixture[str], name: str
) -> None:
    number = int(getattr(signal, name))
    install.add(CURRENT, f"os.kill(os.getpid(), {number})")
    install.point(CURRENT)

    assert launch() == 128 + number
    assert install.runs == [CURRENT]
    assert install.bad == []
    assert capfd.readouterr().err.endswith(interruption_line(install, CURRENT))


@posix_only
@pytest.mark.parametrize("name", ["SIGSEGV", "SIGKILL", "SIGTERM"])
def test_any_signal_after_the_marker_passes_its_code_through(
    install: Install, name: str
) -> None:
    number = int(getattr(signal, name))
    install.add(CURRENT, f"start()\nos.kill(os.getpid(), {number})")
    install.add(PREVIOUS, "start()")
    install.point(CURRENT, PREVIOUS)

    assert launch() == 128 + number
    assert install.runs == [CURRENT]
    assert install.bad == []


@posix_only
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_an_ignored_signal_stays_ignored_in_the_child(
    install: Install, capfd: pytest.CaptureFixture[str], name: str
) -> None:
    number = int(getattr(signal, name))
    install.add(
        CURRENT,
        f"import signal\nstart()\nprint(signal.getsignal({number}) == signal.SIG_IGN)",
    )
    install.point(CURRENT)
    before = signal.signal(number, signal.SIG_IGN)
    try:
        launch()
        after = signal.getsignal(number)
    finally:
        signal.signal(number, before)

    assert capfd.readouterr().out == "True\n"
    assert after == signal.SIG_IGN


# Restarting


def test_a_restart_starts_the_version_the_pointer_moved_to(install: Install) -> None:
    install.add(PREVIOUS, f"start()\npoint({CURRENT!r}, {PREVIOUS!r})\nsys.exit(75)")
    install.add(CURRENT, "start()\nsys.exit(6)")
    install.point(PREVIOUS)

    assert launch() == 6
    assert install.runs == [PREVIOUS, CURRENT]


def test_a_restart_with_nothing_new_passes_through(install: Install) -> None:
    install.add(CURRENT, "start()\nsys.exit(75)")
    install.point(CURRENT)

    assert launch() == 75
    assert install.runs == [CURRENT]


@pytest.mark.parametrize("mark_blocked", [True, False])
def test_a_restart_into_a_broken_version_returns_to_the_one_before_without_a_loop(
    install: Install, mark_blocked: bool
) -> None:
    install.add(PREVIOUS, f"start()\npoint({CURRENT!r}, {PREVIOUS!r})\nsys.exit(75)")
    install.add(CURRENT, "sys.exit(1)")
    install.point(PREVIOUS)
    if mark_blocked:
        (install.versions / "bad").write_text("in the way")

    assert launch() == 75
    assert install.runs == [PREVIOUS, CURRENT, PREVIOUS]


def test_a_restart_asked_for_by_the_installed_command_starts_the_new_version(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()\nsys.exit(8)")

    def update() -> None:
        install.point(CURRENT)
        install.installed_command()

    install.installed_code = 75
    monkeypatch.setattr(zoa_ref.cli, "main", update)

    assert launch() == 8
    assert install.runs == ["installed", CURRENT]


@pytest.mark.parametrize("commits", [[], [INSTALLED]])
def test_a_restart_asked_for_by_the_installed_command_with_nothing_new_passes_through(
    install: Install, monkeypatch: pytest.MonkeyPatch, commits: list[str]
) -> None:
    install.add(INSTALLED, "start()")

    def update() -> None:
        if commits:
            install.point(*commits)
        install.installed_command()

    install.installed_code = 75
    monkeypatch.setattr(zoa_ref.cli, "main", update)

    assert launch() == 75
    assert install.runs == ["installed"]


@pytest.mark.parametrize("reason", ["exit 76", "spawn error"])
def test_a_version_that_failed_without_a_mark_is_not_tried_again(
    install: Install, reason: str
) -> None:
    install.add(PREVIOUS, f"start()\npoint({CURRENT!r}, {PREVIOUS!r})\nsys.exit(75)")
    install.add(CURRENT, "sys.exit(76)")
    install.point(PREVIOUS)
    if reason == "spawn error":
        install.on_spawn[CURRENT] = spawn_error(OTHER_SPAWN_ERRORS[0])

    assert launch() == 75
    assert [run for run in install.runs if run == PREVIOUS] == [PREVIOUS, PREVIOUS]
    assert len(install.spawned) == 3
    assert install.bad == []


@pytest.mark.parametrize("repaired", [True, False])
def test_a_version_whose_mark_was_cleared_gets_one_more_try(
    install: Install, monkeypatch: pytest.MonkeyPatch, repaired: bool
) -> None:
    install.add(CURRENT, "sys.exit(1)")
    install.point(CURRENT)

    def update() -> None:
        if repaired:
            install.add(CURRENT, "start()\nsys.exit(5)")
        (install.versions / "bad" / CURRENT).unlink()
        install.installed_command()

    install.installed_code = 75
    monkeypatch.setattr(zoa_ref.cli, "main", update)

    if repaired:
        assert launch() == 5
        assert install.runs == [CURRENT, "installed", CURRENT]
    else:
        assert launch() == 75
        assert install.runs == [CURRENT, "installed", CURRENT, "installed"]


def test_a_restart_after_a_fault_does_not_loop(install: Install) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    (install.versions / "run").write_text("in the way")
    install.installed_code = 75

    assert launch() == 75
    assert install.runs == ["installed"]


def test_a_fault_while_judging_a_restart_passes_75_on(
    install: Install, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def update() -> None:
        install.point(CURRENT)
        monkeypatch.setattr(handover, "installed_identity", fail_with_a_bug)
        install.installed_command()

    install.installed_code = 75
    monkeypatch.setattr(zoa_ref.cli, "main", update)

    assert launch() == 75
    assert install.runs == ["installed"]
    assert capfd.readouterr() == ("", "zoa: could not restart (a bug).\n")


@pytest.fixture
def restart(install: Install) -> Callable[..., bool]:
    """Judge a restart that PREVIOUS asked for while the pointer names CURRENT."""
    install.add(CURRENT, "")
    install.point(CURRENT, PREVIOUS)

    def judge(*given_up: str, started: bool = True) -> bool:
        launched = handover.Launch({})
        launched.given_up.update(given_up)
        ran = handover.Run(PREVIOUS, 75, started)
        return handover._restart_is_earned(ran, launched)

    return judge


def test_a_restart_into_a_startable_version_is_earned(
    restart: Callable[..., bool],
) -> None:
    assert restart()


def test_a_restart_asked_for_before_the_start_is_not_earned(
    restart: Callable[..., bool],
) -> None:
    assert not restart(started=False)


def test_a_restart_into_a_version_given_up_on_is_not_earned(
    restart: Callable[..., bool],
) -> None:
    assert not restart(CURRENT)


def test_a_restart_into_an_incomplete_version_is_not_earned(
    install: Install, restart: Callable[..., bool]
) -> None:
    remove_executable(install)

    assert not restart()


def test_a_restart_that_cannot_be_judged_is_not_earned(
    restart: Callable[..., bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handover, "installed_identity", fail_with_a_bug)

    assert not restart()


# The child's side


@pytest.fixture
def marker(install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The start marker of a process that was handed over to."""
    path = tmp_path / "marker"
    path.touch()
    monkeypatch.setenv("ZOA_REF_HANDOVER", f"1:{INSTALLED}")
    monkeypatch.setenv("ZOA_REF_START_MARKER", str(path))
    return path


def test_the_child_removes_its_marker_and_variables_before_the_command(
    marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []

    def command() -> None:
        seen.extend(
            [
                marker.exists(),
                "ZOA_REF_HANDOVER" in os.environ,
                "ZOA_REF_START_MARKER" in os.environ,
            ]
        )
        raise SystemExit(75)

    monkeypatch.setattr(zoa_ref.cli, "main", command)

    assert launch() == 75
    assert seen == [False, False, False]


def test_the_child_keeps_its_marker_when_its_imports_fail(
    marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "zoa_ref.cli", None)

    with pytest.raises(ImportError):
        handover.main()

    assert marker.exists()


def test_a_marker_that_cannot_be_deleted_ends_the_child_without_running(
    install: Install,
    marker: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    marker.unlink()
    marker.mkdir()
    pauses: list[float] = []
    monkeypatch.setattr(time, "sleep", pauses.append)

    assert launch() == 76
    assert install.runs == []
    assert pauses == [0.05] * 4
    captured = capfd.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("zoa: could not remove the start marker: ")


def test_a_marker_held_for_a_moment_does_not_stop_the_child(
    install: Install, marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker.unlink()
    marker.mkdir()
    pauses: list[float] = []

    def let_go_on_the_fourth(seconds: float) -> None:
        pauses.append(seconds)
        if len(pauses) == 4:
            marker.rmdir()
            marker.touch()

    monkeypatch.setattr(time, "sleep", let_go_on_the_fourth)

    assert launch() == 0
    assert install.runs == ["installed"]
    assert not marker.exists()


# Privilege


@windows_only
def test_an_elevated_process_never_hands_over(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setattr(handover, "_has_extra_privilege", REAL_PRIVILEGE_CHECK)
    monkeypatch.setattr(ctypes.windll.shell32, "IsUserAnAdmin", lambda: 1)

    launch()

    assert install.runs == ["installed"]


@posix_only
def test_root_never_hands_over(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setattr(handover, "_has_extra_privilege", REAL_PRIVILEGE_CHECK)
    monkeypatch.setattr(handover, "_is_private_folder", lambda _: True)
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    launch()

    assert install.runs == ["installed"]


@posix_only
@pytest.mark.parametrize("mode", [0o775, 0o757])
def test_a_versions_folder_others_can_write_is_refused(
    install: Install, mode: int
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    install.versions.chmod(mode)

    launch()

    assert install.runs == ["installed"]


@posix_only
def test_a_versions_folder_of_another_user_is_refused(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    monkeypatch.setattr(os, "geteuid", lambda: install.versions.stat().st_uid + 1)

    launch()

    assert install.runs == ["installed"]


def test_a_versions_folder_that_is_a_link_is_refused(
    install: Install, tmp_path: Path
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)
    elsewhere = tmp_path / "elsewhere"
    install.versions.rename(elsewhere)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(elsewhere), str(install.versions))
    else:
        install.versions.symlink_to(elsewhere, target_is_directory=True)

    launch()

    assert install.runs == ["installed"]


# Failing open, and tidying up


@pytest.mark.parametrize("broken", ["installed_identity", "_create_marker"])
def test_an_internal_error_runs_the_installed_command(
    install: Install,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    broken: str,
) -> None:
    install.add(CURRENT, "start()")
    install.point(CURRENT)

    monkeypatch.setattr(handover, broken, fail_with_a_bug)

    assert launch() == 0
    assert install.runs == ["installed"]
    assert capfd.readouterr() == (
        "",
        "zoa: could not use the downloaded version (a bug), running the installed one.\n",
    )


def test_an_exception_of_the_installed_command_is_not_swallowed(
    install: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    def command() -> None:
        raise LookupError("the command's own")

    monkeypatch.setattr(zoa_ref.cli, "main", command)

    with pytest.raises(LookupError, match="the command's own"):
        handover.main()


def test_only_markers_older_than_a_day_are_swept(install: Install) -> None:
    folder = install.versions / "run"
    folder.mkdir()
    stale, fresh, foreign = (
        folder / ("a" * 32),
        folder / ("b" * 32),
        folder / "notes.txt",
    )
    for path in (stale, fresh, foreign):
        path.touch()
    two_days_ago = time.time() - 2 * 24 * 60 * 60
    os.utime(stale, (two_days_ago, two_days_ago))
    os.utime(foreign, (two_days_ago, two_days_ago))
    install.add(CURRENT, "start()")
    install.point(CURRENT)

    launch()

    assert install.markers == [fresh.name, foreign.name]
