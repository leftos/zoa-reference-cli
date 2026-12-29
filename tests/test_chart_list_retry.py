"""Chart-name completion tries a failed background fetch again."""

from __future__ import annotations

import logging
import threading
import urllib.error
import urllib.request

import pytest

from zoa_ref import autocomplete, cache, charts


@pytest.fixture(autouse=True)
def cache_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")


class Api:
    """Stand in for the charts API: no charts until it is told otherwise."""

    def __init__(self):
        self.names: list[str] = []
        self.threads: list[threading.Thread] = []
        self.quiet: list[bool] = []

    def fetch(self, airport: str, quiet: bool = False):
        self.threads.append(threading.current_thread())
        self.quiet.append(quiet)
        return [charts.ChartInfo(name, "", "", "", airport) for name in self.names]


@pytest.fixture
def api(monkeypatch):
    api = Api()
    monkeypatch.setattr(autocomplete, "fetch_charts_from_api", api.fetch)
    return api


def _failed_cache(now: list[float]) -> autocomplete.ChartListCache:
    """A chart list cache whose prefetch of OAK failed at time now[0]."""
    chart_cache = autocomplete.ChartListCache()
    chart_cache._clock = lambda: now[0]
    chart_cache.prefetch_airports({"OAK"})
    chart_cache._prefetch_thread.join()
    return chart_cache


def test_failed_fetch_is_not_retried_early(api):
    now = [100.0]
    chart_cache = _failed_cache(now)
    now[0] += 59

    assert chart_cache.get_charts("oak") == []

    assert chart_cache._retry_thread is None
    assert len(api.threads) == 1


def test_failed_fetch_is_retried_once_off_the_calling_thread(api):
    now = [100.0]
    chart_cache = _failed_cache(now)
    now[0] += 61
    api.names = ["CNDEL FIVE"]

    assert chart_cache.get_charts("oak") == []
    retry = chart_cache._retry_thread
    chart_cache.get_charts("OAK")
    retry.join()

    assert chart_cache._retry_thread is retry
    assert len(api.threads) == 2
    assert api.threads[1] is not threading.current_thread()
    assert api.quiet == [True, True]
    assert chart_cache.get_charts("OAK") == ["CNDEL FIVE"]


def test_airport_that_never_failed_starts_no_fetch(api):
    chart_cache = autocomplete.ChartListCache()
    chart_cache._clock = lambda: 1000.0

    assert chart_cache.get_charts("OAK") == []

    assert chart_cache._retry_thread is None
    assert api.threads == []


@pytest.fixture
def dropped(monkeypatch):
    def fail(*args, **kwargs):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(urllib.request, "urlopen", fail)


def test_quiet_fetch_logs_instead_of_printing(dropped, caplog, capsys):
    with caplog.at_level(logging.WARNING, logger=charts.__name__):
        assert charts.fetch_charts_from_api("OAK", quiet=True) == []

    assert capsys.readouterr() == ("", "")
    logged = [record.getMessage() for record in caplog.records]
    assert logged == ["Error fetching charts from API: <urlopen error no route>"]


def test_quiet_fetch_prints_nothing_with_no_log_set_up(dropped, monkeypatch, capsys):
    monkeypatch.setattr(logging.getLogger(charts.__name__), "propagate", False)

    charts.fetch_charts_from_api("OAK", quiet=True)

    assert capsys.readouterr() == ("", "")
