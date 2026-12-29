"""Chart lookup functionality for ZOA Reference Tool."""

import http.client
import io
import json
import logging
import re
import urllib.request
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from zoa_ref.config import REFERENCE_BASE_URL
from zoa_ref.fuzzy import calculate_similarity as _calculate_similarity

if TYPE_CHECKING:
    from pypdf import PdfWriter

CHARTS_URL = f"{REFERENCE_BASE_URL}/charts"
CHARTS_API_URL = "https://charts-api.oakartcc.org/v1/charts"
USER_AGENT = "ZOA-Reference-CLI/1.0"

logger = logging.getLogger(__name__)
# Without a handler of its own, Python prints an unconfigured logger's warnings
logger.addHandler(logging.NullHandler())

# Airport code to city/airport name mapping for procedure name expansion
# Used to match queries like "RNO1" to "RENO ONE" at RNO airport
AIRPORT_NAMES = {
    "RNO": "RENO",
    "OAK": "OAKLAND",
    "SFO": "SANFRAN",  # Partial match for San Francisco
    "SJC": "SANJOSE",
    "SMF": "SACRAMENTO",
    "FAT": "FRESNO",
    "MRY": "MONTEREY",
    "SAC": "SACRAMENTO",
    "MOD": "MODESTO",
    "SCK": "STOCKTON",
    "RDD": "REDDING",
    "CIC": "CHICO",
    "STS": "SANTAROSA",
    "TRK": "TRUCKEE",
}

# Known chart category codes from the API
# These are valid chart_code values that can be used as category filters
CHART_CATEGORY_CODES = {
    "DP",  # Departure Procedures (SIDs)
    "STAR",  # Standard Terminal Arrival Routes
    "IAP",  # Instrument Approach Procedures
    "APD",  # Airport Diagrams
    "MIN",  # Minimums (Takeoff/Alternate)
    "LAH",  # LAHSO (Land and Hold Short Operations)
    "HOT",  # Hot Spots
    "DAU",  # Departure Area (DAU)
}

# Renamed chart_code values from the API mapped to the value used internally.
# The FAA changed the arrival-procedure code from "STAR" to "STR"; the rest of
# the codebase matches "STAR", so the incoming code is translated at ingestion.
_CHART_CODE_ALIASES = {
    "STR": "STAR",  # Standard Terminal Arrival Routes
}

# Known airport codes in ZOA
ZOA_AIRPORTS = [
    "SFO",
    "OAK",
    "SJC",
    "SMF",
    "RNO",
    "FAT",
    "MRY",
    "BAB",
    "APC",
    "CCR",
    "CIC",
    "HWD",
    "LVK",
    "MER",
    "MHR",
    "MOD",
    "NUQ",
    "PAO",
    "RDD",
    "RHV",
    "SAC",
    "SCK",
    "SNS",
    "SQL",
    "STS",
    "SUU",
    "TRK",
]


class ChartType(Enum):
    """Types of aviation charts."""

    SID = "sid"  # Standard Instrument Departure
    STAR = "star"  # Standard Terminal Arrival Route
    IAP = "iap"  # Instrument Approach Procedure
    APD = "apd"  # Airport Diagram
    UNKNOWN = "unknown"


@dataclass
class ChartQuery:
    """Parsed chart query."""

    airport: str
    chart_name: str
    chart_type: ChartType = ChartType.UNKNOWN

    @classmethod
    def parse(cls, query: str) -> "ChartQuery":
        """Parse a query string like 'OAK CNDEL5' into a ChartQuery."""
        parts = query.strip().upper().split()
        if len(parts) < 2:
            raise ValueError(
                f"Invalid query format: '{query}'. Expected 'AIRPORT CHART_NAME'"
            )

        airport = parts[0]
        chart_name = " ".join(parts[1:])

        # Normalize chart name: "CNDEL5" -> "CNDEL FIVE"
        # Pass airport for airport code expansion (e.g., "RNO1" at RNO -> "RENO ONE")
        chart_name = _normalize_chart_name(chart_name, airport)

        # Try to infer chart type from naming conventions
        chart_type = cls._infer_chart_type(chart_name)

        return cls(airport=airport, chart_name=chart_name, chart_type=chart_type)

    @staticmethod
    def _infer_chart_type(chart_name: str) -> ChartType:
        """Infer the chart type from naming conventions."""
        name = chart_name.upper()

        # IAPs have specific indicators
        if any(
            x in name for x in ["ILS", "LOC", "VOR", "RNAV", "RNP", "GPS", "NDB", "RWY"]
        ):
            return ChartType.IAP

        if "DIAGRAM" in name:
            return ChartType.APD

        # STARs often have ARRIVAL in name
        if "ARRIVAL" in name or "ARR" in name:
            return ChartType.STAR

        if "DEPARTURE" in name or "DEP" in name:
            return ChartType.SID

        return ChartType.UNKNOWN


def _normalize_chart_name(name: str, airport: str | None = None) -> str:
    """
    Normalize chart name for matching.

    Examples:
        CNDEL5 -> CNDEL FIVE
        HUSSH2 -> HUSSH TWO
        ILS28R -> ILS RWY 28R (left as-is, no number word conversion)
        TAXI -> AIRPORT DIAGRAM (alias)
        FMG1 -> MUSTANG ONE (navaid alias: identifier to name)
        RNO1 (at RNO) -> RENO ONE (airport code expansion)
    """
    from zoa_ref.navaids import resolve_navaid_alias

    # Alias mapping
    aliases = {
        "TAXI": "AIRPORT DIAGRAM",
        "DVA": "DIVERSE VECTOR AREA",
    }

    # Check for exact alias match
    if name in aliases:
        return aliases[name]

    # Resolve navaid name aliases (e.g., MUSTANG1 -> FMG1)
    name = resolve_navaid_alias(name)

    # Number word mapping
    number_words = {
        "1": "ONE",
        "2": "TWO",
        "3": "THREE",
        "4": "FOUR",
        "5": "FIVE",
        "6": "SIX",
        "7": "SEVEN",
        "8": "EIGHT",
        "9": "NINE",
    }

    # Check if it ends with a single digit (SID/STAR pattern)
    match = re.match(r"^([A-Z]+)(\d)$", name)
    if match:
        base = match.group(1)
        digit = match.group(2)

        # Expand airport code to airport name if at matching airport
        # e.g., "RNO1" at RNO -> "RENO ONE"
        if airport and base == airport.upper() and airport.upper() in AIRPORT_NAMES:
            base = AIRPORT_NAMES[airport.upper()]

        return f"{base} {number_words.get(digit, digit)}"

    return name


@dataclass
class ChartInfo:
    """Chart information from the API."""

    chart_name: str
    chart_code: str
    pdf_path: str
    faa_ident: str
    icao_ident: str

    @property
    def chart_type(self) -> ChartType:
        """Map chart_code to ChartType."""
        code_map = {
            "DP": ChartType.SID,
            "STAR": ChartType.STAR,
            "IAP": ChartType.IAP,
            "APD": ChartType.APD,
        }
        return code_map.get(self.chart_code, ChartType.UNKNOWN)


def _charts_from_payload(data: dict) -> list[ChartInfo]:
    """Convert a charts-API JSON payload into ChartInfo objects.

    The payload is keyed by airport code (FAA or ICAO), each mapping to a list
    of chart records. The ``chart_code`` field is normalized through
    ``_CHART_CODE_ALIASES`` so downstream code sees the internal value.

    Args:
        data: Decoded JSON payload from the charts API.

    Returns:
        List of ChartInfo objects across all airport keys in the payload.
    """
    charts = []
    for _, chart_list in data.items():
        for chart_data in chart_list:
            code = chart_data.get("chart_code", "")
            charts.append(
                ChartInfo(
                    chart_name=chart_data.get("chart_name", ""),
                    chart_code=_CHART_CODE_ALIASES.get(code, code),
                    pdf_path=chart_data.get("pdf_path", ""),
                    faa_ident=chart_data.get("faa_ident", ""),
                    icao_ident=chart_data.get("icao_ident", ""),
                )
            )
    return charts


def _report_fetch_failure(message: str, quiet: bool) -> None:
    """Print why a chart list fetch failed, or only log it when quiet."""
    if quiet:
        logger.warning("%s", message)
    else:
        print(message)


def fetch_charts_from_api(airport: str, quiet: bool = False) -> list[ChartInfo]:
    """
    Fetch charts for an airport from the charts API.

    Args:
        airport: FAA or ICAO airport identifier (e.g., "OAK" or "KOAK")
        quiet: Log a failure instead of printing it

    Returns:
        List of ChartInfo objects for the airport.
    """
    url = f"{CHARTS_API_URL}?apt={airport.upper()}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())
    except (OSError, http.client.HTTPException) as e:
        _report_fetch_failure(f"Error fetching charts from API: {e}", quiet)
        return []
    except ValueError as e:
        _report_fetch_failure(f"Error parsing API response: {e}", quiet)
        return []

    charts = _charts_from_payload(data)

    # Cleanup old AIRAC caches (runs periodically, low overhead)
    if charts:
        from zoa_ref import cache

        cache.cleanup_old_airac_caches(keep_cycles=2)

    return charts


def search_chart_content(chart: ChartInfo, search_term: str) -> bool:
    """
    Search a chart's PDF content for a specific term.

    Downloads the PDF and extracts text to search for the term.
    Returns True if the term is found (case-insensitive).

    Args:
        chart: ChartInfo object with pdf_path
        search_term: Text to search for in the PDF

    Returns:
        True if search_term found in PDF text, False otherwise
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        return False

    try:
        # Download PDF
        req = urllib.request.Request(chart.pdf_path, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=10) as response:
            pdf_data = response.read()

        # Extract text and search
        reader = PdfReader(io.BytesIO(pdf_data))
        search_upper = search_term.upper()

        for page in reader.pages:
            text = page.extract_text() or ""
            if search_upper in text.upper():
                return True

        return False
    except Exception:
        return False


def search_chart_cifp(chart: ChartInfo, search_term: str, airport: str) -> bool:
    """
    Search chart using CIFP data instead of PDF text extraction.

    For IAP charts:
    - If search_term is a runway (e.g., "17L"), filter by runway
    - Otherwise, search for fix in IAF/IF/feeder fixes

    For STAR/DP charts:
    - Search for fix in waypoints

    APD charts are skipped (no waypoint data in CIFP).

    Args:
        chart: ChartInfo object to search
        search_term: Text to search for (fix name or runway)
        airport: Airport code (e.g., "RNO")

    Returns:
        True if search_term found in CIFP data, False otherwise
    """
    search_term = search_term.upper()

    # First check: simple contains match on chart name
    # Handles "35" matching "RWY 35L", "ILS" matching "ILS OR LOC", etc.
    if search_term in chart.chart_name.upper():
        return True

    # Second check: search CIFP data for waypoints/fixes not in chart name
    if chart.chart_code == "IAP":
        from zoa_ref.approaches import analyze_approach

        analysis = analyze_approach(airport, chart.chart_name)
        if analysis:
            # Fix search: list RNO IAP KLOCK
            all_fixes = (
                analysis.iaf_waypoints
                + analysis.if_waypoints
                + (analysis.feeder_waypoints or [])
            )
            return search_term in all_fixes

    elif chart.chart_code == "STAR":
        from zoa_ref.cifp import get_star_data

        star_data = get_star_data(airport, chart.chart_name)
        if star_data:
            return search_term in star_data.waypoints

    elif chart.chart_code == "DP":
        from zoa_ref.cifp import get_dp_data

        dp_data = get_dp_data(airport, chart.chart_name)
        if dp_data:
            return search_term in dp_data.waypoints

    # APD charts: skip (return False)
    return False


@dataclass
class ChartMatch:
    """A chart match with similarity score."""

    chart: ChartInfo
    score: float


def find_chart_by_name(
    charts: list[ChartInfo],
    query: ChartQuery,
    ambiguity_threshold: float = 0.15,
) -> tuple[ChartInfo | None, list[ChartMatch]]:
    """
    Find a chart by name using fuzzy matching.

    Args:
        charts: List of charts to search
        query: The parsed chart query
        ambiguity_threshold: Score difference threshold for ambiguous matches

    Returns:
        Tuple of (best_match, all_matches_above_threshold).
        If ambiguous, best_match will be None and all_matches contains the candidates.
    """
    if not charts:
        return None, []

    chart_name_upper = query.chart_name.upper()

    # Tokenize query for all-terms matching
    query_tokens = set(re.findall(r"[A-Z0-9]+", chart_name_upper))

    # Score all charts, excluding continuation pages (CONT.1, CONT.2, etc.)
    # Continuation pages will be found later via find_all_chart_pages
    matches: list[ChartMatch] = []
    for chart in charts:
        # Skip continuation pages - they're not separate charts
        if ", CONT." in chart.chart_name:
            continue
        score = _calculate_similarity(chart_name_upper, chart.chart_name.upper())

        # Boost score if detected chart type matches the actual chart type
        # This helps prioritize IAPs when user searches for "RNAV 4R" etc.
        if (
            query.chart_type != ChartType.UNKNOWN
            and chart.chart_type == query.chart_type
        ):
            score += 0.15  # Type match bonus

        if score > 0.2:  # Minimum threshold
            matches.append(ChartMatch(chart=chart, score=score))

    if not matches:
        return None, []

    # Sort by score descending
    matches.sort(key=lambda m: m.score, reverse=True)

    best_match = matches[0]

    # Check for exact match
    if best_match.score == 1.0:
        return best_match.chart, matches

    # Check if only one match contains ALL query tokens
    # This handles cases like "ILS 28R" where only one result has both terms
    if len(query_tokens) > 1:
        full_matches = []
        for m in matches:
            chart_tokens = set(re.findall(r"[A-Z0-9]+", m.chart.chart_name.upper()))
            if query_tokens <= chart_tokens:  # All query tokens present
                full_matches.append(m)

        if len(full_matches) == 1:
            # Only one match has all query tokens - auto-select it
            return full_matches[0].chart, matches
        elif len(full_matches) > 1:
            # Multiple matches have all tokens
            # Check for exact match first
            for m in full_matches:
                if m.chart.chart_name.upper() == chart_name_upper:
                    return m.chart, matches
            # No exact match - treat as ambiguous
            # (score differences often just reflect name length, not match quality)
            return None, full_matches

    # Check for ambiguity
    if len(matches) > 1:
        second_score = matches[1].score
        if best_match.score - second_score < ambiguity_threshold:
            # Ambiguous - return None with all close matches
            close_matches = [
                m for m in matches if m.score >= best_match.score - ambiguity_threshold
            ]
            return None, close_matches

    return best_match.chart, matches


def is_category_code(term: str) -> bool:
    """Check if a term is a valid chart category code.

    Args:
        term: The term to check (case-insensitive)

    Returns:
        True if the term is a valid chart category code
    """
    return term.upper() in CHART_CATEGORY_CODES


def filter_charts_by_category(
    charts: list[ChartInfo],
    category_code: str,
) -> list[ChartInfo]:
    """Filter charts by category code.

    Args:
        charts: List of charts to filter
        category_code: The chart_code to filter by (case-insensitive)

    Returns:
        List of charts matching the category, excluding continuation pages.
    """
    code_upper = category_code.upper()
    return [
        c
        for c in charts
        if c.chart_code == code_upper and ", CONT." not in c.chart_name
    ]


def lookup_chart_via_api(query: ChartQuery) -> tuple[str | None, list[ChartMatch]]:
    """
    Look up a chart using the API.

    Args:
        query: The parsed chart query

    Returns:
        Tuple of (pdf_url, matches). If ambiguous or not found, pdf_url is None.
    """
    charts = fetch_charts_from_api(query.airport)
    if not charts:
        return None, []

    chart, matches = find_chart_by_name(charts, query)
    if chart:
        return chart.pdf_path, matches
    return None, matches


def find_all_chart_pages(
    charts: list[ChartInfo],
    base_chart: ChartInfo,
) -> list[ChartInfo]:
    """
    Find all pages of a chart (main page + continuation pages).

    Args:
        charts: List of all charts for the airport
        base_chart: The main chart to find pages for

    Returns:
        List of ChartInfo objects for all pages, sorted by page order.
        The base chart is first, followed by CONT.1, CONT.2, etc.
    """
    base_name = base_chart.chart_name

    # If this is already a continuation page, find the real base
    if ", CONT." in base_name:
        base_name = base_name.split(", CONT.")[0]

    # Find all pages: base + continuations
    pages = []
    for chart in charts:
        if chart.chart_name == base_name:
            pages.append((0, chart))  # Main page
        elif chart.chart_name.startswith(f"{base_name}, CONT."):
            # Extract continuation number
            try:
                cont_part = chart.chart_name.split(", CONT.")[1]
                cont_num = int(cont_part)
                pages.append((cont_num, chart))
            except (IndexError, ValueError):
                # If we can't parse it, add at the end
                pages.append((999, chart))

    # Sort by page number and return just the charts
    pages.sort(key=lambda x: x[0])
    return [chart for _, chart in pages]


def detect_pdf_view_mode(pdf_path: str) -> str:
    """
    Detect the appropriate PDF view mode based on page orientation.

    Args:
        pdf_path: Path to the PDF file

    Returns:
        "FitV" for portrait PDFs (fit to height),
        "FitH" for landscape PDFs (fit to width)
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(pdf_path)
        if not reader.pages:
            return "FitV"

        page = reader.pages[0]
        # Get effective dimensions accounting for rotation
        rotation = page.get("/Rotate", 0) or 0
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)

        # 90° or 270° rotation swaps effective width/height
        if rotation in (90, -90, 270, -270):
            width, height = height, width

        return "FitH" if width > height else "FitV"
    except Exception:
        return "FitV"


def detect_rotation_needed(pdf_data: bytes) -> int:
    """
    Detect if a PDF needs rotation based on text orientation.

    Analyzes text transformation matrices to determine if the majority
    of text is rotated 90 degrees, indicating the chart should be
    auto-rotated for proper viewing.

    Args:
        pdf_data: Raw PDF bytes

    Returns:
        Rotation angle needed: 0, 90, or -90
    """
    from pypdf import PdfReader
    import math
    from collections import Counter
    import io

    try:
        reader = PdfReader(io.BytesIO(pdf_data))
    except Exception:
        return 0

    angles: Counter[int] = Counter()

    def visitor(text, cm, tm, fontDict, fontSize):
        if text and text.strip() and tm:
            a, b = tm[0], tm[1]
            # Calculate rotation angle and round to nearest 10 degrees
            angle = round(math.atan2(b, a) * 180 / math.pi / 10) * 10
            angles[angle] += 1

    for page in reader.pages:
        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            continue

    total = sum(angles.values())
    if total == 0:
        return 0

    # Group angles into orientation buckets
    rotated_90 = sum(angles.get(a, 0) for a in [80, 90, 100])
    rotated_neg90 = sum(angles.get(a, 0) for a in [-80, -90, -100])
    upright = sum(angles.get(a, 0) for a in [-10, 0, 10])

    # Check for 90° rotation need: ~90° is the dominant orientation
    # (more text at 90° than at 0°, indicating chart needs clockwise rotation)
    if rotated_90 > upright and rotated_90 >= rotated_neg90:
        return 90

    # Check for -90° rotation need: ~-90° is the dominant orientation
    if rotated_neg90 > upright and rotated_neg90 > rotated_90:
        return -90

    return 0


def strip_pdf_metadata(pdf_data: bytes) -> bytes:
    """
    Strip title and other metadata from PDF to force browser to show filename.

    Args:
        pdf_data: Raw PDF bytes

    Returns:
        PDF bytes with metadata stripped
    """
    from pypdf import PdfReader, PdfWriter
    import io

    try:
        reader = PdfReader(io.BytesIO(pdf_data))
        writer = PdfWriter()

        # Clone entire document (preserves outline/bookmarks)
        writer.clone_reader_document_root(reader)

        # Remove XMP metadata stream (browsers prefer XMP over /Info)
        root = writer._root_object
        if "/Metadata" in root:
            del root["/Metadata"]

        # Clear /Info dictionary metadata
        writer.add_metadata(
            {
                "/Title": "",
                "/Author": "",
                "/Subject": "",
                "/Creator": "",
                "/Producer": "",
            }
        )

        output = io.BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception:
        # If stripping fails, return original data
        return pdf_data


def _download_all(pdf_urls: list[str]) -> list[bytes] | None:
    """Download every PDF (using the cache), or None when one fails."""
    pdf_data_list = []
    for url in pdf_urls:
        pdf_data = download_pdf(url)
        if not pdf_data:
            print(f"Error downloading {url}")
            return None
        pdf_data_list.append(pdf_data)
    return pdf_data_list


def _append_pages(writer: "PdfWriter", pdf_data: bytes, rotation: int) -> None:
    """Add every page of a PDF to the writer, rotated by rotation degrees."""
    from pypdf import PdfReader

    for page in PdfReader(io.BytesIO(pdf_data)).pages:
        if rotation:
            page.rotate(rotation)
        writer.add_page(page)


def _writer_bytes(writer: "PdfWriter") -> bytes:
    """The writer's document as bytes, without its metadata."""
    # Clear metadata so browser shows our filename
    writer.add_metadata({})
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def download_and_merge_pdfs(
    pdf_urls: list[str],
    output_path: str,
    rotation: int | None = None,
) -> bool:
    """
    Download multiple PDFs and merge them into one file.

    Args:
        pdf_urls: List of PDF URLs to download and merge
        output_path: Path to save the merged PDF
        rotation: Rotation angle in degrees (0, 90, 180, 270).
                  If None, auto-detects from text orientation for each PDF.

    Returns:
        True if successful, False otherwise.

    Raises:
        OSError: The merged PDF could not be saved.
    """
    from pypdf import PdfWriter
    from zoa_ref import cache

    if not pdf_urls:
        return False

    # Download all PDFs first
    pdf_data_list = _download_all(pdf_urls)
    if pdf_data_list is None:
        return False

    writer = PdfWriter()
    for pdf_data in pdf_data_list:
        # Auto-detect rotation for each PDF individually
        page_rotation = (
            detect_rotation_needed(pdf_data) if rotation is None else rotation
        )
        _append_pages(writer, pdf_data, page_rotation)

    cache.write_processed_pdf(Path(output_path), _writer_bytes(writer))
    return True


def download_and_rotate_pdf(
    pdf_url: str, output_path: str, rotation: int | None = None
) -> bool:
    """
    Download a single PDF and optionally rotate it.

    Args:
        pdf_url: URL of the PDF to download
        output_path: Path to save the PDF
        rotation: Rotation angle in degrees (0, 90, 180, 270).
                  If None, auto-detects from text orientation.

    Returns:
        True if successful, False otherwise.

    Raises:
        OSError: The PDF could not be saved.
    """
    from pypdf import PdfWriter
    from zoa_ref import cache

    # Use cached download
    pdf_data = download_pdf(pdf_url)
    if not pdf_data:
        print(f"Error downloading {pdf_url}")
        return False

    # Auto-detect rotation if not specified
    if rotation is None:
        rotation = detect_rotation_needed(pdf_data)

    if rotation:
        writer = PdfWriter()
        _append_pages(writer, pdf_data, rotation)
        result = _writer_bytes(writer)
    else:
        # No rotation needed, only strip metadata
        result = strip_pdf_metadata(pdf_data)

    cache.write_processed_pdf(Path(output_path), result)
    return True


def download_pdf(
    pdf_url: str, timeout: int = 30, use_cache: bool = True
) -> bytes | None:
    """Download a PDF from a URL, with optional caching.

    PDFs are cached based on AIRAC cycle (extracted from URL) and automatically
    invalidate when a new cycle begins.

    Args:
        pdf_url: URL of the PDF to download
        timeout: Request timeout in seconds
        use_cache: Whether to use cached data (default: True)

    Returns:
        PDF bytes if successful, None otherwise.
    """
    from zoa_ref import cache

    # Try cache first
    if use_cache:
        cached = cache.get_cached_chart_pdf_by_url(pdf_url)
        if cached and cache.is_pdf(cached):
            return cached

    # Download fresh
    try:
        req = urllib.request.Request(pdf_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            pdf_data = response.read()
    except (OSError, http.client.HTTPException):
        return None

    if not cache.is_pdf(pdf_data):
        return None

    # Cache the result
    if use_cache:
        cache.cache_chart_pdf_by_url(pdf_url, pdf_data)

    return pdf_data


def find_airport_page_in_min_chart(pdf_data: bytes, airport_code: str) -> int | None:
    """
    Find the page number for a specific airport in a MIN (minimums) chart.

    MIN charts (TAKEOFF MINIMUMS, ALTERNATE MINIMUMS) contain data for multiple
    airports. Each airport entry starts with a header like:
        CITY, STATE
        AIRPORT NAME (CODE)

    Args:
        pdf_data: Raw PDF bytes
        airport_code: FAA airport identifier (e.g., "CXP", "OAK")

    Returns:
        1-based page number if found, None otherwise.
    """
    from pypdf import PdfReader
    import io

    try:
        reader = PdfReader(io.BytesIO(pdf_data))
    except Exception:
        return None

    airport_upper = airport_code.upper()

    # Pattern to match airport code in parentheses, e.g., "(CXP)" or "(KOAK)"
    # This is the most reliable identifier in MIN charts
    code_pattern = re.compile(
        rf"\({airport_upper}\)|\(K{airport_upper}\)",
        re.IGNORECASE,
    )

    for page_num, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
            if code_pattern.search(text):
                return page_num
        except Exception:
            continue

    return None


def lookup_chart_with_pages(
    query: ChartQuery,
) -> tuple[list[str] | None, ChartInfo | None, list[ChartMatch]]:
    """
    Look up a chart and find all its pages using the API.

    Args:
        query: The parsed chart query

    Returns:
        Tuple of (pdf_urls, matched_chart, all_matches).
        - pdf_urls: List of PDF URLs for all pages (None if not found/ambiguous)
        - matched_chart: The matched chart info (None if not found/ambiguous)
        - all_matches: All matches above threshold for display
    """
    charts = fetch_charts_from_api(query.airport)
    if not charts:
        return None, None, []

    chart, matches = find_chart_by_name(charts, query)
    if not chart:
        return None, None, matches

    # Find all pages for this chart
    all_pages = find_all_chart_pages(charts, chart)
    pdf_urls = [page.pdf_path for page in all_pages]

    return pdf_urls, chart, matches


def lookup_chart(page: Page, query: ChartQuery, timeout: int = 30000) -> str | None:
    """
    Navigate to the charts page and look up the specified chart.

    Returns the PDF URL if found, None otherwise.
    """
    # Navigate to charts page
    page.goto(CHARTS_URL, wait_until="networkidle", timeout=timeout)

    # Wait for airport buttons to appear
    try:
        page.wait_for_selector("button:has-text('SFO')", timeout=10000)
    except PlaywrightTimeout:
        print("Warning: Page load timeout, airport buttons not found")
        return None

    # Check if the airport button exists
    airport_btn = page.locator(f"button:has-text('{query.airport}')")
    airport_exists = airport_btn.is_visible(timeout=2000)

    if airport_exists:
        # Airport already in list, just click it
        airport_btn.click()
    else:
        # Airport not in list - add it via the + button
        add_btn = page.locator("button:has(svg)").first
        if not add_btn.is_visible(timeout=2000):
            print(f"Airport {query.airport} not found and unable to add custom airport")
            return None

        add_btn.click()

        # Wait for and fill the airport input
        airport_input = page.locator("input[placeholder='FAA/ICAO']")
        try:
            airport_input.wait_for(timeout=5000)
            airport_input.fill(query.airport)
            airport_input.press("Enter")
        except PlaywrightTimeout:
            print(
                f"Airport {query.airport} not found and custom airport input not available"
            )
            return None

    # Wait for chart buttons to load (not just a fixed timeout)
    # After clicking/adding airport, chart list should populate
    try:
        # Wait for any chart button to appear (buttons with text longer than 3 chars, not airport codes)
        page.wait_for_function(
            """(airportCode) => {{
                const buttons = document.querySelectorAll('button');
                const defaultAirports = ['SFO', 'OAK', 'SJC', 'SMF', 'RNO', 'FAT', 'MRY', 'BAB',
                    'APC', 'CCR', 'CIC', 'HWD', 'LVK', 'MER', 'MHR', 'MOD',
                    'NUQ', 'PAO', 'RDD', 'RHV', 'SAC', 'SCK', 'SNS', 'SQL',
                    'STS', 'SUU', 'TRK'];
                for (const btn of buttons) {{
                    const text = btn.innerText.trim();
                    // Chart buttons have text > 3 chars and aren't airport codes
                    if (text.length > 3 && !defaultAirports.includes(text) && text !== airportCode) {{
                        return true;
                    }}
                }}
                return false;
            }}""",
            arg=query.airport,
            timeout=10000,
        )
    except PlaywrightTimeout:
        print(f"Warning: Timeout waiting for chart buttons to load for {query.airport}")
        return None

    # Determine the best filter text
    filter_text = _get_filter_text(query.chart_name, query.chart_type)

    # Use the filter to narrow down charts
    filter_input = page.locator("input[placeholder='Filter']")
    if filter_input.is_visible(timeout=2000) and filter_text:
        filter_input.fill(filter_text)
        # Small delay for filter to apply (UI debounce)
        page.wait_for_timeout(200)

    # Find and click the chart button using smart matching
    chart_btn = _find_chart_button(page, query.chart_name, query.chart_type)
    if chart_btn:
        chart_btn.click()
    else:
        print(f"Chart {query.chart_name} not found")
        return None

    # Wait for PDF to load (embedded via <object> tag) and get URL
    try:
        pdf_object = page.wait_for_selector("object[data*='.PDF']", timeout=5000)
        if pdf_object:
            return pdf_object.get_attribute("data")
        return None
    except PlaywrightTimeout:
        # Chart might still be visible even without PDF confirmation
        # Try to get the URL anyway
        pdf_object = page.locator("object[data*='.PDF']").first
        if pdf_object.count() > 0:
            return pdf_object.get_attribute("data")
        return None


def _get_filter_text(chart_name: str, chart_type: ChartType) -> str:
    """Determine the best filter text for a chart search."""
    # For IAPs, filter by runway number if present
    runway_match = re.search(r"(\d{1,2}[LRC]?)\s*$", chart_name)
    if chart_type == ChartType.IAP and runway_match:
        return runway_match.group(1)

    # For SIDs/STARs, use the procedure name
    parts = chart_name.split()
    if parts:
        return parts[0]

    return chart_name


def _find_chart_button(
    page: Page,
    chart_name: str,
    chart_type: ChartType,
    ambiguity_threshold: float = 0.15,
):
    """
    Find the best matching chart button.

    Uses fuzzy matching with ambiguity detection. Returns None if multiple
    charts have similar scores (ambiguous match).
    """
    # Get all visible chart buttons
    buttons = page.locator("button").all()
    visible_buttons = []

    for btn in buttons:
        try:
            if btn.is_visible(timeout=100):
                text = btn.inner_text().strip().upper()
                if text and text not in ZOA_AIRPORTS and len(text) > 3:
                    visible_buttons.append((btn, text))
        except Exception:
            continue

    if not visible_buttons:
        return None

    chart_name_upper = chart_name.upper()

    # Strategy 1: Exact match (highest priority)
    for btn, text in visible_buttons:
        if chart_name_upper == text:
            return btn

    # Strategy 2: For IAPs, match approach type + runway (high priority)
    if chart_type == ChartType.IAP:
        iap_match = re.match(r"(ILS|LOC|VOR|RNAV|RNP|GPS|NDB)\s*(.+)", chart_name_upper)
        if iap_match:
            approach_type = iap_match.group(1)
            runway = iap_match.group(2).strip()

            # Find charts matching both approach type and runway
            matching = []
            for btn, text in visible_buttons:
                if approach_type in text and runway in text:
                    matching.append((btn, text))

            if len(matching) == 1:
                return matching[0][0]
            elif len(matching) > 1:
                # Multiple matches for same approach type + runway
                # Use fuzzy matching to pick the best one
                scores = [
                    (btn, text, _calculate_similarity(chart_name_upper, text))
                    for btn, text in matching
                ]
                scores.sort(key=lambda x: x[2], reverse=True)
                if scores[0][2] - scores[1][2] >= ambiguity_threshold:
                    return scores[0][0]
                # Ambiguous match - warn user and return None
                print(f"Ambiguous match for '{chart_name}':")
                for btn, text, score in scores:
                    if score >= scores[0][2] - ambiguity_threshold:
                        print(f"  - {text} (score: {score:.2f})")
                return None

    # Strategy 3: Fuzzy matching with ambiguity detection
    scores = []
    for btn, text in visible_buttons:
        score = _calculate_similarity(chart_name_upper, text)
        scores.append((btn, text, score))

    # Sort by score descending
    scores.sort(key=lambda x: x[2], reverse=True)

    if not scores:
        return None

    best_score = scores[0][2]

    # Require minimum score threshold
    if best_score < 0.3:
        return None

    # Check for ambiguity
    if len(scores) > 1:
        second_score = scores[1][2]
        if best_score - second_score < ambiguity_threshold:
            # Ambiguous match - multiple charts with similar scores
            print(f"Ambiguous match for '{chart_name}':")
            for btn, text, score in scores[:3]:
                if score >= best_score - ambiguity_threshold:
                    print(f"  - {text} (score: {score:.2f})")
            return None

    return scores[0][0]


def list_charts(page: Page, airport: str) -> list[str]:
    """List all available charts for an airport."""
    page.goto(CHARTS_URL, wait_until="networkidle")

    # Wait and click airport
    page.wait_for_selector(f"button:has-text('{airport}')", timeout=10000)
    page.click(f"button:has-text('{airport}')")
    page.wait_for_timeout(500)

    # Get all chart buttons (excluding airport buttons)
    charts = []
    buttons = page.locator("button").all()

    for btn in buttons:
        try:
            text = btn.inner_text().strip()
            # Skip airport codes and empty buttons
            if text and text not in ZOA_AIRPORTS and len(text) > 3:
                charts.append(text)
        except Exception:
            continue

    return charts
