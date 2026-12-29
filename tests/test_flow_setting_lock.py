"""Tests for the lock that several copies of zoa share around the stored NCT flows."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from zoa_ref import flow_setting
from zoa_ref.commands import do_flow, resolve_xfer_flows

HANG_GUARD_SECONDS = 300
HOLD_THE_LOCK = """
import sys
from pathlib import Path
from zoa_ref import config, flow_setting
config.NCT_FLOWS_FILE = Path(sys.argv[1])
with flow_setting.settings_lock():
    print("held", flush=True)
    sys.stdin.read()
"""


class _FakeClock:
    """A clock that only the pauses between tries advance."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        self.now = 0.0
        self.pauses: list[float] = []
        monkeypatch.setattr(flow_setting, "lock_clock", lambda: self.now)
        monkeypatch.setattr(flow_setting, "lock_pause", self._pause)

    def _pause(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


@pytest.fixture()
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    return _FakeClock(monkeypatch)


def _wait(event: threading.Event) -> None:
    assert event.wait(HANG_GUARD_SECONDS), "hung"


def _stored_flows(path: Path) -> dict[str, list[str]]:
    content = json.loads(path.read_text(encoding="utf-8"))
    return {area: value["flows"] for area, value in content.items()}


def test_a_set_reads_only_after_the_set_before_it_replaced_the_file(
    nct_flows_file: Path, monkeypatch: pytest.MonkeyPatch
):
    """The holder parks after its read. The second set either waits or, unlocked, reads."""
    assert do_flow("SFOW SMFS RNOS")
    reads: list[str] = []
    holder_has_read, second_moved = threading.Event(), threading.Event()
    release = threading.Event()
    read_file = flow_setting.read_setting_file

    def read() -> flow_setting.FlowSetting:
        setting = read_file()
        reads.append(threading.current_thread().name)
        if len(reads) == 1:
            holder_has_read.set()
            _wait(release)
        else:
            second_moved.set()
        return setting

    def pause(seconds: float) -> None:
        second_moved.set()
        _wait(release)
        time.sleep(seconds)

    monkeypatch.setattr(flow_setting, "read_setting_file", read)
    monkeypatch.setattr(flow_setting, "lock_pause", pause)
    monkeypatch.setattr(flow_setting, "lock_clock", lambda: 0.0)

    with ThreadPoolExecutor(2) as pool:
        try:
            holder = pool.submit(do_flow, "SFOE")
            _wait(holder_has_read)
            second = pool.submit(do_flow, "SMFN")
            _wait(second_moved)
            reads_while_held = len(reads)
        finally:
            release.set()
        assert holder.result(HANG_GUARD_SECONDS)
        assert second.result(HANG_GUARD_SECONDS)
    assert reads_while_held == 1
    assert _stored_flows(nct_flows_file) == {
        "bay": ["SFOE"],
        "sacramento": ["SMFN"],
        "reno": ["RNOS"],
    }


def test_a_set_gives_up_on_a_held_lock_and_saves_nothing(
    nct_flows_file: Path, fake_clock: _FakeClock, capsys: pytest.CaptureFixture[str]
):
    assert do_flow("SFOW SMFS RNOS")
    before = nct_flows_file.read_bytes()
    capsys.readouterr()
    with flow_setting.settings_lock():
        assert not do_flow("SFOE")
    captured = capsys.readouterr()
    assert captured.err == (
        f"Can't save the flows to {nct_flows_file}: another zoa is using it\n"
    )
    assert captured.out == ""
    assert nct_flows_file.read_bytes() == before
    assert set(fake_clock.pauses) == {0.02}
    assert fake_clock.now == pytest.approx(2.0, abs=0.021)
    assert do_flow("SFOE")


def test_a_lookup_reads_through_a_held_lock(
    fake_clock: _FakeClock, capsys: pytest.CaptureFixture[str]
):
    assert do_flow("SFOE SMFN RNON")
    capsys.readouterr()
    with flow_setting.settings_lock():
        assert resolve_xfer_flows(None) == ({"SFOE", "SMFN", "RNON"}, [], [])
        assert do_flow("")
    assert capsys.readouterr().out == "Flows: SFOE SMFN RNON (set just now)\n"
    assert fake_clock.pauses


def test_a_lookup_holds_the_lock_while_it_reads(monkeypatch: pytest.MonkeyPatch):
    assert do_flow("SFOE")
    events: list[str] = []
    read_file, take, release = (
        flow_setting.read_setting_file,
        flow_setting._open_lock,
        flow_setting._release,
    )
    monkeypatch.setattr(
        flow_setting, "_open_lock", lambda: (events.append("lock"), take())[1]
    )
    monkeypatch.setattr(
        flow_setting,
        "read_setting_file",
        lambda: (events.append("read"), read_file())[1],
    )
    monkeypatch.setattr(
        flow_setting, "_release", lambda lock: (events.append("release"), release(lock))
    )
    resolve_xfer_flows(None)
    assert events == ["lock", "read", "release"]


def test_a_set_deletes_leftover_temporaries_before_it_releases_the_lock(
    nct_flows_file: Path, monkeypatch: pytest.MonkeyPatch
):
    leftover = nct_flows_file.with_name(f"{nct_flows_file.name}.1.tmp")
    leftover.parent.mkdir()
    leftover.touch()
    os.utime(leftover, (0, 0))
    left_at_release: list[bool] = []
    release = flow_setting._release
    monkeypatch.setattr(
        flow_setting,
        "_release",
        lambda lock: (left_at_release.append(leftover.exists()), release(lock)),
    )
    assert do_flow("SFOE")
    assert left_at_release == [False]


def test_a_lookup_reads_when_the_lock_file_cant_be_made(nct_flows_file: Path):
    assert do_flow("SFOE")
    lock = nct_flows_file.with_name("nct_flows.lock")
    lock.unlink()
    lock.mkdir()
    assert resolve_xfer_flows(None)[0] == {"SFOE", "SMFS", "RNOS"}


@pytest.mark.parametrize("folder_exists", [False, True])
def test_a_lookup_without_a_setting_makes_no_lock_file(
    nct_flows_file: Path, folder_exists: bool
):
    if folder_exists:
        nct_flows_file.parent.mkdir()
    resolve_xfer_flows(None)
    assert do_flow("")
    assert not nct_flows_file.with_name("nct_flows.lock").exists()


def test_a_killed_holder_leaves_no_lock(
    nct_flows_file: Path, monkeypatch: pytest.MonkeyPatch
):
    assert do_flow("SFOW SMFS RNOS")
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD_THE_LOCK, str(nct_flows_file)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    with holder:
        try:
            assert holder.stdout is not None
            assert holder.stdout.readline() == "held\n"
            with monkeypatch.context() as patched:
                _FakeClock(patched)
                assert not do_flow("SFOE")
        finally:
            holder.kill()
            holder.wait(HANG_GUARD_SECONDS)
    monkeypatch.setattr(flow_setting, "LOCK_WAIT_SECONDS", HANG_GUARD_SECONDS)
    assert do_flow("SFOE")
    assert _stored_flows(nct_flows_file)["bay"] == ["SFOE"]
