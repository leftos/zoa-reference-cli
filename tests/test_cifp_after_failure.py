"""Tests that a failed CIFP load is not kept."""

import builtins
import http.client
import io
import urllib.request
import zipfile

import pytest
from click.testing import CliRunner

from tests.conftest import make_cifp_line
from zoa_ref import airways, cache, cifp, frequency, nasr, waypoints
from zoa_ref.cli import main


def _point_line(*fields: tuple[int, str]) -> str:
    """Build a record with a position in the coordinate columns, plus the given fields."""
    line = [" "] * 132
    for start, value in (*fields, (32, "N37370000"), (41, "W122220000")):
        line[start : start + len(value)] = value
    return "".join(line)


CIFP_CONTENT = (
    "\n".join(
        [
            make_cifp_line(),
            _point_line((0, "SUSAD "), (13, "OAK"), (21, "0")),
            _point_line((0, "SUSAP KSFOK2C"), (13, "TERMY")),
            _point_line((0, "SUSAP KSFOK2A"), (13, "SFO")),
            _point_line((0, "SUSAEA"), (13, "ENRTE")),
            _point_line((0, "SUSAEA"), (13, "ROZZA")),
            "SUSAER       V108        0100ROZZAK2EA0E    OL                        11650186     04700     17500                         637062405",
            "SUSAER       V108        0120SGD  K2D 0V    OL                        114001121168 03000     17500                         637082405",
        ]
    )
    + "\n"
)

# Each cached loader: how to call it, and what shows its data was read
LOADERS = {
    "approaches": (
        lambda: cifp.get_approaches_for_airport("SFO"),
        lambda got: "I28L" in got,
    ),
    "navaids": (lambda: cifp.get_navaids(), lambda got: "OAK" in got),
    "terminal": (
        lambda: cifp.get_terminal_waypoints("SFO"),
        lambda got: "TERMY" in got,
    ),
    "enroute-coordinates": (
        lambda: waypoints._load_enroute_waypoints(),
        lambda got: "ENRTE" in got,
    ),
    "terminal-coordinates": (
        lambda: waypoints._load_terminal_waypoints(),
        lambda got: "TERMY" in got,
    ),
    "airport-coordinates": (
        lambda: waypoints._load_airport_references(),
        lambda got: "SFO" in got,
    ),
    "airway": (
        lambda: airways.get_airway("V108"),
        lambda got: got is not None and got.fix_names == ["ROZZA", "SGD"],
    ),
}


class FakeResponse:
    def __init__(self, body: bytes | None):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self) -> bytes:
        if self.body is None:
            raise http.client.IncompleteRead(b"")
        return self.body


class Server:
    """Stands in for the FAA: drops every download until given a CIFP body."""

    def __init__(self):
        self.body: bytes | None = None
        self.cifp_urls: list[str] = []

    def urlopen(self, request, **kwargs):
        if "cifp" not in request.full_url.lower():
            return FakeResponse(None)
        self.cifp_urls.append(request.full_url)
        return FakeResponse(self.body)

    def recover(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("FAACIFP18", CIFP_CONTENT)
        self.body = buffer.getvalue()


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class CifpCache:
    """The CIFP cache path of the current cycle, inside the test's folder."""

    def __init__(self, folder):
        self.folder = folder
        self.path = folder / "FAACIFP18-first"

    def write(self, content: str = CIFP_CONTENT):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(content, encoding="latin-1")


@pytest.fixture(autouse=True)
def cifp_cache(monkeypatch, tmp_path):
    """Point every cache at an empty folder, with nothing loaded yet."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(nasr, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(frequency, "FREQ_FILE", tmp_path / "airport_freq.json")
    cifp_cache = CifpCache(tmp_path / "cifp")
    monkeypatch.setattr(cifp, "get_cifp_cache_path", lambda: cifp_cache.path)
    nasr.clear_nasr_cache()
    yield cifp_cache
    nasr.clear_nasr_cache()


@pytest.fixture(autouse=True)
def server(monkeypatch):
    server = Server()
    monkeypatch.setattr(urllib.request, "urlopen", server.urlopen)
    return server


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Replace the clock that times how long a failed download is remembered."""
    clock = Clock()
    monkeypatch.setattr(cifp, "_monotonic", clock, raising=False)
    return clock


@pytest.fixture(params=LOADERS)
def loader(request):
    return LOADERS[request.param]


def _write_nav_file():
    line = [" "] * 805
    for start, value in (
        (0, "NAV1"),
        (4, "SGD"),
        (8, "VORTAC"),
        (42, "SCAGGS ISLAND"),
        (371, "38-10-46.000N"),
        (396, "122-22-23.000W"),
    ):
        line[start : start + len(value)] = value
    folder = nasr.get_nasr_cache_path()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "NAV.txt").write_text("".join(line) + "\n", encoding="latin-1")


def test_file_that_appears_within_the_minute_is_used_at_once(
    loader, server, cifp_cache
):
    load, has_data = loader
    assert not load()

    cifp_cache.write()

    assert has_data(load())
    assert len(server.cifp_urls) == 1


def test_lookups_in_a_row_after_a_failure_download_once(loader, server, clock):
    load, _ = loader
    assert not load()
    clock.now += 59

    assert not load()
    assert len(server.cifp_urls) == 1


def test_lookup_a_minute_after_a_failure_downloads_again(loader, server, clock):
    load, has_data = loader
    assert not load()
    clock.now += 61
    server.recover()

    assert has_data(load())
    assert len(server.cifp_urls) == 2


def test_good_load_is_read_from_disk_once(loader, cifp_cache, monkeypatch):
    load, has_data = loader
    cifp_cache.write()
    opened = []
    real_open = builtins.open

    def counting_open(file, *args, **kwargs):
        if str(file) == str(cifp_cache.path):
            opened.append(file)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", counting_open)

    assert has_data(load())
    first_load = len(opened)

    assert has_data(load())
    assert first_load >= 1
    assert len(opened) == first_load


def test_new_cycle_file_is_read_afresh(loader, cifp_cache):
    load, has_data = loader
    cifp_cache.write()
    assert has_data(load())

    cifp_cache.path = cifp_cache.folder / "FAACIFP18-next"
    cifp_cache.write("\n")

    assert not load()


def test_half_read_coordinates_are_not_kept(cifp_cache, monkeypatch):
    cifp_cache.write()
    real_open = builtins.open

    def fail(file, *args, **kwargs):
        raise OSError("read failed")

    monkeypatch.setattr(builtins, "open", fail)
    assert waypoints._load_enroute_waypoints() == {}
    assert waypoints._load_terminal_waypoints() == {}
    assert waypoints._load_airport_references() == {}
    monkeypatch.setattr(builtins, "open", real_open)

    assert "ENRTE" in waypoints._load_enroute_waypoints()
    assert "TERMY" in waypoints._load_terminal_waypoints()
    assert "SFO" in waypoints._load_airport_references()


def test_airway_built_without_navaids_gets_coordinates_once_they_load(cifp_cache):
    cifp_cache.write()
    before = {fix.identifier: fix.latitude for fix in airways.get_airway("V108").fixes}
    assert before["ROZZA"] is not None
    assert before["SGD"] is None

    _write_nav_file()

    after = {fix.identifier: fix.latitude for fix in airways.get_airway("V108").fixes}
    assert after["SGD"] is not None


def _unavailable_lines(output: str) -> int:
    return output.count(cifp.CIFP_UNAVAILABLE)


@pytest.fixture
def failed_download(server, capsys):
    """One CIFP download has just failed; its output is already read."""
    assert cifp.ensure_cifp_data() is None
    capsys.readouterr()


def test_lookup_after_a_failure_says_so_once_without_downloading(
    failed_download, server, clock, capsys
):
    clock.now += 10

    assert cifp.ensure_cifp_data() is None

    assert _unavailable_lines(capsys.readouterr().out) == 1
    assert len(server.cifp_urls) == 1


def test_loaders_of_one_command_say_unavailable_once(failed_download, clock, capsys):
    clock.now += 10

    assert cifp.get_navaids() == {}
    assert cifp.get_terminal_waypoints("SFO") == {}
    assert cifp.get_approaches_for_airport("SFO") == {}

    assert _unavailable_lines(capsys.readouterr().out) == 1


def test_lookup_in_the_command_that_failed_adds_no_line(failed_download, clock, capsys):
    clock.now += 1

    assert cifp.get_navaids() == {}

    assert _unavailable_lines(capsys.readouterr().out) == 0


def test_lookup_that_downloads_again_prints_no_unavailable_line(
    failed_download, server, clock, capsys
):
    clock.now += 61

    assert cifp.ensure_cifp_data() is None

    assert _unavailable_lines(capsys.readouterr().out) == 0
    assert len(server.cifp_urls) == 2


def test_file_that_appears_prints_no_unavailable_line(
    failed_download, cifp_cache, clock, capsys
):
    clock.now += 10
    cifp_cache.write()

    assert cifp.ensure_cifp_data() == cifp_cache.path

    assert _unavailable_lines(capsys.readouterr().out) == 0


def test_cifp_command_after_a_failure_says_the_data_is_unavailable(
    failed_download, clock
):
    clock.now += 10

    result = CliRunner().invoke(main, ["cifp", "RNO", "SCOLA1"])

    assert _unavailable_lines(result.output) == 1, result.output


def test_airway_built_while_a_waypoint_read_failed_is_built_again(
    cifp_cache, monkeypatch
):
    cifp_cache.write()
    real_read = waypoints._read_enroute_waypoints

    def fail(path):
        raise OSError("read failed")

    monkeypatch.setattr(waypoints, "_read_enroute_waypoints", fail)
    before = {fix.identifier: fix.latitude for fix in airways.get_airway("V108").fixes}
    assert before["ROZZA"] is None

    monkeypatch.setattr(waypoints, "_read_enroute_waypoints", real_read)

    after = {fix.identifier: fix.latitude for fix in airways.get_airway("V108").fixes}
    assert after["ROZZA"] is not None


@pytest.mark.parametrize("command", ["distance", "bearing"])
def test_command_answers_after_a_failed_then_a_good_load(command, server, clock):
    runner = CliRunner()
    assert runner.invoke(main, [command, "SFO", "ENRTE"]).exit_code == 1

    clock.now += 61
    server.recover()
    result = runner.invoke(main, [command, "SFO", "ENRTE"])

    assert result.exit_code == 0, result.output
    assert "Distance:" in result.output
