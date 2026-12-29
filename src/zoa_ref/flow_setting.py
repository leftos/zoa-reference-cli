"""The stored NCT flows: which flows are active in each area and when they were set.

Several copies of zoa can run at once, so the file is read and replaced under one lock.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections.abc import Iterator
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

from zoa_ref import config
from zoa_ref.nct_routes import (
    DEFAULT_FLOWS,
    FLOW_AREAS,
    VALID_FLOW_SETS,
    in_flow_order,
    named_areas,
    parse_flows,
)

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=12)
LEFTOVER_AFTER = timedelta(minutes=1)
LOCK_WAIT_SECONDS = 2.0
LOCK_RETRY_SECONDS = 0.02


class AreaSetting(NamedTuple):
    """One area's flows and the UTC time they were set."""

    flows: frozenset[str]
    set_at: datetime


FlowSetting = dict[str, AreaSetting]
"""The areas of ``FLOW_AREAS`` that were set. Empty when none ever was."""


class EffectiveFlows(NamedTuple):
    """The complete flow set in use, and where the areas nobody typed took theirs.

    ``set_times`` holds when each area taken from the setting was set, and ``assumed``
    the areas that took their default, both in the order of ``FLOW_AREAS``.
    """

    flows: frozenset[str]
    set_times: dict[str, datetime]
    assumed: list[str]


class FlowSettingError(ValueError):
    """A stored setting that can't be read or doesn't hold valid flows and times."""


def current_time() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(timezone.utc)


def lock_clock() -> float:
    """Return the seconds of a clock that never goes back, to bound the wait for the lock."""
    return time.monotonic()


def lock_pause(seconds: float) -> None:
    """Wait between two tries for the lock."""
    time.sleep(seconds)


def describe_age(set_at: datetime, now: datetime) -> str:
    """Say how long ago flows were set, rounded down.

    Args:
        set_at: When the flows were set. A time after now reads as just now.
        now: The current time.
    """
    minutes = int((now - set_at).total_seconds() // 60)
    hours = minutes // 60
    if minutes < 1:
        return "just now"
    if hours < 1:
        return f"{minutes} minute{'' if minutes == 1 else 's'} ago"
    if hours < 48:
        return f"{hours} hour{'' if hours == 1 else 's'} ago"
    return f"{hours // 24} days ago"


def effective_flows(setting: FlowSetting, typed: str) -> EffectiveFlows:
    """Work out the flows in use: the typed ones, then the stored ones, then the defaults.

    Args:
        setting: The stored flows.
        typed: Flow names separated by commas or whitespace, or a text naming none.

    Raises:
        FlowError: The typed flows aren't flows or can't run together.
    """
    fallback: set[str] = set()
    for area, flows in FLOW_AREAS.items():
        stored = setting.get(area)
        fallback |= DEFAULT_FLOWS & flows if stored is None else stored.flows
    typed_areas = named_areas(typed)
    untyped = [area for area in FLOW_AREAS if area not in typed_areas]
    return EffectiveFlows(
        parse_flows(typed, fallback),
        {area: setting[area].set_at for area in untyped if area in setting},
        [area for area in untyped if area not in setting],
    )


def load_flow_setting() -> FlowSetting:
    """Read the stored flows, under the lock when it can be had.

    Returns:
        The setting, which is empty when no flows were ever stored.

    Raises:
        FlowSettingError: The file can't be read or doesn't hold a valid setting.
    """
    try:
        config.NCT_FLOWS_FILE.stat()
    except FileNotFoundError:
        return {}
    except OSError:
        return read_setting_file()
    try:
        lock = _open_lock()
    except OSError:
        # Answering a lookup matters more than the lock, and the file is only ever
        # replaced whole.
        return read_setting_file()
    try:
        return read_setting_file()
    finally:
        _release(lock)


def change_flow_setting(
    chosen: AbstractSet[str], named: AbstractSet[str]
) -> tuple[FlowSetting, FlowSettingError | None]:
    """Store the flows of the areas named, keeping what the file holds for the others.

    The lock is held from the read to the replace, so a change made by another copy of
    zoa in between isn't lost. An unusable file counts as nothing stored.

    Args:
        chosen: A flow set holding the new flows of every area named.
        named: The areas of ``FLOW_AREAS`` to change.

    Returns:
        The setting now stored, and why the one before it couldn't be used, if so.

    Raises:
        OSError: The lock can't be had, or the folder or the file can't be written.
    """
    config.NCT_FLOWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with settings_lock():
        problem = None
        try:
            stored = read_setting_file()
        except FlowSettingError as exc:
            stored, problem = {}, exc
        now = current_time()
        setting = stored | {
            area: AreaSetting(frozenset(chosen & FLOW_AREAS[area]), now)
            for area in named
        }
        replace_setting_file(setting)
        _delete_leftovers(now)
    return setting, problem


@contextmanager
def settings_lock() -> Iterator[None]:
    """Hold the lock that covers every read and replace of the setting.

    It is an operating-system lock, which goes when its process does.

    Raises:
        TimeoutError: Another copy of zoa kept the lock for the whole wait.
        OSError: The lock file can't be opened.
    """
    lock = _open_lock()
    try:
        yield
    finally:
        _release(lock)


def read_setting_file() -> FlowSetting:
    """Read and check the setting's file, without taking the lock.

    Returns:
        The setting, which is empty when there is no file.

    Raises:
        FlowSettingError: The file can't be read or doesn't hold a valid setting.
    """
    path = config.NCT_FLOWS_FILE
    try:
        return _parse_setting(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise FlowSettingError(f"{path}: {exc.strerror or exc}") from exc
    except (TypeError, ValueError, OverflowError) as exc:
        raise FlowSettingError(f"{path}: {exc}") from exc


def replace_setting_file(setting: FlowSetting) -> None:
    """Replace the setting's file whole, without taking the lock.

    Raises:
        OSError: The file can't be written.
    """
    path = config.NCT_FLOWS_FILE
    content = {
        area: {"flows": in_flow_order(value.flows), "set_at": value.set_at.isoformat()}
        for area, value in setting.items()
    }
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(content) + "\n", encoding="utf-8", newline="\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _delete_leftovers(now: datetime) -> None:
    """Delete the temporary files of saves that were killed. The caller holds the lock.

    One that can't be deleted is logged, since the flows are saved all the same.
    """
    path = config.NCT_FLOWS_FILE
    newest = (now - LEFTOVER_AFTER).timestamp()
    for leftover in path.parent.glob(f"{path.name}.*.tmp"):
        try:
            if leftover.stat().st_mtime < newest:
                leftover.unlink()
        except OSError as exc:
            logger.warning("Can't delete the leftover file %s: %s", leftover, exc)


def _lock_path() -> Path:
    return config.NCT_FLOWS_FILE.with_suffix(".lock")


def _open_lock() -> int:
    """Open the lock file and wait for its lock, returning the descriptor that holds it."""
    descriptor = os.open(_lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _wait_for_lock(descriptor)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _wait_for_lock(descriptor: int) -> None:
    deadline = lock_clock() + LOCK_WAIT_SECONDS
    while not _try_lock(descriptor):
        if lock_clock() >= deadline:
            raise TimeoutError("another zoa is using it")
        lock_pause(LOCK_RETRY_SECONDS)


def _try_lock(descriptor: int) -> bool:
    """Take the lock without waiting, returning False when another holder has it."""
    try:
        if sys.platform == "win32":
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True


def _release(descriptor: int) -> None:
    try:
        if sys.platform == "win32":
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _parse_setting(data: Any) -> FlowSetting:
    """Read the file's JSON into a setting.

    Raises:
        TypeError: A part has the wrong JSON type.
        ValueError: No area or an unknown one is there, an area's flows can't run together,
            or a time has no zone or can't be read.
        OverflowError: A time is out of range in UTC.
    """
    if not isinstance(data, dict):
        raise TypeError("it isn't a JSON object")
    if not data:
        raise ValueError("it holds no area")
    unknown = data.keys() - FLOW_AREAS.keys()
    if unknown:
        raise ValueError(f"it holds unknown areas: {', '.join(sorted(unknown))}")
    return {area: _parse_area(value, area) for area, value in data.items()}


def _parse_area(value: Any, area: str) -> AreaSetting:
    """Read one area of the file, raising what ``_parse_setting`` raises."""
    if not isinstance(value, dict):
        raise TypeError(f"'{area}' isn't a JSON object")
    names, set_at_text = value.get("flows"), value.get("set_at")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise TypeError(f"the flows of '{area}' aren't a list of names")
    if frozenset(names) not in {flows & FLOW_AREAS[area] for flows in VALID_FLOW_SETS}:
        raise ValueError(f"'{' '.join(names)}' can't be the flows of '{area}'")
    if not isinstance(set_at_text, str):
        raise TypeError(f"the 'set_at' of '{area}' isn't a time")
    set_at = datetime.fromisoformat(set_at_text)
    if set_at.tzinfo is None:
        raise ValueError(f"the time '{set_at_text}' has no time zone")
    return AreaSetting(frozenset(names), set_at.astimezone(timezone.utc))
