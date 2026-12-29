"""Tests that a failed load of navaids or chart lists is not kept."""

import http.client
import io
import json
import urllib.request
import zipfile

import pytest
from prompt_toolkit.document import Document

from zoa_ref import autocomplete, cache, nasr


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
    """Stands in for the FAA: drops every download until given a body."""

    def __init__(self):
        self.body: bytes | None = None
        self.urls: list[str] = []

    def urlopen(self, request, **kwargs):
        self.urls.append(request.full_url)
        return FakeResponse(self.body)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch, tmp_path):
    """Point every cache at an empty folder, with nothing loaded yet."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(nasr, "CACHE_DIR", tmp_path)
    nasr.clear_nasr_cache()
    yield tmp_path
    nasr.clear_nasr_cache()


@pytest.fixture
def server(monkeypatch):
    server = Server()
    monkeypatch.setattr(urllib.request, "urlopen", server.urlopen)
    return server


@pytest.fixture
def clock(monkeypatch):
    """Replace the clock that times how long a failed load is remembered."""
    clock = Clock()
    monkeypatch.setattr(nasr, "_monotonic", clock, raising=False)
    return clock


def _nav_line() -> str:
    line = [" "] * 805
    for start, value in (
        (0, "NAV1"),
        (4, "TST"),
        (8, "VORTAC"),
        (42, "TESTNAME"),
        (371, "37-43-33.240N"),
        (396, "122-13-24.900W"),
    ):
        line[start : start + len(value)] = value
    return "".join(line) + "\n"


def _nav_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("NAV.txt", _nav_line())
    return buffer.getvalue()


def _write_nav_file(content: str | None = None):
    folder = nasr.get_nasr_cache_path()
    folder.mkdir(parents=True, exist_ok=True)
    text = _nav_line() if content is None else content
    (folder / "NAV.txt").write_text(text, encoding="latin-1")


def _complete_navaid(completer) -> list[str]:
    document = Document("navaid T")
    return [c.text for c in completer.get_completions(document, None)]


def test_lookups_in_a_row_after_a_failure_download_once(server, clock):
    assert nasr.get_navaid_identifier("TESTNAME") is None
    assert nasr.get_navaid_identifier("TESTNAME") is None

    assert len(server.urls) == 1


def test_lookup_a_minute_after_a_failure_downloads_again(server, clock):
    assert nasr.get_navaid_identifier("TESTNAME") is None
    clock.now += 61
    server.body = _nav_zip()

    assert nasr.get_navaid_identifier("TESTNAME") == "TST"
    assert len(server.urls) == 2


def test_file_that_appears_within_the_minute_is_loaded(server, clock):
    assert nasr.get_navaid_identifier("TESTNAME") is None

    _write_nav_file()

    assert nasr.get_navaid_identifier("TESTNAME") == "TST"
    assert len(server.urls) == 1


def test_successful_load_is_kept(server, clock):
    server.body = _nav_zip()
    assert nasr.get_navaid_identifier("TESTNAME") == "TST"
    clock.now += 61

    assert nasr.get_navaid_identifier("TESTNAME") == "TST"
    assert len(server.urls) == 1


def test_direct_read_failure_holds_for_the_index(server, clock):
    assert nasr._load_navaid_data() == []
    assert nasr.get_navaid_identifier("TESTNAME") is None

    assert len(server.urls) == 1


def test_clearing_the_cache_forgets_a_failure(server, clock):
    assert nasr.get_navaid_identifier("TESTNAME") is None
    nasr.clear_nasr_cache()

    assert nasr.get_navaid_identifier("TESTNAME") is None
    assert len(server.urls) == 2


def test_completion_finds_a_file_that_arrives_later(server):
    completer = autocomplete.ZoaCompleter()
    assert _complete_navaid(completer) == []

    _write_nav_file()

    assert _complete_navaid(completer) == ["TST"]


def test_completion_does_not_download_a_second_time(server, clock):
    completer = autocomplete.ZoaCompleter()

    for _ in range(3):
        assert _complete_navaid(completer) == []
        clock.now += 61

    assert len(server.urls) == 1


def test_completion_after_a_load_that_raised(monkeypatch):
    calls = []

    def fail():
        calls.append(None)
        raise OSError("no cache folder")

    monkeypatch.setattr(autocomplete, "get_all_identifiers", fail)
    completer = autocomplete.ZoaCompleter()

    for _ in range(3):
        assert _complete_navaid(completer) == []

    assert len(calls) == 1


def test_completion_loads_a_file_replaced_by_a_good_one(server):
    completer = autocomplete.ZoaCompleter()
    _write_nav_file("")
    assert _complete_navaid(completer) == []

    _write_nav_file()

    assert _complete_navaid(completer) == ["TST"]
    assert server.urls == []


def test_completion_after_the_file_appears_during_a_failed_load(server, monkeypatch):
    def drop_while_another_session_writes(request, **kwargs):
        _write_nav_file()
        return server.urlopen(request, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", drop_while_another_session_writes)
    completer = autocomplete.ZoaCompleter()
    assert _complete_navaid(completer) == []

    assert _complete_navaid(completer) == ["TST"]
    assert len(server.urls) == 1


def test_empty_chart_list_is_not_cached(monkeypatch, empty_cache):
    monkeypatch.setattr(
        autocomplete, "fetch_charts_from_api", lambda airport, quiet=False: []
    )
    chart_cache = autocomplete.ChartListCache()

    chart_cache._fetch_worker(["OAK"])

    assert not chart_cache.has_airport("OAK")
    assert [path for path in empty_cache.rglob("*") if path.is_file()] == []


def test_stored_empty_chart_list_is_ignored():
    path = cache.get_chart_list_cache_path("OAK", cache.get_airac_for_caching())
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"charts": []}), encoding="utf-8")

    assert cache.get_cached_chart_list("OAK") is None
