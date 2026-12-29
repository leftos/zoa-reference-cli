"""Route lookup functionality for ZOA Reference Tool."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout

ROUTES_URL = "https://reference.oakartcc.org/routes"
TEC_HEADING = "TEC/AAR/ADR Routes"
LOA_HEADING = "LOA Routes"
REAL_WORLD_HEADING = "Real World Routes"
FLIGHTS_HEADING = "Individual Flights"  # the second table under Real World Routes

logger = logging.getLogger(__name__)
Section = TypeVar("Section")


class _UnreadableTableError(Exception):
    """A table has rows, and none has the cells its section needs."""


@dataclass
class TecAarAdrRoute:
    """TEC/AAR/ADR route entry."""

    dep_runway: str
    arr_runway: str
    types: str
    route: str


@dataclass
class LoaRule:
    """LOA (Letter of Agreement) rule entry."""

    route: str
    rnav: str
    notes: str


@dataclass
class RealWorldRoute:
    """Real-world route entry from historical data."""

    frequency: str
    route: str
    altitude: str


@dataclass
class RecentFlight:
    """Recent flight entry."""

    callsign: str
    aircraft_type: str
    route: str
    altitude: str


@dataclass
class RouteSearchResult:
    """Complete result of a route search."""

    departure: str
    arrival: str
    tec_aar_adr: list[TecAarAdrRoute]
    loa_rules: list[LoaRule]
    real_world: list[RealWorldRoute]
    recent_flights: list[RecentFlight]
    unread_sections: list[str]  # headings of sections that couldn't be read


def _fill_and_search(
    page: Page, departure: str, arrival: str, timeout: int = 30000
) -> bool:
    """
    Navigate to routes page with search params and wait for results.

    Uses URL query parameters instead of form filling because the Blazor
    Server app's SignalR-based model binding doesn't reliably pick up
    Playwright's .fill() events, causing stale search results.

    Returns True if search was successful.
    """
    url = f"{ROUTES_URL}?dep={departure}&dest={arrival}"
    page.goto(url, wait_until="networkidle", timeout=timeout)

    # Wait for the page to finish loading
    try:
        page.wait_for_selector("#departureInput", timeout=10000)
    except PlaywrightTimeout:
        print("Warning: Page load timeout, departure input not found")
        return False

    # The page goes network-idle before the search has run. The app fills in the
    # departure box when the search finishes, with or without results.
    try:
        page.wait_for_function(
            "() => document.querySelector('#departureInput')?.value !== ''",
            timeout=timeout,
        )
    except PlaywrightTimeout:
        print("Warning: Timeout waiting for route search to complete")
        return False

    return True


def _find_tables_after_h1(page: Page, h1_text: str) -> list:
    """
    Find all tables between the H1 with the given text and the next H1.

    Matches in document order rather than among the H1's siblings, because the
    page wraps some headings in their own container together with a button.
    """
    return page.locator(
        f"xpath=//table[preceding::h1[1][contains(normalize-space(.), '{h1_text}')]]"
    ).all()


def _click_and_wait(page: Page, button_text: str, selector: str) -> bool:
    """Click a toggle button and wait for more matches of selector.

    Does nothing if the page lacks the button or its label ends in "(0)", which
    means it has nothing more to show.

    Returns:
        False if the click brought no new matches in time.
    """
    button = page.locator("button", has_text=button_text)
    if button.count() == 0 or "(0)" in button.first.inner_text():
        return True

    before = page.locator(selector).count()
    button.first.click()
    try:
        page.wait_for_function(
            "([selector, before]) => document.querySelectorAll(selector).length > before",
            arg=[selector, before],
            timeout=5000,
        )
    except PlaywrightTimeout:
        return False
    return True


def _read_section(
    page: Page,
    heading: str,
    expand: Callable[[Page], None],
    parse: Callable[[list[Locator]], Section],
) -> Section | None:
    """Read a table of the section under the H1 with the given text.

    Args:
        page: The loaded routes page.
        heading: The section's full H1 text.
        expand: Reveals the section's hidden content before it is read.
        parse: Builds the result from the section's tables. It gets no tables
            when the page has no such section.

    Returns:
        What parse returns, or None if the section couldn't be read.
    """
    try:
        expand(page)
        h1 = page.locator(f"xpath=//h1[contains(normalize-space(.), '{heading}')]")
        present = h1.count() > 0
        tables = _find_tables_after_h1(page, heading) if present else []
        # The page shows a heading only along with its table.
        if present and not tables:
            return None
        return parse(tables)
    except (PlaywrightError, _UnreadableTableError):
        logger.debug("Reading the %r section failed", heading, exc_info=True)
        return None


def _expand_nothing(page: Page) -> None:
    """For the sections that show all their content."""


def _expand_real_world(page: Page) -> None:
    """The page hides infrequent routes behind a button."""
    button_text = "Show Infrequent Routes"
    if not _click_and_wait(page, button_text, "table tr"):
        print(f"Warning: Timeout waiting for '{button_text}'")


def _read_flights(page: Page) -> list[RecentFlight] | None:
    """Read the recent flights, the second table under Real World Routes.

    The page hides them behind a button. Returns None if they couldn't be read.
    """
    try:
        if not _click_and_wait(page, "Show Individual Flights", "table"):
            return None
        tables = _find_tables_after_h1(page, REAL_WORLD_HEADING)
        return _parse_flights(tables[1:2])
    except (PlaywrightError, _UnreadableTableError):
        logger.debug("Reading the recent flights failed", exc_info=True)
        return None


def _body_rows(table: Locator, min_cells: int) -> list[list[Locator]]:
    """Cells of each row after the header that has at least min_cells of them."""
    rows = [row.locator("td").all() for row in table.locator("tr").all()[1:]]
    usable = [cells for cells in rows if len(cells) >= min_cells]
    if rows and not usable:
        raise _UnreadableTableError(f"No row has {min_cells} cells")
    return usable


def _text(cell: Locator) -> str:
    return cell.inner_text().strip()


def _parse_tec_aar_adr(tables: list[Locator]) -> list[TecAarAdrRoute]:
    return [
        TecAarAdrRoute(
            dep_runway=_text(cells[0]),
            arr_runway=_text(cells[1]),
            types=_text(cells[2]),
            route=_text(cells[3]),
        )
        for table in tables[:1]
        for cells in _body_rows(table, 4)
    ]


def _parse_loa_rules(tables: list[Locator]) -> list[LoaRule]:
    """The page leaves out the RNAV column when no row uses it, and shows RNAV
    as a check mark icon rather than text.
    """
    return [
        LoaRule(
            route=_text(cells[0]),
            rnav="Yes" if len(cells) >= 3 and cells[1].locator("svg").count() else "",
            notes=_text(cells[-1]),
        )
        for table in tables[:1]
        for cells in _body_rows(table, 2)
    ]


def _parse_real_world(tables: list[Locator]) -> list[RealWorldRoute]:
    return [
        RealWorldRoute(
            frequency=_text(cells[0]),
            route=_text(cells[1]),
            altitude=_text(cells[2]),
        )
        for table in tables[:1]
        for cells in _body_rows(table, 3)
    ]


def _parse_flights(tables: list[Locator]) -> list[RecentFlight]:
    return [
        RecentFlight(
            callsign=_text(cells[0]),
            aircraft_type=_text(cells[1]),
            route=_text(cells[2]),
            altitude=_text(cells[3]),
        )
        for table in tables
        for cells in _body_rows(table, 4)
    ]


def search_routes(
    page: Page, departure: str, arrival: str, timeout: int = 30000
) -> RouteSearchResult | None:
    """
    Search for routes between two airports and scrape all results.

    Returns RouteSearchResult containing all scraped data, or None if search failed.
    """
    if not _fill_and_search(page, departure, arrival, timeout):
        return None

    # Small delay to ensure all tables are populated
    page.wait_for_timeout(500)

    real_world = _read_section(
        page, REAL_WORLD_HEADING, _expand_real_world, _parse_real_world
    )
    flights = _read_flights(page)
    tec_aar_adr = _read_section(page, TEC_HEADING, _expand_nothing, _parse_tec_aar_adr)
    loa_rules = _read_section(page, LOA_HEADING, _expand_nothing, _parse_loa_rules)
    in_page_order = (
        (TEC_HEADING, tec_aar_adr),
        (LOA_HEADING, loa_rules),
        (REAL_WORLD_HEADING, real_world),
        (FLIGHTS_HEADING, flights),
    )

    return RouteSearchResult(
        departure=departure,
        arrival=arrival,
        tec_aar_adr=tec_aar_adr or [],
        loa_rules=loa_rules or [],
        real_world=real_world or [],
        recent_flights=flights or [],
        unread_sections=[heading for heading, rows in in_page_order if rows is None],
    )


def open_routes_browser(
    page: Page, departure: str, arrival: str, timeout: int = 30000
) -> bool:
    """
    Navigate to routes page, fill the search form, and leave browser open.

    Used for --browser mode where user wants to manually browse results.
    Returns True if navigation was successful.
    """
    return _fill_and_search(page, departure, arrival, timeout)
