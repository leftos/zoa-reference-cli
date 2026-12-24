"""Tests for scraping the Reference Tool's routes page in routes.py.

They run a local copy of the page's structure, not the live site.
"""

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from zoa_ref import routes

CHECK = "<svg></svg>"
LOA_RNAV = f"""<div><h1>LOA Routes</h1><button></button></div><div><table>
<tr><th>Route</th><th>RNAV</th><th>Notes</th></tr>
<tr><td>.Q174.FLCHR</td><td>{CHECK}</td><td>JETS, AoB FL310</td></tr>
<tr><td>.J92.BTY</td><td></td><td>JETS, AoB FL330</td></tr></table></div>"""
LOA_NO_RNAV = """<div><h1>LOA Routes</h1><button></button></div><div><table>
<tr><th>Route</th><th>Notes</th></tr>
<tr><td>..BOILE..</td><td>ZLA Overflights</td></tr></table></div>"""
TEC = """<div><h1>TEC/AAR/ADR Routes</h1><table>
<tr><th>Dep</th><th>Arr</th><th>Types</th><th>Route</th></tr>
<tr><td>Any</td><td>Any</td><td>Jet</td><td>OAK FEVTA</td></tr></table></div>"""
REAL_WORLD = """<div><h1>Real World Routes</h1><button></button></div><div><table id="rw">
<tr><th>Freq</th><th>Route</th><th>Altitude</th></tr>
<tr><td>368</td><td>SSTIK5 NTELL</td><td>FL330</td></tr></table></div>
<button onclick="setTimeout(() => document.querySelector('#rw').insertAdjacentHTML('beforeend',
 '<tr><td>1</td><td>GAPP7 OSI</td><td>FL290</td></tr>'), 200)">Show Infrequent Routes (1)</button>
<button onclick="setTimeout(() => this.insertAdjacentHTML('afterend',
 '<table><tr><th>Callsign</th></tr><tr><td>SWA1</td><td>B738</td><td>SSTIK5</td><td>FL310</td></tr></table>'), 200)">
Show Individual Flights</button>"""


def _document(results: str) -> str:
    """Page whose results and departure box only fill in 1.5 s after load."""
    return f"""<input id="departureInput"><div id="out"></div><template>{results}</template><script>
    setTimeout(() => {{
      document.querySelector('#out').append(document.querySelector('template').content);
      document.querySelector('#departureInput').value = 'SFO';
    }}, 1500)</script>"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except PlaywrightError as exc:
            pytest.skip(f"Chromium is not installed: {exc}")
        yield instance
        instance.close()


def _search(browser, results: str):
    page = browser.new_page()
    page.route(
        "**/*",
        lambda route: route.fulfill(content_type="text/html", body=_document(results)),
    )
    try:
        return routes.search_routes(page, "SFO", "LAS")
    finally:
        page.close()


def test_waits_for_results_and_reads_every_table(browser):
    result = _search(browser, TEC + LOA_RNAV + REAL_WORLD)

    assert [r.route for r in result.tec_aar_adr] == ["OAK FEVTA"]
    assert [(r.route, r.rnav, r.notes) for r in result.loa_rules] == [
        (".Q174.FLCHR", "Yes", "JETS, AoB FL310"),
        (".J92.BTY", "", "JETS, AoB FL330"),
    ]
    assert [r.route for r in result.real_world] == ["SSTIK5 NTELL", "GAPP7 OSI"]
    assert [f.callsign for f in result.recent_flights] == ["SWA1"]


def test_loa_table_without_rnav_column(browser):
    result = _search(browser, LOA_NO_RNAV)

    assert [(r.route, r.rnav, r.notes) for r in result.loa_rules] == [
        ("..BOILE..", "", "ZLA Overflights")
    ]


def test_search_with_no_routes_is_empty_not_failed(browser):
    result = _search(browser, "")

    assert result is not None
    assert not (result.tec_aar_adr or result.loa_rules or result.real_world)


def test_button_with_nothing_to_show_is_not_waited_on(browser, capsys):
    result = _search(
        browser, "<h1>Real World Routes</h1><button>Show Infrequent Routes (0)</button>"
    )

    assert result is not None
    assert "Timeout" not in capsys.readouterr().out
