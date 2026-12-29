"""Tests for the commit that build_exe.py records beside the executable."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"


def _load_build_exe() -> ModuleType:
    """Load the repository-root ``build_exe.py`` without running a build."""
    spec = importlib.util.spec_from_file_location(
        "zoa_build_exe", REPO_ROOT / "build_exe.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_exe = _load_build_exe()


def test_a_full_sha_is_read() -> None:
    assert build_exe.read_build_commit({"ZOA_BUILD_COMMIT": SHA}) == SHA


@pytest.mark.parametrize("environ", [{}, {"ZOA_BUILD_COMMIT": ""}])
def test_no_commit_is_read_from_an_unset_or_empty_variable(
    environ: dict[str, str],
) -> None:
    assert build_exe.read_build_commit(environ) is None


@pytest.mark.parametrize("value", [SHA[:7], SHA.upper(), SHA + "\n"])
def test_a_malformed_commit_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="ZOA_BUILD_COMMIT"):
        build_exe.read_build_commit({"ZOA_BUILD_COMMIT": value})


def test_the_commit_file_holds_the_sha_and_one_line_feed(tmp_path: Path) -> None:
    build_exe.write_build_commit(tmp_path, SHA)

    assert (tmp_path / "BUILD_COMMIT").read_bytes() == SHA.encode("ascii") + b"\n"


def test_the_entry_script_hands_over_after_freeze_support(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def record_run(
        args: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        seen["args"] = args
        seen["lines"] = Path(args[-1]).read_text().split("\n")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", record_run)

    assert build_exe._run_pyinstaller(tmp_path, "zoa-reference-cli") == 0
    lines = [line.strip() for line in seen["lines"]]
    imports = [line for line in lines if line.startswith(("import ", "from "))]
    assert imports == [
        "import multiprocessing",
        "from zoa_ref.handover import main",
    ]
    assert lines.index("multiprocessing.freeze_support()") < lines.index(imports[1])
    assert "--hidden-import=zoa_ref.cli" in seen["args"]


def test_a_malformed_commit_stops_the_build_before_it_touches_anything(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_run(*args: object, **kwargs: object) -> None:
        pytest.fail("subprocess.run was called")

    previous = tmp_path / "dist" / "previous.txt"
    previous.parent.mkdir()
    previous.write_text("kept", newline="\n")
    monkeypatch.setattr(build_exe, "__file__", str(tmp_path / "build_exe.py"))
    monkeypatch.setattr(subprocess, "run", fail_run)
    monkeypatch.setenv("ZOA_BUILD_COMMIT", "not-a-sha")

    assert build_exe.main() == 1
    assert "ZOA_BUILD_COMMIT" in capsys.readouterr().out
    assert previous.read_text() == "kept"
