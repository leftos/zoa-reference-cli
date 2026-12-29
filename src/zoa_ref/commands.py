"""Shared command implementations for CLI and interactive modes."""

import re
import webbrowser
from collections.abc import Callable, Iterable, Iterator
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import click
from playwright.sync_api import Page

from . import config, flow_setting
from .atis import ATIS_AIRPORTS, fetch_all_atis, fetch_atis
from .browser import BrowserSession, _calculate_viewport_size
from .cache import get_airac_for_caching, get_processed_pdf_path, link_stable_pdf
from .charts import (
    ChartInfo,
    ChartMatch,
    ChartQuery,
    detect_pdf_view_mode,
    download_and_merge_pdfs,
    download_and_rotate_pdf,
    download_pdf,
    fetch_charts_from_api,
    filter_charts_by_category,
    find_airport_page_in_min_chart,
    find_all_chart_pages,
    is_category_code,
    lookup_chart,
    lookup_chart_with_pages,
    search_chart_cifp,
    strip_pdf_metadata,
)
from .cli_utils import open_in_browser, wait_for_input_or_close
from .descent import calculate_descent, calculate_fix_descent
from .display import (
    display_aircraft,
    display_airlines,
    display_airport_codes,
    display_atis,
    display_chart_matches,
    display_descent,
    display_fix_descent,
    display_mea,
    display_metar,
    display_navaids,
    display_positions,
    display_procedure_matches,
    display_routes,
    display_scratchpad_facilities,
    display_scratchpads,
    display_xfer,
    format_pacp_lines,
    format_xfer_line,
)
from .frequency import record_airport
from .icao import (
    CodesPage,
    open_codes_browser,
    search_aircraft,
    search_airline,
    search_airport_code,
)
from .input import prompt_single_choice
from .nasr import ensure_nasr_data
from .navaids import search_navaids
from .nct_routes import (
    DEFAULT_FLOWS,
    FLOW_AREAS,
    FlowError,
    UnknownClassError,
    UnknownSectorError,
    XferAnswer,
    XferQuery,
    alternative_flows,
    flow_names,
    in_flow_order,
    lookup,
    named_areas,
    names_every_area,
    parse_flows,
    stale_documents,
)
from .positions import open_positions_browser, search_positions
from .procedures import (
    AIRPORT_ALIASES,
    ProcedureInfo,
    ProcedureMatch,
    ProcedureQuery,
    fetch_procedures_list,
    find_heading_page,
    find_procedure_by_name,
    find_text_in_section,
    list_all_procedures,
)
from .procedures import (
    _download_pdf as download_procedure_pdf,
)
from .routes import open_routes_browser, search_routes
from .scratchpads import get_scratchpads, list_facilities


@contextmanager
def _open_page(session: BrowserSession) -> Iterator[Page]:
    """Open a page on the session, and close it on every exit."""
    page = session.new_page()
    try:
        yield page
    finally:
        page.close()


def prompt_procedure_choice(matches: list[ProcedureMatch]) -> ProcedureInfo | None:
    """Prompt user to select from numbered matches."""
    idx = prompt_single_choice(len(matches))
    if idx is not None:
        return matches[idx - 1].procedure
    return None


def prompt_chart_choice(matches: list[ChartMatch]) -> ChartInfo | None:
    """Prompt user to select from numbered chart matches."""
    idx = prompt_single_choice(len(matches))
    if idx is not None:
        return matches[idx - 1].chart
    return None


def sanitize_chart_filename(airport: str, chart_name: str) -> str:
    """Convert chart name to a clean, descriptive filename.

    Rules:
    - Keep CAT designations from parentheses (e.g., SA CAT I, CAT II - III)
    - Remove all other parenthesized content (RNAV, RNP, GPS, etc.)
    - Remove the word RWY
    - Strip standalone hyphens
    - Replace spaces with underscores
    - Convert trailing number words (ONE, TWO, etc.) to digits without underscore
    """
    # Reverse mapping: word -> digit for chart iteration numbers
    word_to_digit = {
        "ONE": "1",
        "TWO": "2",
        "THREE": "3",
        "FOUR": "4",
        "FIVE": "5",
        "SIX": "6",
        "SEVEN": "7",
        "EIGHT": "8",
        "NINE": "9",
    }

    name = chart_name
    # Extract CAT designations from parentheses before removal
    cat_matches = re.findall(r"\(([^)]*CAT[^)]*)\)", name)
    cat_suffix = ""
    if cat_matches:
        cat_text = cat_matches[0]
        cat_text = re.sub(r"\s+-\s+", "_", cat_text)  # Strip standalone hyphens
        cat_text = re.sub(r"\s+", "_", cat_text)
        cat_suffix = "_" + cat_text
    # Remove anything in parentheses
    name = re.sub(r"\s*\([^)]*\)", "", name)
    # Remove 'RWY' word
    name = re.sub(r"\bRWY\b", "", name)
    # Remove special chars (keep alphanumeric, spaces, hyphens)
    name = re.sub(r"[^\w\s-]", "", name)
    # Strip standalone hyphens (surrounded by spaces)
    name = re.sub(r"\s+-\s+", " ", name)
    # Collapse multiple spaces and convert to underscores
    name = re.sub(r"\s+", "_", name.strip())
    # Remove any trailing/leading underscores
    name = name.strip("_")
    # Convert trailing number words to digits (e.g., SCTWN_FOUR -> SCTWN4)
    for word, digit in word_to_digit.items():
        if name.endswith(f"_{word}"):
            name = name[: -len(word) - 1] + digit
            break
    # Extract runway number from end and move after airport (e.g., ILS_OR_LOC_15 -> RWY15_ILS_OR_LOC)
    runway_match = re.search(r"_(\d{1,2}[LRC]?)$", name)
    if runway_match:
        runway = runway_match.group(1)
        name = name[: runway_match.start()]
        return f"ZOA_{airport}_RWY{runway}_{name}{cat_suffix}.pdf"
    return f"ZOA_{airport}_{name}{cat_suffix}.pdf"


def sanitize_procedure_filename(procedure_name: str) -> str:
    """Convert procedure name to a clean, descriptive filename.

    Example: "Sacramento ATCT SOP" -> "ZOA_SMF_SOP.pdf"
    Example: "Northern California TRACON LOA" -> "ZOA_NCT_LOA.pdf"
    """
    # Build reverse mapping: city name -> airport code
    city_to_code = {name.upper(): code for code, name in AIRPORT_ALIASES.items()}
    # Add multi-word variants
    city_to_code["SAN FRANCISCO"] = "SFO"
    city_to_code["SAN JOSE"] = "SJC"
    city_to_code["OAKLAND CENTER"] = "ZOA"
    city_to_code["NORTHERN CALIFORNIA TRACON"] = "NCT"
    city_to_code["NORTHERN CALIFORNIA"] = "NCT"
    city_to_code["RENO-TAHOE"] = "RNO"

    # Detect document type (LOA takes precedence over SOP)
    doc_type = "SOP"
    if re.search(r"\bLOA\b", procedure_name, re.IGNORECASE):
        doc_type = "LOA"

    name = procedure_name
    # Remove parenthesized codes like (NCT), (FAT) - they're redundant
    name = re.sub(r"\s*\([A-Z]{2,4}\)", "", name)
    # Replace city names with airport codes (case-insensitive)
    for city, code in sorted(city_to_code.items(), key=lambda x: -len(x[0])):
        pattern = re.compile(re.escape(city), re.IGNORECASE)
        name = pattern.sub(code, name)
    # Replace slashes with underscores before removing special chars
    name = name.replace("/", "_")
    # Remove special chars (keep alphanumeric, spaces, hyphens)
    name = re.sub(r"[^\w\s-]", "", name)
    # Remove "SOP" and "LOA" since doc_type is in the prefix
    name = re.sub(r"\b(SOP|LOA)\b", "", name, flags=re.IGNORECASE)
    # Clean up standalone hyphens and multiple spaces
    name = re.sub(r"\s+-\s+", "_", name)
    name = re.sub(r"\s+", "_", name.strip())
    name = re.sub(r"_+", "_", name)  # Collapse multiple underscores
    name = name.strip("_")
    return f"ZOA_{name}_{doc_type}.pdf"


def _stable_path(cache_path: Path) -> Path:
    """Return a stable, AIRAC-independent path for an opened processed PDF.

    Falls back to the cycle path when the link cannot be created, so the PDF
    still opens.
    """
    try:
        return link_stable_pdf(cache_path)
    except OSError as e:
        click.echo(
            f"Warning: could not create stable link for {cache_path.name} ({e});"
            " opening cycle path",
            err=True,
        )
        return cache_path


def open_procedure_pdf(procedure: ProcedureInfo, page_num: int = 1) -> None:
    """Open a procedure PDF at a specific page."""
    click.echo(f"Opening: {procedure.name}")
    if page_num > 1:
        click.echo(f"  Page: {page_num}")

    # Download PDF to cache with descriptive name
    pdf_data = download_procedure_pdf(procedure.full_url)
    if pdf_data:
        # Strip metadata so browser shows our filename
        clean_pdf = strip_pdf_metadata(pdf_data)
        filename = sanitize_procedure_filename(procedure.name)
        airac = get_airac_for_caching()
        cache_path = get_processed_pdf_path(filename, airac)
        with open(cache_path, "wb") as f:
            f.write(clean_pdf)

        stable_path = _stable_path(cache_path)

        # Open with page fragment
        if page_num > 1:
            open_in_browser(str(stable_path), page=page_num, view="FitV")
        else:
            open_in_browser(str(stable_path), view="FitV")
    else:
        # Fall back to opening URL directly
        click.echo("Failed to download, opening URL directly...", err=True)
        pdf_url = procedure.full_url
        if page_num > 1:
            url_with_page = f"{pdf_url}#page={page_num}&zoom=FitV&view=FitV"
        else:
            url_with_page = f"{pdf_url}#zoom=FitV&view=FitV"
        webbrowser.open(url_with_page)


def open_chart_pdf(
    pdf_urls: list[str],
    airport: str,
    chart_name: str,
    rotation: int | None = None,
    session: "BrowserSession | None" = None,
    page_num: int | None = None,
) -> str | None:
    """Open chart PDF(s) in browser.

    Handles single and multi-page charts, optional rotation, and both
    system browser and Playwright browser modes.

    Args:
        pdf_urls: List of PDF URLs (1 for single-page, multiple for continuation pages)
        airport: Airport code for temp file naming
        chart_name: Chart name for display
        rotation: Rotation angle in degrees (0, 90, 180, 270).
                  If None, auto-detects from text orientation.
        session: If provided, use Playwright browser session; otherwise use system browser
        page_num: Optional page number to open at (1-based). Used for MIN charts.

    Returns:
        Path to opened file/URL, or None on failure.
    """
    num_pages = len(pdf_urls)

    if num_pages == 1:
        pdf_url = pdf_urls[0]

        if session is not None:
            # Playwright mode: check if already open (tab reuse)
            pw_page, was_existing = session.get_or_create_page(pdf_url)
            if was_existing:
                click.echo(f"Chart already open: {chart_name}")
            else:
                fragment = "zoom=FitV&view=FitV"
                if page_num:
                    fragment = f"page={page_num}&{fragment}"
                pw_page.goto(f"{pdf_url}#{fragment}")
                click.echo(f"Chart found: {chart_name}")
                if page_num:
                    click.echo(f"  Page: {page_num}")
            return pdf_url

        # System browser mode: download, optionally rotate, and open
        filename = sanitize_chart_filename(airport, chart_name)
        airac = get_airac_for_caching(pdf_url)
        cache_path = get_processed_pdf_path(filename, airac)

        if download_and_rotate_pdf(pdf_url, str(cache_path), rotation):
            view_mode = detect_pdf_view_mode(str(cache_path))
            click.echo(f"Opening chart: {chart_name}")
            if page_num:
                click.echo(f"  Page: {page_num}")
            stable_path = _stable_path(cache_path)
            open_in_browser(str(stable_path), view=view_mode, page=page_num)
            return str(stable_path)
        else:
            click.echo("Failed to download chart", err=True)
            # Fall back to opening URL directly (no rotation)
            fragment = "zoom=FitV&view=FitV"
            if page_num:
                fragment = f"page={page_num}&{fragment}"
            webbrowser.open(f"{pdf_url}#{fragment}")
            return pdf_url
    else:
        # Multi-page chart - merge pages
        click.echo(f"Chart has {num_pages} pages, merging...")

        filename = sanitize_chart_filename(airport, chart_name)
        airac = get_airac_for_caching(pdf_urls[0])
        cache_path = get_processed_pdf_path(filename, airac)

        if download_and_merge_pdfs(pdf_urls, str(cache_path), rotation):
            view_mode = detect_pdf_view_mode(str(cache_path))
            stable_path = _stable_path(cache_path)
            if session is not None:
                # Playwright mode
                page = session.new_page()
                page.goto(f"{stable_path.as_uri()}#zoom={view_mode}&view={view_mode}")
            else:
                # System browser mode
                open_in_browser(str(stable_path), view=view_mode)
            click.echo(f"Chart found: {chart_name} ({num_pages} pages)")
            return str(stable_path)
        else:
            click.echo("Failed to merge PDF pages, opening first page only")
            pdf_url = pdf_urls[0]
            if session is not None:
                page, was_existing = session.get_or_create_page(pdf_url)
                if not was_existing:
                    page.goto(f"{pdf_url}#zoom=FitV&view=FitV")
            else:
                webbrowser.open(f"{pdf_url}#zoom=FitV&view=FitV")
            return pdf_url


def list_procedures(
    no_cache: bool = False,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """List all available procedures grouped by category.

    Args:
        no_cache: If True, bypass cache
        headless_session: Shared headless session (interactive mode)
    """
    click.echo("Fetching procedures list...")

    own_session = headless_session is None
    if own_session:
        session = BrowserSession(headless=True)
        session.start()
    else:
        session = headless_session

    try:
        with _open_page(session) as page:
            by_category = list_all_procedures(page, use_cache=not no_cache)
    finally:
        if own_session:
            session.stop()

    if not by_category:
        click.echo("Failed to fetch procedures list.", err=True)
        return

    # Category display names
    category_names = {
        "policy": "Central Policy Statements",
        "enroute": "Enroute (Oakland Center)",
        "tracon": "TRACON",
        "atct": "Airport Traffic Control Tower",
        "loa_internal": "Internal Letters of Agreement",
        "loa_external": "External Letters of Agreement",
        "loa_military": "Military Letters of Agreement",
        "zak": "ZAK Documents",
        "quick_ref": "Quick Reference",
        "other": "Other",
    }

    # Display order
    display_order = [
        "policy",
        "enroute",
        "tracon",
        "atct",
        "loa_internal",
        "loa_external",
        "loa_military",
        "zak",
        "quick_ref",
        "other",
    ]

    for cat in display_order:
        if cat in by_category:
            procs = by_category[cat]
            display_name = category_names.get(cat, cat.title())
            click.echo(f"\n{display_name}:")
            click.echo("-" * 40)
            for proc in procs:
                click.echo(f"  {proc.name}")


def handle_sop_command(
    query: tuple[str, ...],
    list_procs: bool = False,
    no_cache: bool = False,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Handle sop/proc command logic.

    Args:
        query: Query tuple (procedure name, optional section, optional search text)
        list_procs: If True, list all available procedures
        no_cache: If True, bypass cache
        headless_session: Shared headless session (interactive mode)
    """
    # List mode
    if list_procs:
        list_procedures(no_cache, headless_session=headless_session)
        return

    # Parse query - pass tuple directly to preserve quoted strings
    if not query:
        click.echo("Usage: sop <query>  (e.g., sop OAK 2-2)")
        click.echo('       sop SJC "IFR Departures" SJCE  (multi-step lookup)')
        click.echo("       sop --list   (list all procedures)")
        return

    try:
        parsed = ProcedureQuery.parse(query)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        return

    # Track airport usage if the query looks like an airport code
    if parsed.procedure_term and len(parsed.procedure_term) <= 4:
        record_airport(parsed.procedure_term)

    click.echo(f"Looking up: {parsed.procedure_term}")
    if parsed.section_term:
        click.echo(f"  Section: {parsed.section_term}")
    if parsed.search_term:
        click.echo(f"  Search for: {parsed.search_term}")

    # Fetch procedures (cached)
    own_session = headless_session is None
    if own_session:
        session = BrowserSession(headless=True)
        session.start()
    else:
        session = headless_session

    try:
        with _open_page(session) as page:
            procedures = fetch_procedures_list(page, use_cache=not no_cache)
    finally:
        if own_session:
            session.stop()

    if not procedures:
        click.echo("Failed to fetch procedures list.", err=True)
        return

    # Find matching procedure
    procedure, matches = find_procedure_by_name(procedures, parsed)

    if not procedure:
        if matches:
            # Ambiguous - show numbered disambiguation prompt
            display_procedure_matches(matches)
            choice = prompt_procedure_choice(matches)
            if choice:
                procedure = choice
            else:
                return
        else:
            click.echo(f"No procedure found matching '{parsed.procedure_term}'")
            return

    # Determine page number
    page_num = 1
    if parsed.section_term and parsed.search_term:
        # Multi-step lookup: find text within section
        click.echo(
            f"Searching for '{parsed.search_term}' in section '{parsed.section_term}'..."
        )
        found_page = find_text_in_section(
            procedure, parsed.section_term, parsed.search_term, use_cache=not no_cache
        )
        if found_page:
            page_num = found_page
            click.echo(f"Found '{parsed.search_term}' at page {page_num}")
        else:
            # Fall back to just the section
            click.echo(
                f"'{parsed.search_term}' not found in section, trying section only..."
            )
            found_page = find_heading_page(
                procedure, parsed.section_term, use_cache=not no_cache
            )
            if found_page:
                page_num = found_page
                click.echo(f"Found section at page {page_num}")
            else:
                click.echo(
                    f"Section '{parsed.section_term}' not found, opening first page"
                )
    elif parsed.section_term:
        # Single section lookup
        click.echo(f"Searching for section '{parsed.section_term}'...")
        found_page = find_heading_page(
            procedure, parsed.section_term, use_cache=not no_cache
        )
        if found_page:
            page_num = found_page
            click.echo(f"Found section at page {page_num}")
        else:
            click.echo(f"Section '{parsed.section_term}' not found, opening first page")

    # Open PDF at page
    open_procedure_pdf(procedure, page_num)


def do_icao_lookup(
    search_type: str,
    query: str,
    browser: bool = False,
    no_cache: bool = False,
    codes_page: "CodesPage | None" = None,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Shared ICAO lookup for airline/airport/aircraft.

    Args:
        search_type: One of "airline", "airport", or "aircraft"
        query: Search query string
        browser: If True, open codes page in visible browser
        no_cache: If True, bypass cache
        codes_page: Persistent CodesPage for fast lookups (interactive mode)
        headless_session: Shared headless session (interactive mode)
    """
    # Map search type to functions and display
    search_funcs = {
        "airline": (search_airline, display_airlines, "airlines"),
        "airport": (search_airport_code, display_airport_codes, "airports"),
        "aircraft": (search_aircraft, display_aircraft, "aircraft"),
    }
    search_func, display_func, search_label = search_funcs[search_type]

    # Map codes_page methods
    codes_page_methods = {
        "airline": "search_airline",
        "airport": "search_airport",
        "aircraft": "search_aircraft",
    }

    # Try cache first (if not no_cache and not browser)
    if not no_cache and not browser:
        if codes_page is not None:
            # Use CodesPage method for cache lookup
            method = getattr(codes_page, codes_page_methods[search_type])
            result = method(query, use_cache=True)
        else:
            # Direct cache lookup
            result = search_func(None, query, use_cache=True)
        if result:
            display_func(result)
            return

    click.echo(f"Searching {search_label}: {query}...")

    if browser:
        # Browser mode: open codes page in visible browser
        if headless_session is None:
            session = BrowserSession(headless=False)
            session.start()
        else:
            # Create visible child session from headless
            session = headless_session.create_child_session(headless=False)

        try:
            page = session.new_page()
            success = open_codes_browser(page)
            if success:
                wait_for_input_or_close(
                    session, "Codes page open. Press Enter to close browser...", page
                )
            else:
                wait_for_input_or_close(
                    session,
                    "Failed to load codes page. Press Enter to close browser...",
                    page,
                )
        finally:
            # Always stop the session - it was created specifically for this command
            session.stop()
    else:
        # CLI mode: search and display
        if codes_page is not None:
            # Use persistent CodesPage
            if codes_page.ensure_ready():
                method = getattr(codes_page, codes_page_methods[search_type])
                result = method(query, use_cache=not no_cache)
                if result:
                    display_func(result)
                else:
                    click.echo(f"Failed to retrieve {search_label} codes.", err=True)
            else:
                click.echo(f"Failed to retrieve {search_label} codes.", err=True)
        elif headless_session is not None:
            # Use provided headless session
            with _open_page(headless_session) as page:
                result = search_func(page, query, use_cache=not no_cache)
            if result:
                display_func(result)
            else:
                click.echo(f"Failed to retrieve {search_label} codes.", err=True)
        else:
            # Create own session
            with BrowserSession(headless=True) as session:
                page = session.new_page()
                result = search_func(page, query, use_cache=not no_cache)
                if result:
                    display_func(result)
                else:
                    click.echo(f"Failed to retrieve {search_label} codes.", err=True)


def do_route_lookup(
    departure: str,
    arrival: str,
    browser: bool = False,
    show_all: bool = False,
    show_flights: bool = False,
    top_n: int = 5,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Shared route lookup.

    Args:
        departure: Departure airport code
        arrival: Arrival airport code
        browser: If True, open routes page in visible browser
        show_all: If True, show all real world routes (otherwise top N)
        show_flights: If True, include recent flights
        top_n: Number of real world routes to show (if not show_all)
        headless_session: Shared headless session (interactive mode)
    """
    departure = departure.upper()
    arrival = arrival.upper()
    record_airport(departure)
    record_airport(arrival)

    click.echo(f"Searching routes: {departure} -> {arrival}...")

    if browser:
        # Browser mode: open routes page in visible browser
        if headless_session is None:
            session = BrowserSession(headless=False)
            session.start()
        else:
            # Create visible child session from headless
            session = headless_session.create_child_session(headless=False)

        try:
            page = session.new_page()
            success = open_routes_browser(page, departure, arrival)
            if success:
                wait_for_input_or_close(
                    session, "Routes page open. Press Enter to close browser...", page
                )
            else:
                wait_for_input_or_close(
                    session,
                    "Failed to load routes page. Press Enter to close browser...",
                    page,
                )
        finally:
            # Always stop the session - it was created specifically for this command
            session.stop()
    else:
        # CLI mode: scrape and display
        own_session = headless_session is None
        if own_session:
            with BrowserSession(headless=True) as session:
                page = session.new_page()
                result = search_routes(page, departure, arrival)
                if result:
                    display_routes(
                        result,
                        max_real_world=None if show_all else top_n,
                        show_flights=show_flights,
                    )
                else:
                    click.echo("Failed to retrieve routes.", err=True)
        else:
            assert headless_session is not None
            with _open_page(headless_session) as page:
                result = search_routes(page, departure, arrival)
            if result:
                display_routes(
                    result,
                    max_real_world=None if show_all else top_n,
                    show_flights=show_flights,
                )
            else:
                click.echo("Failed to retrieve routes.", err=True)


def do_atis_lookup(
    airport: str | None,
    show_all: bool = False,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Shared ATIS lookup.

    Args:
        airport: Airport code, or "all" in any case for all airports (may be None
            if show_all is True)
        show_all: If True, fetch ATIS for all airports
        headless_session: Shared headless session (interactive mode)
    """
    show_all = show_all or (airport or "").upper() == "ALL"
    if not airport and not show_all:
        click.echo(f"Available airports: {', '.join(ATIS_AIRPORTS)}")
        click.echo("Error: Please specify an airport or use --all/-a", err=True)
        return

    click.echo("Fetching ATIS...")

    own_session = headless_session is None
    if own_session:
        session = BrowserSession(headless=True)
        session.start()
    else:
        session = headless_session

    try:
        with _open_page(session) as page:
            if show_all:
                result = fetch_all_atis(page)
                if result and result.atis_list:
                    display_atis(result.atis_list)
                else:
                    click.echo("Failed to retrieve ATIS.", err=True)
            elif airport:
                airport = airport.upper()
                record_airport(airport)
                if airport not in ATIS_AIRPORTS:
                    click.echo(f"Warning: {airport} is not a known ATIS airport")
                    click.echo(f"Available airports: {', '.join(ATIS_AIRPORTS)}")
                    return

                atis_info = fetch_atis(page, airport)
                if atis_info:
                    display_atis([atis_info])
                else:
                    click.echo(f"Failed to retrieve ATIS for {airport}.", err=True)
    finally:
        if own_session:
            session.stop()


def do_metar_lookup(stations: list[str]) -> None:
    """Shared METAR lookup.

    Args:
        stations: List of airport/station identifiers.
    """
    from .metar import fetch_metar, fetch_metars

    if not stations:
        click.echo("Error: Please specify one or more station identifiers", err=True)
        return

    try:
        if len(stations) == 1:
            result = fetch_metar(stations[0])
            if result:
                display_metar([result])
            else:
                click.echo(f"No METAR found for {stations[0].upper()}.", err=True)
        else:
            results = fetch_metars(stations)
            if results:
                display_metar(results)
            else:
                click.echo("No METARs found for the specified stations.", err=True)
    except RuntimeError as exc:
        click.echo(str(exc), err=True)


def _handle_category_lookup(
    airport: str,
    category_code: str,
    link_only: bool = False,
    rotation: int | None = None,
    visible_session: "BrowserSession | None" = None,
) -> str | None:
    """Handle chart lookup when the query is a category code.

    If there's only one chart in the category, opens it directly.
    If there are multiple charts, shows disambiguation UI.

    Args:
        airport: Airport code (e.g., "OAK")
        category_code: Chart category code (e.g., "APD", "HOT", "MIN")
        link_only: If True, just output the PDF URL; otherwise open in browser
        rotation: Rotation angle in degrees (0, 90, 180, 270).
        visible_session: Playwright session for tab management (interactive mode)

    Returns the PDF URL if found, None otherwise.
    """
    charts = fetch_charts_from_api(airport)
    if not charts:
        click.echo(f"No charts found for {airport}", err=True)
        return None

    category_charts = filter_charts_by_category(charts, category_code)
    if not category_charts:
        click.echo(f"No {category_code.upper()} charts found for {airport}", err=True)
        return None

    if len(category_charts) == 1:
        # Only one chart in category - open it directly
        chart = category_charts[0]
        all_pages = find_all_chart_pages(charts, chart)
        pdf_urls = [page.pdf_path for page in all_pages]
        page_num = None

        # For MIN charts, find the airport page
        if chart.chart_code == "MIN":
            click.echo("  Searching for airport in document...")
            pdf_data = download_pdf(pdf_urls[0])
            if pdf_data:
                page_num = find_airport_page_in_min_chart(pdf_data, airport)
                if page_num:
                    click.echo(f"  Found {airport} at page {page_num}")
                else:
                    click.echo(f"  {airport} not found in document")

        if link_only:
            for url in pdf_urls:
                click.echo(url)
            return pdf_urls[0]

        return open_chart_pdf(
            pdf_urls=pdf_urls,
            airport=airport,
            chart_name=chart.chart_name,
            rotation=rotation,
            session=visible_session,
            page_num=page_num,
        )
    else:
        # Multiple charts in category - show disambiguation UI
        # Convert to ChartMatch list for display
        matches = [ChartMatch(chart=c, score=1.0) for c in category_charts]
        display_chart_matches(matches)
        choice = prompt_chart_choice(matches)

        if choice:
            all_pages = find_all_chart_pages(charts, choice)
            pdf_urls = [page.pdf_path for page in all_pages]
            page_num = None

            # For MIN charts, find the airport page
            if choice.chart_code == "MIN":
                click.echo("  Searching for airport in document...")
                pdf_data = download_pdf(pdf_urls[0])
                if pdf_data:
                    page_num = find_airport_page_in_min_chart(pdf_data, airport)
                    if page_num:
                        click.echo(f"  Found {airport} at page {page_num}")
                    else:
                        click.echo(f"  {airport} not found in document")

            if link_only:
                for url in pdf_urls:
                    click.echo(url)
                return pdf_urls[0]

            return open_chart_pdf(
                pdf_urls=pdf_urls,
                airport=airport,
                chart_name=choice.chart_name,
                rotation=rotation,
                session=visible_session,
                page_num=page_num,
            )

    return None


def do_chart_lookup(
    query_str: str,
    link_only: bool = False,
    rotation: int | None = None,
    visible_session: "BrowserSession | None" = None,
) -> str | None:
    """Shared chart lookup using API.

    Args:
        query_str: The chart query string (e.g., "OAK CNDEL5")
        link_only: If True, just output the PDF URL; otherwise open in browser
        rotation: Rotation angle in degrees (0, 90, 180, 270).
                  If None, auto-detects from text orientation.
        visible_session: Playwright session for tab management (interactive mode)

    Returns the PDF URL if found, None otherwise.
    """
    # Check if the query is a category code (e.g., APD, HOT, MIN) BEFORE parsing
    # This avoids normalization transforming category codes (e.g., HOT -> HOT SPRINGS)
    query_parts = query_str.strip().upper().split()
    if len(query_parts) >= 2:
        airport = query_parts[0]
        raw_chart_term = " ".join(query_parts[1:])
        if is_category_code(raw_chart_term):
            record_airport(airport)
            click.echo(f"Looking up: {airport} - {raw_chart_term}")
            return _handle_category_lookup(
                airport,
                raw_chart_term,
                link_only=link_only,
                rotation=rotation,
                visible_session=visible_session,
            )

    try:
        parsed = ChartQuery.parse(query_str)
        record_airport(parsed.airport)
        click.echo(f"Looking up: {parsed.airport} - {parsed.chart_name}")
        if parsed.chart_type.value != "unknown":
            click.echo(f"  Detected type: {parsed.chart_type.value.upper()}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        return None

    pdf_urls, matched_chart, matches = lookup_chart_with_pages(parsed)

    if pdf_urls and matched_chart:
        chart_name = matched_chart.chart_name
        page_num = None

        # For MIN charts (TAKEOFF MINIMUMS, ALTERNATE MINIMUMS), find the airport page
        if matched_chart.chart_code == "MIN":
            click.echo("  Searching for airport in document...")
            pdf_data = download_pdf(pdf_urls[0])
            if pdf_data:
                page_num = find_airport_page_in_min_chart(pdf_data, parsed.airport)
                if page_num:
                    click.echo(f"  Found {parsed.airport} at page {page_num}")
                else:
                    click.echo(f"  {parsed.airport} not found in document")

        if link_only:
            # Just output URL(s), don't open
            for url in pdf_urls:
                click.echo(url)
            return pdf_urls[0]

        # Open the chart in browser
        return open_chart_pdf(
            pdf_urls=pdf_urls,
            airport=parsed.airport,
            chart_name=chart_name,
            rotation=rotation,
            session=visible_session,
            page_num=page_num,
        )

    # No unambiguous match found
    if matches:
        # Ambiguous match - show numbered disambiguation prompt
        display_chart_matches(matches)
        choice = prompt_chart_choice(matches)
        if choice:
            # Get all pages for the selected chart
            charts = fetch_charts_from_api(parsed.airport)
            all_pages = find_all_chart_pages(charts, choice)
            pdf_urls = [page.pdf_path for page in all_pages]
            page_num = None

            # For MIN charts, find the airport page
            if choice.chart_code == "MIN":
                click.echo("  Searching for airport in document...")
                pdf_data = download_pdf(pdf_urls[0])
                if pdf_data:
                    page_num = find_airport_page_in_min_chart(pdf_data, parsed.airport)
                    if page_num:
                        click.echo(f"  Found {parsed.airport} at page {page_num}")
                    else:
                        click.echo(f"  {parsed.airport} not found in document")

            if link_only:
                for url in pdf_urls:
                    click.echo(url)
                return pdf_urls[0]

            return open_chart_pdf(
                pdf_urls=pdf_urls,
                airport=parsed.airport,
                chart_name=choice.chart_name,
                rotation=rotation,
                session=visible_session,
                page_num=page_num,
            )
    else:
        click.echo(f"No charts found for {parsed.airport}", err=True)

    return None


def do_charts_browse(
    query_str: str,
    visible_session: "BrowserSession | None" = None,
) -> str | None:
    """Browse charts on Reference Tool page.

    Args:
        query_str: The chart query string (e.g., "OAK CNDEL5")
        visible_session: Playwright session for browsing (interactive mode)

    Returns the PDF URL if found, None otherwise.
    """
    try:
        parsed = ChartQuery.parse(query_str)
        click.echo(f"Opening charts browser: {parsed.airport} - {parsed.chart_name}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        return None

    own_session = visible_session is None
    if own_session:
        window_size = _calculate_viewport_size()
        session = BrowserSession(headless=False, window_size=window_size)
        session.start()
    else:
        session = visible_session

    try:
        page = session.new_page()
        pdf_url = lookup_chart(page, parsed)

        if pdf_url:
            # Modify the embedded PDF to fit to height
            page.evaluate("""() => {
                const obj = document.querySelector('object[data*=".PDF"]');
                if (obj && obj.data && !obj.data.includes('#')) {
                    obj.data = obj.data + '#zoom=FitV&view=FitV';
                }
            }""")
            click.echo("Chart found! Browse other charts in the browser window.")
        else:
            click.echo("Could not find chart. Browse manually in the browser window.")

        if own_session:
            wait_for_input_or_close(session, page=page)

        return pdf_url
    finally:
        if own_session:
            session.stop()


def do_position_lookup(
    query: str,
    browser: bool = False,
    no_cache: bool = False,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Handle position lookup.

    Args:
        query: Search query (matches name, TCP, callsign, or frequency)
        browser: If True, open positions page in visible browser
        no_cache: If True, bypass cache and fetch fresh data
        headless_session: Shared headless session (interactive mode)
    """
    click.echo(f"Searching positions: {query}...")

    if browser:
        # Browser mode: open positions page in visible browser
        if headless_session is None:
            session = BrowserSession(headless=False)
            session.start()
        else:
            session = headless_session.create_child_session(headless=False)

        try:
            page = session.new_page()
            success = open_positions_browser(page)
            if success:
                wait_for_input_or_close(
                    session,
                    "Positions page open. Press Enter to close browser...",
                    page,
                )
            else:
                wait_for_input_or_close(
                    session,
                    "Failed to load positions page. Press Enter to close browser...",
                    page,
                )
        finally:
            # Always stop the session - it was created specifically for this command
            session.stop()
    else:
        # CLI mode: search and display
        own_session = headless_session is None
        if own_session:
            with BrowserSession(headless=True) as session:
                page = session.new_page()
                result = search_positions(page, query, use_cache=not no_cache)
                if result:
                    display_positions(result)
                else:
                    click.echo("Failed to retrieve positions.", err=True)
        else:
            assert headless_session is not None
            with _open_page(headless_session) as page:
                result = search_positions(page, query, use_cache=not no_cache)
            if result:
                display_positions(result)
            else:
                click.echo("Failed to retrieve positions.", err=True)


def do_scratchpad_lookup(
    facility: str | None,
    list_facs: bool = False,
    no_cache: bool = False,
    headless_session: "BrowserSession | None" = None,
) -> None:
    """Handle scratchpad lookup.

    Args:
        facility: Facility name or code to look up
        list_facs: If True, list available facilities
        no_cache: If True, bypass cache and fetch fresh data
        headless_session: Shared headless session (interactive mode)
    """
    if list_facs:
        click.echo("Fetching available facilities...")

        own_session = headless_session is None
        if own_session:
            with BrowserSession(headless=True) as session:
                page = session.new_page()
                facilities = list_facilities(page, use_cache=not no_cache)
                if facilities:
                    display_scratchpad_facilities(facilities)
                else:
                    click.echo("Failed to retrieve facilities list.", err=True)
        else:
            assert headless_session is not None
            with _open_page(headless_session) as page:
                facilities = list_facilities(page, use_cache=not no_cache)
            if facilities:
                display_scratchpad_facilities(facilities)
            else:
                click.echo("Failed to retrieve facilities list.", err=True)
        return

    if not facility:
        click.echo("Usage: scratchpad <facility>  (e.g., scratchpad OAK)")
        click.echo("       scratchpad --list      (list available facilities)")
        return

    record_airport(facility)
    click.echo(f"Fetching scratchpads for: {facility}...")

    own_session = headless_session is None
    if own_session:
        with BrowserSession(headless=True) as session:
            page = session.new_page()
            result = get_scratchpads(page, facility, use_cache=not no_cache)
            if result:
                display_scratchpads(result)
            else:
                click.echo("Failed to retrieve scratchpads.", err=True)
    else:
        assert headless_session is not None
        with _open_page(headless_session) as page:
            result = get_scratchpads(page, facility, use_cache=not no_cache)
        if result:
            display_scratchpads(result)
        else:
            click.echo("Failed to retrieve scratchpads.", err=True)


def do_navaid_lookup(query: str) -> None:
    """Handle navaid lookup for one or more navaids.

    Args:
        query: Space-separated search queries (e.g., "LLC SWR BVL BAM")
    """
    # Ensure NASR data is available, showing errors if download fails
    if not ensure_nasr_data(["NAV"]):
        click.echo("Failed to download NASR navaid data from FAA.", err=True)
        return

    # Split query into individual identifiers
    identifiers = query.split()

    if len(identifiers) == 1:
        # Single navaid - use existing behavior
        result = search_navaids(query)
        display_navaids(result)
    else:
        # Multiple navaids - look up each one
        for ident in identifiers:
            result = search_navaids(ident)
            display_navaids(result)


def do_airway_lookup(airway_id: str, highlights: list[str] | None = None) -> None:
    """Look up an airway, or find all airways containing a fix.

    If the query matches an airway pattern (V/J/T/Q + digits), looks up that
    airway. Otherwise treats the query as a fix and shows all airways through it.

    Args:
        airway_id: Airway identifier (e.g., "V23") or fix name (e.g., "SUNOL")
        highlights: Optional list of fix identifiers to highlight in the display
    """
    # Normalize dots to spaces (aviation systems use . as separator)
    airway_id = re.sub(r"\.+", " ", airway_id).strip()
    if highlights:
        highlights = [re.sub(r"\.+", " ", h).strip() for h in highlights]

    # If query doesn't look like an airway ID, treat as a fix lookup
    if not re.match(r"^[VJQT]\d+$", airway_id.upper()):
        from .airways import find_airways_by_fix
        from .display import display_fix_airways

        result = find_airways_by_fix(airway_id)
        display_fix_airways(result)
        return

    # Ensure NASR data is available, showing errors if download fails
    if not ensure_nasr_data(["AWY"]):
        click.echo("Failed to download NASR airway data from FAA.", err=True)
        return

    from .airways import search_airway
    from .display import display_airway

    result = search_airway(airway_id, highlights)
    display_airway(result)


def do_descent_calc(current_str: str, second_str: str) -> None:
    """Calculate descent parameters for 3-degree glideslope.

    Args:
        current_str: Current altitude in FL-style (e.g., "100" for 10,000 ft)
        second_str: Target altitude (3 digits) or distance (1-2 digits or decimal)
    """
    try:
        result = calculate_descent(current_str, second_str)
        display_descent(result)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)


def do_fix_descent(from_ident: str, to_ident: str) -> None:
    """Calculate descent available between two fixes, airports, or navaids.

    Uses a 3-degree glideslope (318 ft/nm) to calculate how much altitude
    can be lost between two geographic points.

    Args:
        from_ident: Starting point identifier (fix, airport, or navaid)
        to_ident: Ending point identifier (fix, airport, or navaid)
    """
    try:
        result = calculate_fix_descent(from_ident, to_ident)
        display_fix_descent(result)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)


def do_setbrowser(browser: str | None = None) -> None:
    """Set or display the preferred browser for opening charts.

    Args:
        browser: Browser name to set (chrome, firefox, msedge, brave, opera),
                 or None to display current setting, or "clear"/"auto" to clear preference
    """
    from .cli_utils import (
        VALID_BROWSERS,
        clear_browser_preference,
        get_browser_preference,
        set_browser_preference,
    )

    if not browser:
        # Display current setting
        current = get_browser_preference()
        if current:
            click.echo(f"Current browser preference: {current}")
            click.echo("To change: setbrowser <browser>")
            click.echo("To clear (use auto-detect): setbrowser clear")
        else:
            click.echo("No browser preference set (using auto-detect)")
            click.echo(f"Valid browsers: {', '.join(VALID_BROWSERS)}")
            click.echo("To set: setbrowser <browser>")
        return

    browser_lower = browser.lower()

    # Handle clearing preference
    if browser_lower in ("clear", "auto", "none"):
        if clear_browser_preference():
            click.echo("Browser preference cleared - will auto-detect running browser")
        else:
            click.echo("Failed to clear browser preference", err=True)
        return

    # Set new preference
    if browser_lower not in VALID_BROWSERS:
        click.echo(
            f"Invalid browser: {browser}. Valid choices: {', '.join(VALID_BROWSERS)}",
            err=True,
        )
        return

    if set_browser_preference(browser_lower):
        click.echo(f"Browser preference set to: {browser_lower}")
    else:
        click.echo("Failed to save browser preference", err=True)


def do_sethotkey(ctx) -> None:
    """Enter hotkey capture mode and register a global hotkey.

    Args:
        ctx: InteractiveContext with hotkey_manager field.
    """
    import sys

    if sys.platform != "win32":
        click.echo("Global hotkeys are only supported on Windows.", err=True)
        return

    from .hotkey import (
        HotkeyManager,
        capture_hotkey,
        format_hotkey,
        save_hotkey_preference,
    )

    # Ensure manager exists
    if ctx.hotkey_manager is None:
        ctx.hotkey_manager = HotkeyManager()

    # Show current hotkey if any
    if ctx.hotkey_manager.is_registered:
        click.echo(f"Current hotkey: {ctx.hotkey_manager.current_hotkey_display}")
    else:
        click.echo("No hotkey currently registered.")
    click.echo()

    # Enter capture mode
    result = capture_hotkey()

    if result is None:
        click.echo("Hotkey setup cancelled.")
        return

    modifiers, vk_code = result
    display = format_hotkey(modifiers, vk_code)

    if ctx.hotkey_manager.register(modifiers, vk_code):
        click.echo(f"Hotkey registered: {display}")
        click.echo("Press this combination from any app to focus this terminal.")
        save_hotkey_preference(modifiers, vk_code)
    else:
        click.echo(f"Failed to register hotkey: {display}", err=True)
        click.echo("This combination may be in use by another application.")


def do_clear_hotkey(ctx) -> None:
    """Clear the registered global hotkey.

    Args:
        ctx: InteractiveContext with hotkey_manager field.
    """
    import sys

    if sys.platform != "win32":
        click.echo("Global hotkeys are only supported on Windows.", err=True)
        return

    from .hotkey import clear_hotkey_preference

    if ctx.hotkey_manager and ctx.hotkey_manager.is_registered:
        ctx.hotkey_manager.unregister()
        click.echo("Hotkey unregistered.")
    else:
        click.echo("No hotkey is currently registered.")

    clear_hotkey_preference()


# Chart type aliases for list command
CHART_TYPE_ALIASES = {
    "SID": "DP",
    "APP": "IAP",
    "TAXI": "APD",
}

VALID_CHART_TYPES = {"DP", "STAR", "IAP", "APD"}


def do_list_charts(
    airport: str, chart_type: str | None = None, search_term: str | None = None
) -> None:
    """List charts for an airport, optionally filtered by type and/or content.

    Args:
        airport: Airport code (e.g., "SFO", "OAK")
        chart_type: Optional chart type filter (DP, STAR, IAP, APD or aliases)
        search_term: Optional text to search for in chart PDF content
    """
    airport = airport.upper()
    record_airport(airport)

    # Normalize chart type
    filter_type = None
    if chart_type:
        chart_type = chart_type.upper()
        filter_type = CHART_TYPE_ALIASES.get(chart_type, chart_type)
        # Validate the chart type
        if filter_type not in VALID_CHART_TYPES:
            click.echo(
                f"Unknown chart type: {chart_type}. "
                f"Valid types: DP/SID, STAR, IAP/APP, APD/TAXI"
            )
            return

    # Build status message
    if filter_type and search_term:
        click.echo(
            f"Searching {filter_type} charts for {airport} "
            f"containing '{search_term}'..."
        )
    elif filter_type:
        click.echo(f"Fetching {filter_type} charts for {airport}...")
    elif search_term:
        click.echo(f"Searching charts for {airport} containing '{search_term}'...")
    else:
        click.echo(f"Fetching charts for {airport}...")

    charts_list = fetch_charts_from_api(airport)

    # Filter out continuation pages (CONT.1, CONT.2, etc.) - they are merged automatically
    if charts_list:
        charts_list = [c for c in charts_list if ", CONT." not in c.chart_name]

    # Filter by chart type if specified
    if filter_type and charts_list:
        charts_list = [c for c in charts_list if c.chart_code == filter_type]

    # Filter by content search if specified (using CIFP data)
    if search_term and charts_list:
        matching_charts = []
        for chart in charts_list:
            if search_chart_cifp(chart, search_term, airport):
                matching_charts.append(chart)
        charts_list = matching_charts

    if charts_list:
        if search_term:
            click.echo(f"\nCharts containing '{search_term}':")
        elif filter_type:
            click.echo(f"\n{filter_type} charts for {airport}:")
        else:
            click.echo(f"\nAvailable charts for {airport}:")
        click.echo("-" * 40)
        for chart_info in charts_list:
            if filter_type:
                # When filtered by type, don't show the type prefix
                click.echo(f"  {chart_info.chart_name}")
            else:
                type_str = chart_info.chart_code if chart_info.chart_code else "?"
                click.echo(f"  [{type_str:<4}] {chart_info.chart_name}")
    else:
        if search_term and filter_type:
            click.echo(
                f"No {filter_type} charts containing '{search_term}' "
                f"found for {airport}"
            )
        elif search_term:
            click.echo(f"No charts containing '{search_term}' found for {airport}")
        elif filter_type:
            click.echo(f"No {filter_type} charts found for {airport}")
        else:
            click.echo(f"No charts found for {airport}")


def _filter_by_runways(
    approaches: list,
    runways: list[str],
    get_runway: Callable,
) -> list:
    """Filter approaches by runway numbers.

    Supports partial matching: "17" matches "17", "17L", "17R".

    Args:
        approaches: List of approach items to filter
        runways: Runway numbers to filter by (e.g., ["17", "26"])
        get_runway: Function to extract runway from an approach item

    Returns:
        Filtered list of approaches
    """
    if not runways:
        return approaches

    # Normalize runway filters (strip leading zeros, uppercase)
    runway_filters = [r.upper().lstrip("0") for r in runways]

    filtered = []
    for item in approaches:
        rwy = get_runway(item)
        if rwy:
            # Strip leading zeros from runway for comparison
            rwy_normalized = rwy.lstrip("0")
            # Check if any filter matches (partial match for L/R/C variants)
            for rf in runway_filters:
                if rwy_normalized == rf or rwy_normalized.startswith(rf):
                    filtered.append(item)
                    break
    return filtered


def do_approaches_lookup(
    airport: str, star_or_fix: str, runways: list[str] | None = None
) -> None:
    """
    Look up approaches that connect to a STAR or use a specific fix.

    If star_or_fix ends with a digit (e.g., SCOLA1), it's treated as a STAR.
    Otherwise (e.g., FMG, KLOCK), it's treated as a fix/waypoint.

    Args:
        airport: Airport code (e.g., "RNO")
        star_or_fix: STAR name (e.g., "SCOLA1") or fix name (e.g., "FMG")
        runways: Optional list of runway numbers to filter by (e.g., ["17", "26"])
    """
    record_airport(airport)
    from .approaches import (
        find_approaches_by_fix,
        find_connected_approaches,
        format_connections,
        format_fix_approaches,
        is_star_name,
    )
    from .cifp import get_all_stars

    runways = runways or []

    if is_star_name(star_or_fix):
        # STAR lookup mode
        if runways:
            rwy_str = ", ".join(runways)
            click.echo(
                f"Analyzing STAR {star_or_fix} for {airport} (runways: {rwy_str})..."
            )
        else:
            click.echo(f"Analyzing STAR {star_or_fix} for {airport}...")

        star_analysis, connections = find_connected_approaches(airport, star_or_fix)

        if star_analysis is None:
            click.echo(f"\nCould not find STAR '{star_or_fix}' for {airport}")
            # Show available STARs
            stars = sorted(get_all_stars(airport))
            if stars:
                click.echo("\nAvailable STARs:")
                for star in stars:
                    click.echo(f"  - {star}")
            return

        # Filter by runways if specified
        if runways:
            connections = _filter_by_runways(
                connections, runways, lambda c: c.approach_runway
            )

        click.echo()
        click.echo(format_connections(star_analysis, connections))
    else:
        # Fix/waypoint lookup mode
        if runways:
            rwy_str = ", ".join(runways)
            click.echo(
                f"Finding approaches via {star_or_fix.upper()} for {airport} (runways: {rwy_str})..."
            )
        else:
            click.echo(f"Finding approaches via {star_or_fix.upper()} for {airport}...")

        result = find_approaches_by_fix(airport, star_or_fix)

        if result is None:
            click.echo(f"\nNo charts found for {airport}")
            return

        # Filter by runways if specified
        if runways and result.approaches:
            from .approaches import extract_runway_from_name

            def get_runway_from_tuple(item: tuple) -> str | None:
                approach_name = item[0]
                return extract_runway_from_name(approach_name)

            result.approaches = _filter_by_runways(
                result.approaches, runways, get_runway_from_tuple
            )

        click.echo()
        click.echo(format_fix_approaches(result))


def do_mea_lookup(route: str, altitude: int | None = None) -> None:
    """Look up MEA requirements for a route.

    Args:
        route: Route string containing airways (e.g., "SAC V25 MZB J80 RNO")
        altitude: Optional altitude in hundreds of feet (e.g., 100 = 10,000 ft)
    """
    # Normalize dots to spaces (aviation systems use . as separator)
    route = re.sub(r"\.+", " ", route)

    # Ensure NASR data is available, showing errors if download fails
    if not ensure_nasr_data(["NAV", "AWY"]):
        click.echo("Failed to download NASR data from FAA.", err=True)
        return

    from .mea import get_mea_for_route

    # Convert altitude from FL-style (hundreds of feet) to feet
    altitude_ft = altitude * 100 if altitude is not None else None

    if altitude_ft is not None:
        click.echo(f"Analyzing MEA for route at {altitude_ft:,} ft...")
    else:
        click.echo("Analyzing MEA for route...")

    result = get_mea_for_route(route, altitude_ft)
    display_mea(result)


def _unusable_setting_notice(problem: flow_setting.FlowSettingError) -> str:
    return f"Can't use the stored flows: {problem}. Set them again with: zoa flow SFOW SMFS RNOS"


def _area_names(areas: Iterable[str]) -> str:
    return " and ".join(area.capitalize() for area in areas)


def _age_notices(set_times: dict[str, datetime]) -> list[str]:
    """Say how old the stored flows a lookup uses are, when some are old.

    Args:
        set_times: When each area taken from the setting was set.
    """
    now = flow_setting.current_time()
    old = {
        area: set_at
        for area, set_at in set_times.items()
        if now - set_at > flow_setting.STALE_AFTER
    }
    if not old:
        return []
    age = flow_setting.describe_age(min(old.values()), now)
    if len(old) == 1:
        return [f"{_area_names(old)} flow was set {age}. Change it with: zoa flow"]
    subject = "Flows" if len(old) == len(FLOW_AREAS) else f"{_area_names(old)} flows"
    return [f"{subject} were set {age}. Change them with: zoa flow"]


def resolve_xfer_flows(
    flow_arg: str | None,
) -> tuple[frozenset[str], list[str], list[str]]:
    """Work out which flows an NCT handoff lookup uses.

    Typed flows win, then the stored ones, then the defaults, each area on its own.

    Args:
        flow_arg: The flows typed with the command. None, or text naming no flow, counts as none.

    Returns:
        The flows, the notices to print about where they came from, and the assumed areas
        no notice names, which matter only if another flow there changes the answer.

    Raises:
        FlowError: The typed flows aren't flows or can't run together.
    """
    typed = flow_arg or ""
    if names_every_area(typed):
        return parse_flows(typed, DEFAULT_FLOWS), [], []
    notices = []
    try:
        setting = flow_setting.load_flow_setting()
    except flow_setting.FlowSettingError as exc:
        setting = {}
        notices.append(_unusable_setting_notice(exc))
    effective = flow_setting.effective_flows(setting, typed)
    if not setting and not flow_names(typed):
        notices.append("Flow not set: assuming SFOW, SMFS, RNOS.")
        return effective.flows, notices, []
    notices += _age_notices(effective.set_times)
    return effective.flows, notices, effective.assumed


def do_flow(text: str) -> bool:
    """Show the stored NCT flows, or set the ones named.

    Args:
        text: Flow names separated by commas or whitespace. An area they don't name keeps
            its flow, and text naming no flow shows the setting.

    Returns:
        False after printing an error, True after printing the flows.
    """
    if not flow_names(text):
        return _show_flow_setting()
    try:
        chosen = parse_flows(text, DEFAULT_FLOWS)
        setting, problem = flow_setting.change_flow_setting(chosen, named_areas(text))
    except FlowError as exc:
        click.echo(str(exc), err=True)
        return False
    except OSError as exc:
        path = config.NCT_FLOWS_FILE
        click.echo(f"Can't save the flows to {path}: {exc.strerror or exc}", err=True)
        return False
    if problem is not None:
        click.echo(_unusable_setting_notice(problem), err=True)
    effective = flow_setting.effective_flows(setting, "")
    assumed = (
        f" ({_assumed_areas_text(effective.assumed)})" if effective.assumed else ""
    )
    click.echo(f"Flows: {' '.join(in_flow_order(effective.flows))}{assumed}")
    return True


def _assumed_areas_text(assumed: list[str]) -> str:
    return f"{_area_names(assumed)} not set, assumed"


def _show_flow_setting() -> bool:
    """Print the flows in use, the stored ones' ages and which are assumed.

    Returns:
        False after printing an error, True after printing the flows.
    """
    try:
        setting = flow_setting.load_flow_setting()
    except flow_setting.FlowSettingError as exc:
        click.echo(_unusable_setting_notice(exc), err=True)
        return False
    if not setting:
        click.echo("Flow not set: xfer assumes SFOW, SMFS, RNOS.")
        return True
    effective = flow_setting.effective_flows(setting, "")
    now = flow_setting.current_time()
    ages = {
        area: flow_setting.describe_age(set_at, now)
        for area, set_at in effective.set_times.items()
    }
    if not effective.assumed and len(set(ages.values())) == 1:
        shown = f"set {ages['bay']}"
    else:
        shown = ", ".join(
            f"{area.capitalize()} set {age}" for area, age in ages.items()
        )
    if effective.assumed:
        shown += f"; {_assumed_areas_text(effective.assumed)}"
    click.echo(f"Flows: {' '.join(in_flow_order(effective.flows))} ({shown})")
    return True


def _printed_answer(
    query: XferQuery, answer: XferAnswer, chosen: AbstractSet[str]
) -> list[tuple[object, ...]]:
    """Return what an answer prints for its rows and P-ACP lines, apart from padding."""
    printed: list[tuple[object, ...]] = []
    for row in answer.rows:
        printed.append((format_xfer_line(row, query, answer, chosen, 0),))
        for mismatch in answer.mismatches.get(row["id"], []):
            exit_row, entry_row, field = mismatch[:3]
            printed.append(
                (
                    field,
                    *(exit_row["from"], exit_row["page"], exit_row[field]),
                    *(entry_row["to"], entry_row["page"], entry_row[field]),
                )
            )
    printed.append(tuple(format_pacp_lines(query, answer)))
    return printed


def _assumed_flow_notices(
    query: XferQuery,
    answer: XferAnswer,
    chosen: AbstractSet[str],
    assumed: list[str],
) -> list[str]:
    """Name each assumed area where another flow would change what the lookup prints.

    Args:
        query: What was asked.
        answer: What the lookup found under the chosen flows.
        chosen: The flows the lookup used.
        assumed: The areas whose flow was neither typed nor stored.
    """
    printed = _printed_answer(query, answer, chosen)
    return [
        f"{area.capitalize()} flow not set: "
        f"assuming {' '.join(in_flow_order(chosen & FLOW_AREAS[area]))}."
        for area in assumed
        if any(
            _printed_answer(query, lookup(query, flows), flows) != printed
            for flows in alternative_flows(chosen, area)
        )
    ]


_DOCUMENT_NAMES = {"sop": "NCT SOP", "loa": "NCT-ZOA LOA"}


def _stale_document_notices() -> list[str]:
    """Name each downloaded document that differs from the one the data was reviewed from."""
    return [
        f"Your downloaded {_DOCUMENT_NAMES[doc.key]} differs from the one this data "
        f"was reviewed from ({doc.version}, {doc.date}). Check the answer against it."
        for doc in stale_documents()
    ]


def do_xfer_lookup(query: XferQuery, flow_arg: str | None) -> bool:
    """Look up an NCT handoff row and print the answer.

    Args:
        query: What was asked. The sector is an NCT sector, or zoa for the LOA's ZOA side.
        flow_arg: The flows to use. An area they don't name takes its stored or default flow.

    Returns:
        False after printing an error, True after printing an answer.
    """
    try:
        chosen, notices, assumed = resolve_xfer_flows(flow_arg)
        answer = lookup(query, chosen)
    except (FlowError, UnknownSectorError, UnknownClassError) as exc:
        click.echo(str(exc), err=True)
        return False
    notices += _assumed_flow_notices(query, answer, chosen, assumed)
    notices += _stale_document_notices()
    for notice in notices:
        click.echo(notice, err=True)
    display_xfer(query, answer, chosen)
    return True


def do_uses_lookup(
    fix_name: str,
    airport_filter: str | None = None,
    type_filter: str | None = None,
) -> None:
    """Find all procedures that contain a given fix/waypoint.

    Scans the CIFP data across all airports, optionally filtered.
    """
    from .cifp import find_fix_uses
    from .display import display_fix_uses

    result = find_fix_uses(
        fix_name, airport_filter=airport_filter, type_filter=type_filter
    )
    display_fix_uses(result)


def _split_procedure_name(airport: str, typed: str) -> tuple[str, str | None]:
    """Split a typed name into the procedure name and the transition, if any.

    A dotted name is always split. A name with spaces is split only when it is
    neither an approach name nor the name of a procedure as a whole. The part
    with a digit is the procedure, since procedure names have a number suffix
    (BDEGA4) and transitions don't (LEGGS).
    """
    from .cifp import find_matching_procedures, is_approach_name

    if "." in typed:
        first, second = typed.split(".", 1)
        return (second, first) if re.search(r"\d", second) else (first, second)
    if (
        " " not in typed
        or is_approach_name(typed)
        or find_matching_procedures(airport, typed)
    ):
        return typed, None

    first, second = typed.split(" ", 1)
    first_numbered = re.search(r"\d", first) is not None
    if first_numbered == (re.search(r"\d", second) is not None):
        return typed, None
    return (first, second) if first_numbered else (second, first)


def do_cifp_lookup(airport: str, procedure_name: str) -> None:
    """Look up procedure details from CIFP data.

    Displays waypoints with altitude and speed restrictions for a given
    SID, STAR, or approach procedure. Uses fuzzy matching if exact match
    not found. An approach name that means no approach is reported as not found,
    without guesses.

    Supports dot notation for transition selection:
      - leggs.bdega4 -> Show only LEGGS transition of BDEGA4

    Args:
        airport: Airport code (e.g., "RNO", "OAK")
        procedure_name: Procedure name (e.g., "SCOLA1", "CNDEL5", "ILS 17L")
                       Can include transition prefix: "LEGGS.BDEGA4"
    """
    from .cifp import (
        find_matching_procedures,
        get_procedure_detail,
        is_approach_name,
        list_all_procedures,
    )
    from .display import display_procedure_detail
    from .fuzzy import fuzzy_match

    record_airport(airport)

    procedure_name, transition = _split_procedure_name(airport, procedure_name)

    click.echo(f"Looking up procedure: {airport} {procedure_name}...")

    # First check if query matches multiple procedures (e.g., "ILS 17R" -> I17RX, I17RY, I17RZ)
    matching = find_matching_procedures(airport, procedure_name)
    if len(matching) > 1:
        # Multiple matches - need disambiguation
        click.echo(f"\nMultiple procedures match '{procedure_name}':")
        for i, proc_id in enumerate(matching, 1):
            click.echo(f"  {i}. {proc_id}")
        click.echo()
        choice = prompt_single_choice(len(matching))
        if choice is None:
            return
        procedure_name = matching[choice - 1]

    # Try exact match (or the single matching procedure)
    lookup_name = matching[0] if len(matching) == 1 else procedure_name
    result = get_procedure_detail(airport, lookup_name, transition)

    # If not found, try fuzzy matching. Not for an approach name, where a close
    # spelling is a different approach or runway
    if result is None and not is_approach_name(procedure_name):
        all_procedures = list_all_procedures(airport)
        if all_procedures:
            best_match, matches = fuzzy_match(procedure_name, all_procedures)

            if best_match:
                click.echo(f"  -> Matched: {best_match}")
                result = get_procedure_detail(airport, best_match, transition)
            elif matches:
                # Ambiguous - show options and prompt for selection
                click.echo(f"\nAmbiguous match for '{procedure_name}'. Did you mean:")
                top_matches = matches[:5]
                for i, m in enumerate(top_matches, 1):
                    click.echo(f"  {i}. {m.name} (score: {m.score:.0%})")
                click.echo()
                choice = prompt_single_choice(len(top_matches))
                if choice is None:
                    return
                selected = top_matches[choice - 1].name
                click.echo(f"  -> Selected: {selected}")
                result = get_procedure_detail(airport, selected, transition)

    if result is None:
        click.echo(f"Procedure '{procedure_name}' not found for {airport}", err=True)
        click.echo("\nHint: Try formats like:")
        click.echo("  - SID:      cifp OAK CNDEL5")
        click.echo("  - STAR:     cifp RNO SCOLA1")
        click.echo("  - Approach: cifp RNO ILS17L  or  cifp RNO RNAV17LZ")
        click.echo("  - With transition: cifp SFO LEGGS.BDEGA4")
        return

    display_procedure_detail(result)


def do_vatsim_radar(airports: list[str] | None, zoom: int | None) -> None:
    """Open VATSIM Radar, optionally centered on one or more airports.

    When multiple airports are given, centers on the midpoint between them.

    Args:
        airports: Airport identifiers to center on (e.g., ["SFO"] or ["SMF", "RNO"]).
        zoom: Optional zoom level for the map.
    """
    from .config import VATSIM_RADAR_URL
    from .waypoints import (
        WaypointInfo,
        _load_airport_references,
        get_point_coordinates,
    )

    if not airports:
        webbrowser.open(VATSIM_RADAR_URL)
        click.echo("Opened VATSIM Radar")
        return

    airport_refs = _load_airport_references()

    lats: list[float] = []
    lons: list[float] = []
    resolved: list[str] = []
    for apt in airports:
        apt_upper = apt.upper().strip()
        # Airports first, so a code shared by an airport and a VOR centers on the airport.
        coords: WaypointInfo | None = None
        for key in (apt_upper, f"K{apt_upper}", apt_upper.lstrip("K")):
            if key in airport_refs:
                lat, lon = airport_refs[key]
                coords = WaypointInfo(
                    ident=key,
                    name=None,
                    latitude=lat,
                    longitude=lon,
                    point_type="AIRPORT",
                )
                break
        if coords is None:
            coords = get_point_coordinates(apt_upper)
        if coords is None:
            click.echo(f"Could not find coordinates for '{apt_upper}'", err=True)
            return
        lats.append(coords.latitude)
        lons.append(coords.longitude)
        resolved.append(apt_upper)

    center_lat = sum(lats) / len(lats)
    center_lon = sum(lons) / len(lons)

    params = f"center={center_lon:.5f},{center_lat:.5f}"
    if zoom is not None:
        params += f"&zoom={zoom}"
    url = f"{VATSIM_RADAR_URL}?{params}"
    webbrowser.open(url)

    label = ", ".join(resolved)
    if len(resolved) > 1:
        click.echo(f"Opened VATSIM Radar centered between {label}")
    else:
        click.echo(f"Opened VATSIM Radar centered on {label}")
