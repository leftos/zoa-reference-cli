"""Route lookup functionality for ZOA Reference Tool."""

from dataclasses import dataclass
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout


ROUTES_URL = "https://reference.oakartcc.org/routes"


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


def _click_and_wait(page: Page, button_text: str, selector: str) -> None:
    """Click a toggle button and wait for more matches of selector.

    Does nothing if the page lacks the button or its label ends in "(0)", which
    means it has nothing more to show.
    """
    button = page.locator("button", has_text=button_text)
    if button.count() == 0 or "(0)" in button.first.inner_text():
        return

    before = page.locator(selector).count()
    button.first.click()
    try:
        page.wait_for_function(
            "([selector, before]) => document.querySelectorAll(selector).length > before",
            arg=[selector, before],
            timeout=5000,
        )
    except PlaywrightTimeout:
        print(f"Warning: Timeout waiting for '{button_text}'")


def _scrape_tec_aar_adr_table(page: Page) -> list[TecAarAdrRoute]:
    """Scrape the TEC/AAR/ADR Routes table (under 'TEC/AAR/ADR Routes' H1)."""
    routes = []

    try:
        tables = _find_tables_after_h1(page, "TEC/AAR/ADR")
        if not tables:
            return routes

        table = tables[0]  # First table under this H1
        rows = table.locator("tr").all()

        # Skip header row
        for row in rows[1:]:
            cells = row.locator("td").all()
            if len(cells) >= 4:
                routes.append(
                    TecAarAdrRoute(
                        dep_runway=cells[0].inner_text().strip(),
                        arr_runway=cells[1].inner_text().strip(),
                        types=cells[2].inner_text().strip(),
                        route=cells[3].inner_text().strip(),
                    )
                )
    except Exception:
        pass

    return routes


def _scrape_loa_rules_table(page: Page) -> list[LoaRule]:
    """Scrape the LOA table (under 'LOA Routes' H1).

    The page leaves out the RNAV column when no row uses it, and shows RNAV as a
    check mark icon rather than text.
    """
    rules = []

    try:
        tables = _find_tables_after_h1(page, "LOA Routes")
        if not tables:
            return rules

        table = tables[0]  # First table under this H1
        rows = table.locator("tr").all()

        # Skip header row
        for row in rows[1:]:
            cells = row.locator("td").all()
            if len(cells) >= 2:
                has_rnav = len(cells) >= 3 and cells[1].locator("svg").count() > 0
                rules.append(
                    LoaRule(
                        route=cells[0].inner_text().strip(),
                        rnav="Yes" if has_rnav else "",
                        notes=cells[-1].inner_text().strip(),
                    )
                )
    except Exception:
        pass

    return rules


def _scrape_real_world_and_recent_flights(
    page: Page,
) -> tuple[list[RealWorldRoute], list[RecentFlight]]:
    """
    Scrape both Real World Routes and Recent Flights tables.

    Both are under the 'Real World Routes' H1:
    - First table: Real World Routes
    - Second table: Recent Flights

    The page hides infrequent routes and recent flights behind buttons.
    """
    routes = []
    flights = []

    try:
        _click_and_wait(page, "Show Infrequent Routes", "table tr")
        _click_and_wait(page, "Show Individual Flights", "table")
        tables = _find_tables_after_h1(page, "Real World Routes")

        # First table: Real World Routes
        if len(tables) >= 1:
            table = tables[0]
            rows = table.locator("tr").all()
            for row in rows[1:]:
                cells = row.locator("td").all()
                if len(cells) >= 3:
                    routes.append(
                        RealWorldRoute(
                            frequency=cells[0].inner_text().strip(),
                            route=cells[1].inner_text().strip(),
                            altitude=cells[2].inner_text().strip(),
                        )
                    )

        # Second table: Recent Flights
        if len(tables) >= 2:
            table = tables[1]
            rows = table.locator("tr").all()
            for row in rows[1:]:
                cells = row.locator("td").all()
                if len(cells) >= 4:
                    flights.append(
                        RecentFlight(
                            callsign=cells[0].inner_text().strip(),
                            aircraft_type=cells[1].inner_text().strip(),
                            route=cells[2].inner_text().strip(),
                            altitude=cells[3].inner_text().strip(),
                        )
                    )

    except Exception:
        pass

    return routes, flights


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

    # Scrape Real World Routes and Recent Flights together (both under same H1)
    real_world, recent_flights = _scrape_real_world_and_recent_flights(page)

    return RouteSearchResult(
        departure=departure,
        arrival=arrival,
        tec_aar_adr=_scrape_tec_aar_adr_table(page),
        loa_rules=_scrape_loa_rules_table(page),
        real_world=real_world,
        recent_flights=recent_flights,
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
