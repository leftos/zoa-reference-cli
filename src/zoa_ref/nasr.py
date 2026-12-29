"""FAA NASR (National Airspace System Resources) data parser.

This module downloads and parses FAA NASR data to extract navigation aids,
airways, and other aeronautical information. NASR data is published every
28 days aligned with AIRAC cycles.

Data is cached locally per cycle and automatically refreshed when a new
cycle begins.
"""

import http.client
import io
import logging
import math
import re
import time
import urllib.request
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from zoa_ref.cache import (
    get_current_airac_cycle,
    write_whole,
    CACHE_DIR,
    AIRAC_EPOCH,
    CYCLE_DAYS,
)


# NASR download settings
NASR_BASE_URL = "https://nfdc.faa.gov/webContent/28DaySub/"
NASR_TIMEOUT = 120  # seconds for download
# How long a failed navaid load answers "no navaids" before it is tried again
NAVAID_RETRY_SECONDS = 60

# OAK VOR coordinates for distance sorting
OAK_VOR_LAT = 37.7259
OAK_VOR_LON = -122.2236

logger = logging.getLogger(__name__)

# The clock that times NAVAID_RETRY_SECONDS
_monotonic = time.monotonic


# --- Data Classes ---


@dataclass
class NavaidInfo:
    """NAVAID information from NASR data."""

    ident: str  # e.g., "FMG", "OAK"
    name: str  # e.g., "MUSTANG", "OAKLAND"
    navaid_type: str  # e.g., "VORTAC", "VOR/DME", "TACAN"
    city: str  # e.g., "OAKLAND"
    state: str  # e.g., "CA" (2-letter code)
    latitude: float
    longitude: float


@dataclass
class NavaidSearchResult:
    """Result of a navaid search."""

    query: str
    results: list[NavaidInfo]


@dataclass(frozen=True)
class DirectedAltitude:
    """An altitude in feet, with the other direction's one where they differ.

    It applies both ways when opposite is None; otherwise it applies to flight
    towards direction, and opposite to flight towards opposite_direction.
    """

    altitude: int
    direction: str | None  # Compass word such as "NE", None when blank
    opposite: int | None
    opposite_direction: str | None


@dataclass(frozen=True)
class Crossing:
    """A minimum crossing altitude (MCA) at a fix."""

    altitude: int  # In feet
    direction: str | None  # Compass word such as "NE", None when blank
    fix: str | None  # None where the FAA names no fix


@dataclass
class AirwayFix:
    """A fix along an airway with sequence number."""

    identifier: str  # e.g., "MZB", "SUNOL"
    sequence: int  # Order along the airway
    latitude: float
    longitude: float
    mra: int | None  # Minimum reception altitude in feet


@dataclass
class AirwayRestriction:
    """Altitude restrictions for an airway segment."""

    airway: str  # e.g., "V23", "J80"
    sequence: int  # Links to AirwayFix sequence (segment starts at this point)
    # MEA in feet. It applies both ways when mea_opposite is None; otherwise it
    # applies to flight towards mea_direction.
    mea: int | None
    mea_opposite: int | None  # MEA for flight towards mea_opposite_direction
    moca: int | None  # Minimum Obstruction Clearance Altitude in feet
    mea_direction: str | None  # Compass word such as "NE", None when blank
    mea_opposite_direction: str | None
    is_gnss: bool  # The MEA values are the GNSS ones, not the conventional ones
    gnss_beside: DirectedAltitude | None  # GNSS MEA where mea is conventional
    dme: DirectedAltitude | None  # DME/DME/IRU MEA
    maa: int | None  # Maximum authorized altitude in feet, usual values included
    signal_gap: bool  # The MEA has a gap in navigation signal coverage
    # Printed on this record, though the fix can lie further along the airway
    crossings: tuple[Crossing, ...]


# --- NASR Cycle and Download Management ---


def _get_nasr_cycle_date() -> str:
    """Get the effective date string for current NASR cycle.

    Returns:
        Date string in YYYY-MM-DD format
    """
    from datetime import date

    today = date.today()
    days_since_epoch = (today - AIRAC_EPOCH).days
    cycle_number = days_since_epoch // CYCLE_DAYS

    effective_date = AIRAC_EPOCH + timedelta(days=cycle_number * CYCLE_DAYS)
    return effective_date.strftime("%Y-%m-%d")


def get_nasr_cache_path() -> Path:
    """Get the cache directory for NASR data.

    Returns:
        Path to the cached NASR data directory
    """
    cycle_id, _, _ = get_current_airac_cycle()
    return CACHE_DIR / "nasr" / cycle_id


def _download_nasr_file(url: str, dest_file: Path, quiet: bool = False) -> bool:
    """Download a single NASR zip file and extract its .txt file.

    Args:
        url: URL to download from
        dest_file: Path to save the extracted .txt file
        quiet: If True, suppress print output

    Returns:
        True if successful, False otherwise
    """
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "ZOA-Reference-CLI/1.0"}
        )
        with urllib.request.urlopen(req, timeout=NASR_TIMEOUT) as response:
            zip_data = response.read()

        with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
            # Find the .txt file in the zip
            txt_name = dest_file.stem + ".txt"
            for name in zf.namelist():
                if name.endswith(txt_name) or name == txt_name:
                    with zf.open(name) as src:
                        write_whole(dest_file, src.read())
                    return True

        if quiet:
            logger.warning("%s not found in %s", txt_name, url)
        else:
            print(f"{txt_name} not found in {url}")
        return False

    except (
        OSError,
        EOFError,
        http.client.HTTPException,
        zipfile.BadZipFile,
        zlib.error,
    ) as e:
        if quiet:
            logger.warning("Failed to download %s: %s", url, e)
        else:
            print(f"Failed to download {url}: {e}")
        return False


def _download_nasr_files(
    cache_path: Path, cycle_date: str, file_stems: list[str], quiet: bool
) -> bool:
    """Download each file into the cache folder, stopping at the first failure.

    Args:
        cache_path: The cache folder of the current cycle
        cycle_date: The cycle date of the download URL
        file_stems: Files to download (e.g., ["NAV", "AWY"])
        quiet: If True, suppress print output

    Returns:
        True if every file was downloaded, False otherwise
    """
    try:
        cache_path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        if quiet:
            logger.warning("Failed to create %s: %s", cache_path, e)
        else:
            print(f"Failed to create {cache_path}: {e}")
        return False

    for file_stem in file_stems:
        url = f"{NASR_BASE_URL}{cycle_date}/{file_stem}.zip"
        dest_file = cache_path / f"{file_stem}.txt"

        if not quiet:
            print(f"Downloading NASR {file_stem} data...")
        if not _download_nasr_file(url, dest_file, quiet):
            return False
        # A lookup that ran before this file existed kept an empty result
        clear_nasr_cache()

    return True


def ensure_nasr_data(
    files: list[str] | None = None, quiet: bool = False
) -> Path | None:
    """Download NASR data files if missing or outdated.

    Auto-downloads new NASR data when a new cycle begins.

    Args:
        files: List of file stems to download (e.g., ["NAV", "AWY"]).
               Defaults to ["NAV"] if None.
        quiet: If True, suppress print output

    Returns:
        Path to the NASR data directory, or None if download failed
    """
    if files is None:
        files = ["NAV"]

    cache_path = get_nasr_cache_path()
    cycle_date = _get_nasr_cycle_date()

    # Check which files need downloading
    files_to_download = []
    for file_stem in files:
        file_path = cache_path / f"{file_stem}.txt"
        if not file_path.exists():
            files_to_download.append(file_stem)

    if not files_to_download:
        return cache_path

    if not _download_nasr_files(cache_path, cycle_date, files_to_download, quiet):
        return None

    if not quiet:
        print(f"NASR data cached to {cache_path}")
    return cache_path


# --- Coordinate Utilities ---


def _parse_nasr_latitude(lat_str: str) -> float | None:
    """Parse NASR formatted latitude to decimal degrees.

    Format: DD-MM-SS.SSSH where H is hemisphere (N/S)
    Example: "37-43-33.240N" -> 37.7259

    Args:
        lat_str: NASR latitude string (14 characters)

    Returns:
        Latitude in decimal degrees (positive for N, negative for S)
    """
    lat_str = lat_str.strip()
    if not lat_str:
        return None

    try:
        # Match pattern: DD-MM-SS.SSSH
        match = re.match(r"(\d{2})-(\d{2})-([\d.]+)([NS])", lat_str)
        if not match:
            return None

        degrees = int(match.group(1))
        minutes = int(match.group(2))
        seconds = float(match.group(3))
        hemisphere = match.group(4)

        decimal = degrees + minutes / 60 + seconds / 3600

        if hemisphere == "S":
            decimal = -decimal

        return decimal
    except (ValueError, AttributeError):
        return None


def _parse_nasr_longitude(lon_str: str) -> float | None:
    """Parse NASR formatted longitude to decimal degrees.

    Format: DDD-MM-SS.SSSH where H is hemisphere (E/W)
    Example: "122-13-25.360W" -> -122.2237

    Args:
        lon_str: NASR longitude string (14 characters)

    Returns:
        Longitude in decimal degrees (positive for E, negative for W)
    """
    lon_str = lon_str.strip()
    if not lon_str:
        return None

    try:
        # Match pattern: DDD-MM-SS.SSSH
        match = re.match(r"(\d{2,3})-(\d{2})-([\d.]+)([EW])", lon_str)
        if not match:
            return None

        degrees = int(match.group(1))
        minutes = int(match.group(2))
        seconds = float(match.group(3))
        hemisphere = match.group(4)

        decimal = degrees + minutes / 60 + seconds / 3600

        if hemisphere == "W":
            decimal = -decimal

        return decimal
    except (ValueError, AttributeError):
        return None


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate distance in nautical miles between two coordinates.

    Uses the Haversine formula for great-circle distance.

    Args:
        lat1, lon1: First coordinate (decimal degrees)
        lat2, lon2: Second coordinate (decimal degrees)

    Returns:
        Distance in nautical miles
    """
    R = 3440.065  # Earth's radius in nautical miles

    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def _distance_from_oak(navaid: NavaidInfo) -> float:
    """Calculate distance from OAK VOR to a navaid."""
    return haversine_distance(
        OAK_VOR_LAT, OAK_VOR_LON, navaid.latitude, navaid.longitude
    )


# --- NAV.txt Parsing ---


def _parse_navaid_type(type_str: str) -> str:
    """Parse the NAVAID type field into a friendly type.

    Args:
        type_str: Raw type string from NAV.txt (e.g., "VOR/DME", "VORTAC")

    Returns:
        Normalized navaid type string
    """
    type_str = type_str.strip()
    if not type_str:
        return "UNKNOWN"

    # Clean up and normalize
    # Replace multiple spaces with single space
    type_str = re.sub(r"\s+", " ", type_str)

    return type_str


def _parse_nav1_record(line: str) -> NavaidInfo | None:
    """Parse a NAV1 record from NAV.txt.

    NAV1 record layout (1-indexed positions, record length 805):
    - 1-4: Record type "NAV1"
    - 5-8: Facility identifier (4 chars)
    - 9-28: Facility type (20 chars)
    - 43-72: Facility name (30 chars)
    - 73-112: City (40 chars)
    - 113-142: State name (30 chars)
    - 143-144: State P.O. code (2 chars)
    - 372-385: Latitude formatted (14 chars) - DD-MM-SS.SSSH
    - 397-410: Longitude formatted (14 chars) - DDD-MM-SS.SSSH

    Args:
        line: Raw NAV.txt record line

    Returns:
        NavaidInfo if valid NAV1 record, None otherwise
    """
    if len(line) < 420:
        return None

    # Check record type (positions 1-4, 0-indexed: 0-3)
    record_type = line[0:4].strip()
    if record_type != "NAV1":
        return None

    # Extract fields (convert 1-indexed to 0-indexed)
    ident = line[4:8].strip()  # Position 5-8
    navaid_type = line[8:28].strip()  # Position 9-28
    name = line[42:72].strip()  # Position 43-72
    city = line[72:112].strip()  # Position 73-112
    state_code = line[142:144].strip()  # Position 143-144

    # Coordinates (positions 372-385 and 397-410, 0-indexed: 371-384 and 396-409)
    lat_str = line[371:385].strip()  # Position 372-385
    lon_str = line[396:410].strip()  # Position 397-410

    # Parse coordinates
    latitude = _parse_nasr_latitude(lat_str)
    longitude = _parse_nasr_longitude(lon_str)

    if not ident or latitude is None or longitude is None:
        return None

    return NavaidInfo(
        ident=ident,
        name=name,
        navaid_type=_parse_navaid_type(navaid_type),
        city=city,
        state=state_code,
        latitude=latitude,
        longitude=longitude,
    )


@dataclass
class _NavaidFailure:
    """When the last navaid load failed, None if it did not."""

    at: float | None = None


_navaid_failure = _NavaidFailure()


def _failure_still_answers() -> bool:
    """Whether the last failed load is recent and NAV.txt has not appeared since."""
    failed_at = _navaid_failure.at
    if failed_at is None or _monotonic() - failed_at >= NAVAID_RETRY_SECONDS:
        return False
    return not (get_nasr_cache_path() / "NAV.txt").exists()


def _load_navaid_data() -> list[NavaidInfo]:
    """Load all navaids from NASR NAV.txt.

    A load that gives no navaids has failed: it answers for NAVAID_RETRY_SECONDS,
    or until NAV.txt is on disk, and is then tried again.

    Returns:
        List of NavaidInfo objects
    """
    if _failure_still_answers():
        return []
    navaids = _read_navaid_data()
    if navaids:
        _navaid_failure.at = None
    else:
        _read_navaid_data.cache_clear()
        _navaid_failure.at = _monotonic()
    return navaids


@lru_cache(maxsize=1)
def _read_navaid_data() -> list[NavaidInfo]:
    """Read the navaids of NAV.txt, downloading the file if it is missing."""
    cache_path = ensure_nasr_data(["NAV"], quiet=True)
    if not cache_path:
        return []

    nav_file = cache_path / "NAV.txt"
    if not nav_file.exists():
        return []

    navaids: list[NavaidInfo] = []

    try:
        with open(nav_file, "r", encoding="latin-1") as f:
            for line in f:
                navaid = _parse_nav1_record(line)
                if navaid:
                    navaids.append(navaid)
    except (OSError, IOError):
        return []

    return navaids


def _build_navaid_indexes() -> tuple[
    dict[str, list[NavaidInfo]], dict[str, list[NavaidInfo]]
]:
    """Build indexes for fast navaid lookup.

    Returns:
        Tuple of (ident_to_navaids, name_to_navaids) dictionaries.
        Each maps to a list because multiple navaids can share an ident or name.
    """
    indexes = _index_navaids()
    if not indexes[0]:
        # Not kept: _load_navaid_data decides when a failed load is tried again
        _index_navaids.cache_clear()
    return indexes


@lru_cache(maxsize=1)
def _index_navaids() -> tuple[dict[str, list[NavaidInfo]], dict[str, list[NavaidInfo]]]:
    """Index the loaded navaids by identifier and by name."""
    navaids = _load_navaid_data()

    ident_to_navaids: dict[str, list[NavaidInfo]] = {}
    name_to_navaids: dict[str, list[NavaidInfo]] = {}

    for navaid in navaids:
        ident_upper = navaid.ident.upper()
        name_upper = navaid.name.upper()

        if ident_upper not in ident_to_navaids:
            ident_to_navaids[ident_upper] = []
        ident_to_navaids[ident_upper].append(navaid)

        if name_upper not in name_to_navaids:
            name_to_navaids[name_upper] = []
        name_to_navaids[name_upper].append(navaid)

    return ident_to_navaids, name_to_navaids


# --- Public Navaid API ---


def get_all_identifiers() -> list[str]:
    """Get all navaid identifiers.

    Returns:
        List of all navaid identifiers (e.g., ["FMG", "SWR", "CCR", ...])
    """
    ident_to_navaids, _ = _build_navaid_indexes()
    return list(ident_to_navaids.keys())


def get_navaid_identifier(name: str) -> str | None:
    """Look up a navaid identifier by its name.

    If multiple navaids have the same name, returns the one closest to OAK.

    Args:
        name: Navaid name (e.g., "MUSTANG", "SQUAW")

    Returns:
        Navaid identifier (e.g., "FMG", "SWR") or None if not found.
    """
    _, name_to_navaids = _build_navaid_indexes()
    navaids = name_to_navaids.get(name.upper())

    if not navaids:
        return None

    # Return closest to OAK if multiple
    if len(navaids) == 1:
        return navaids[0].ident

    closest = min(navaids, key=_distance_from_oak)
    return closest.ident


def get_all_navaid_identifiers(name: str) -> list[str]:
    """Look up all navaid identifiers that have a given name.

    Since multiple navaids can share the same name (e.g., "CONCORD" exists
    as both CCR and CON in different locations), this returns all matching
    identifiers. A name typed without its spaces ("BIGSUR" for "BIG SUR")
    matches the name that has them.

    Args:
        name: Navaid name (e.g., "CONCORD", "BIGSUR")

    Returns:
        List of navaid identifiers (e.g., ["CCR", "CON"]).
    """
    _, name_to_navaids = _build_navaid_indexes()
    navaids = name_to_navaids.get(name.upper(), [])
    if navaids:
        return [n.ident for n in navaids]

    compact = name.upper().replace(" ", "")
    return [
        navaid.ident
        for navaid_name, matches in name_to_navaids.items()
        if navaid_name.replace(" ", "") == compact
        for navaid in matches
    ]


def get_navaid_name(ident: str) -> str | None:
    """Look up a navaid name by its identifier.

    If multiple navaids have the same identifier, returns the one closest to OAK.

    Args:
        ident: Navaid identifier (e.g., "FMG", "SWR")

    Returns:
        Navaid name (e.g., "MUSTANG", "SQUAW") or None if not found.
    """
    ident_to_navaids, _ = _build_navaid_indexes()
    navaids = ident_to_navaids.get(ident.upper())

    if not navaids:
        return None

    # Return closest to OAK if multiple
    if len(navaids) == 1:
        return navaids[0].name

    closest = min(navaids, key=_distance_from_oak)
    return closest.name


def resolve_navaid_alias(chart_name: str) -> str:
    """Resolve navaid aliases in a chart name.

    Since chart databases typically use navaid names (e.g., "MUSTANG ONE"),
    this converts navaid identifiers to names (e.g., "FMG1" -> "MUSTANG1").

    Args:
        chart_name: Original chart name (e.g., "FMG1", "FMG FIVE")

    Returns:
        Chart name with navaid identifiers replaced by names.
    """
    # Pattern 1: Identifier followed by digit (FMG1, SWR2)
    match = re.match(r"^([A-Z]+)(\d)$", chart_name)
    if match:
        ident_part = match.group(1)
        digit_part = match.group(2)
        name = get_navaid_name(ident_part)
        if name:
            return f"{name}{digit_part}"

    # Pattern 2: Identifier followed by word number (FMG FIVE, SWR TWO)
    parts = chart_name.split()
    if len(parts) >= 2:
        ident_part = parts[0]
        rest = " ".join(parts[1:])
        name = get_navaid_name(ident_part)
        if name:
            return f"{name} {rest}"

    # Pattern 3: Just the identifier (FMG, SWR) - check if it's a navaid
    name = get_navaid_name(chart_name)
    if name:
        return name

    return chart_name


def search_navaids(query: str) -> NavaidSearchResult:
    """Search for navaids by identifier or name.

    Searches both the navaid identifier (e.g., "FMG") and the name
    (e.g., "MUSTANG"). Exact matches on identifier are prioritized,
    followed by partial matches on name. When multiple results are found,
    they are sorted by distance from OAK VOR.

    Args:
        query: Search query (identifier or name)

    Returns:
        NavaidSearchResult with matching navaids.
    """
    ident_to_navaids, name_to_navaids = _build_navaid_indexes()
    query_upper = query.upper().strip()
    results: list[NavaidInfo] = []

    # First pass: exact identifier match
    if query_upper in ident_to_navaids:
        results = list(ident_to_navaids[query_upper])
        if len(results) > 1:
            results.sort(key=_distance_from_oak)
        return NavaidSearchResult(query=query, results=results)

    # Second pass: exact name match
    if query_upper in name_to_navaids:
        results = list(name_to_navaids[query_upper])
        if len(results) > 1:
            results.sort(key=_distance_from_oak)
        return NavaidSearchResult(query=query, results=results)

    # Third pass: partial matches on name or ident
    all_navaids = _load_navaid_data()
    partial_matches: list[NavaidInfo] = []

    for navaid in all_navaids:
        if query_upper in navaid.name.upper() or query_upper in navaid.ident.upper():
            partial_matches.append(navaid)

    if partial_matches:
        partial_matches.sort(key=_distance_from_oak)

    return NavaidSearchResult(query=query, results=partial_matches)


# --- AWY.txt Parsing ---


@dataclass
class AirwayData:
    """Everything read from one AWY.txt, keyed by airway designator."""

    airways: dict[str, list[AirwayFix]]  # Located fixes in sequence order
    restrictions: dict[str, dict[int, AirwayRestriction]]  # By sequence number
    sequences: dict[str, list[int]]  # Every point's sequence number, sorted


def _parse_awy_airway_key(line: str) -> str | None:
    """Extract the airway key from an AWY record header.

    NASR reuses airway designators across regions (e.g. V334 exists in both
    California and Alaska). The one-char airway type at position 9 (blank =
    CONUS, "A" = Alaska, "H" = Hawaii) is appended to keep them distinct,
    e.g. "V334" vs "V334A".
    """
    designator = line[4:9].strip()
    if not designator:
        return None
    return designator + line[9:10].strip()


def _parse_awy_direction(field: str) -> str | None:
    """Extract the compass word from a direction field such as "NE BND"."""
    return field.replace("BND", "").strip() or None


def _parse_awy_point(line: str, record_type: str) -> tuple[str, int] | None:
    """Extract the airway key and sequence number of a record of the given type."""
    if not line.startswith(record_type):
        return None
    airway = _parse_awy_airway_key(line)
    seq_str = line[10:15].strip()
    if not airway or not seq_str.isdigit():
        return None
    return airway, int(seq_str)


def _parse_awy2_sequence(line: str) -> tuple[str, int] | None:
    """Extract the airway key and sequence number of any AWY2 record.

    Unlike _parse_awy2_record this also accepts points without coordinates,
    which are the U.S. border crossings.
    """
    return _parse_awy_point(line, "AWY2")


# Column ranges of an MEA, its direction, the opposite MEA and that one's direction
_CONVENTIONAL_MEA_COLUMNS = (slice(74, 79), slice(79, 85), slice(85, 90), slice(90, 96))
_GNSS_MEA_COLUMNS = (slice(217, 222), slice(222, 228), slice(228, 233), slice(233, 239))
_DME_MEA_COLUMNS = (slice(279, 284), slice(284, 290), slice(290, 295), slice(295, 301))
# Column ranges of each crossing altitude and its direction
_CROSSING_COLUMNS = (
    (slice(110, 115), slice(115, 122)),
    (slice(122, 127), slice(127, 134)),
)


def _parse_awy_altitude(field: str) -> int | None:
    """Read an altitude field in feet, None when blank."""
    text = field.strip()
    return int(text) if text.isdigit() else None


def _parse_directed_altitude(
    line: str, columns: tuple[slice, ...]
) -> DirectedAltitude | None:
    """Read an altitude with its opposite and directions, None when blank."""
    value, direction, opposite, opposite_direction = (line[c] for c in columns)
    altitude = _parse_awy_altitude(value)
    if altitude is None:
        return None
    return DirectedAltitude(
        altitude=altitude,
        direction=_parse_awy_direction(direction),
        opposite=_parse_awy_altitude(opposite),
        opposite_direction=_parse_awy_direction(opposite_direction),
    )


def _parse_crossings(line: str) -> tuple[Crossing, ...]:
    """Read the crossing altitudes of an AWY1 record, all at the one fix it names."""
    fix = re.search(r"\*([^*]+)\*", line[239:279])
    crossings = []
    for value, direction in _CROSSING_COLUMNS:
        altitude = _parse_awy_altitude(line[value])
        if altitude is not None:
            crossings.append(
                Crossing(
                    altitude=altitude,
                    direction=_parse_awy_direction(line[direction]),
                    fix=fix.group(1).strip() if fix else None,
                )
            )
    return tuple(crossings)


def _awy1_mea_columns(line: str) -> tuple[tuple[slice, ...], bool]:
    """Pick the MEA columns of an AWY1 record, and say whether they are GNSS ones.

    The conventional MEA wins. The GNSS one is used only where there is no
    conventional one, with its own opposite MEA and directions.
    """
    conventional = _parse_awy_altitude(line[_CONVENTIONAL_MEA_COLUMNS[0]])
    gnss = _parse_awy_altitude(line[_GNSS_MEA_COLUMNS[0]])
    if conventional is None and gnss is not None:
        return _GNSS_MEA_COLUMNS, True
    return _CONVENTIONAL_MEA_COLUMNS, False


def _parse_awy1_record(line: str) -> tuple[str, AirwayRestriction] | None:
    """Parse the altitudes of an AWY.txt AWY1 record.

    AWY.txt format is fixed-width. AWY1 records contain altitude restrictions:
    - Positions 0-4: Record type "AWY1"
    - Positions 4-9: Airway designator (e.g., "V27  ", "J1   ")
    - Positions 10-15: Sequence number
    - Positions 74-79: MEA (5 digits, right-justified, e.g., "05000")
    - Positions 79-85: MEA direction (e.g., "NE BND", may be blank)
    - Positions 85-90: MEA opposite direction (may be blank)
    - Positions 90-96: Direction of the opposite MEA (may be blank)
    - Positions 96-101: MAA
    - Positions 101-106: MOCA (5 digits or blank)
    - Positions 110-122 and 122-134: two MCAs, each followed by its direction
    - Position 134: "Y" for a gap in navigation signal coverage
    - Positions 217-239: the GNSS MEA, its direction, the opposite GNSS MEA and
      that one's direction, laid out like positions 74-96
    - Positions 239-279: the fix of the MCAs, e.g. "V244 *LIN*D"
    - Positions 279-301: the DME/DME/IRU MEA, laid out like positions 74-96

    Args:
        line: Raw AWY.txt record line

    Returns:
        Tuple of (airway_designator, AirwayRestriction) if valid, None otherwise
    """
    point = _parse_awy_point(line, "AWY1")
    if len(line) < 110 or point is None:
        return None
    airway, sequence = point

    columns, is_gnss = _awy1_mea_columns(line)
    mea_field, direction, opposite_field, opposite_direction = (
        line[column] for column in columns
    )
    mea = _parse_awy_altitude(mea_field)
    mea_opposite = _parse_awy_altitude(opposite_field)
    moca = _parse_awy_altitude(line[101:106])
    crossings = _parse_crossings(line)

    # Skip if no altitude data at all
    if (mea, mea_opposite, moca) == (None, None, None) and not crossings:
        return None

    gnss = _parse_directed_altitude(line, _GNSS_MEA_COLUMNS)
    return (
        airway,
        AirwayRestriction(
            airway=airway,
            sequence=sequence,
            mea=mea,
            mea_opposite=mea_opposite,
            moca=moca,
            mea_direction=_parse_awy_direction(direction),
            mea_opposite_direction=_parse_awy_direction(opposite_direction),
            is_gnss=is_gnss,
            gnss_beside=None if is_gnss else gnss,
            dme=_parse_directed_altitude(line, _DME_MEA_COLUMNS),
            maa=_parse_awy_altitude(line[96:101]),
            signal_gap=line[134:135] == "Y",
            crossings=crossings,
        ),
    )


def _parse_awy2_record(line: str) -> tuple[str, AirwayFix] | None:
    """Parse an AWY.txt AWY2 record line for fix information.

    AWY.txt format is fixed-width. AWY2 records contain fix details.

    Args:
        line: Raw AWY.txt record line

    Returns:
        Tuple of (airway_designator, AirwayFix) if valid, None otherwise
    """
    if len(line) < 120:
        return None

    # Only process AWY2 records (fix location data)
    record_type = line[0:4].strip()
    if record_type != "AWY2":
        return None

    try:
        airway = _parse_awy_airway_key(line)
        if not airway:
            return None

        seq_str = line[10:15].strip()
        if not seq_str.isdigit():
            return None
        sequence = int(seq_str)

        # Find latitude and longitude using regex
        lat_match = re.search(r"(\d{2})-(\d{2})-(\d{2}\.?\d*)([NS])", line)
        lon_match = re.search(r"(\d{2,3})-(\d{2})-(\d{2}\.?\d*)([EW])", line)

        if not lat_match or not lon_match:
            return None

        # Parse latitude
        lat_deg = int(lat_match.group(1))
        lat_min = int(lat_match.group(2))
        lat_sec = float(lat_match.group(3)) if lat_match.group(3) else 0.0
        latitude = lat_deg + lat_min / 60 + lat_sec / 3600
        if lat_match.group(4) == "S":
            latitude = -latitude

        # Parse longitude
        lon_deg = int(lon_match.group(1))
        lon_min = int(lon_match.group(2))
        lon_sec = float(lon_match.group(3)) if lon_match.group(3) else 0.0
        longitude = lon_deg + lon_min / 60 + lon_sec / 3600
        if lon_match.group(4) == "W":
            longitude = -longitude

        # Extract fix identifier from the remaining part of the line
        remaining = line[lon_match.end() :]

        fix_id = None

        # Pattern 1: Look for *FIXID* pattern (most common for fixes)
        star_match = re.search(r"\*([A-Z]{2,5})\*", remaining)
        if star_match:
            fix_id = star_match.group(1)
        else:
            # Pattern 2: Look for 3-letter code followed by airway (for VORTACs)
            id_match = re.search(r"\s+([A-Z]{2,5})\s+" + re.escape(airway), remaining)
            if id_match:
                fix_id = id_match.group(1)

        if not fix_id:
            return None

        return (
            airway,
            AirwayFix(
                identifier=fix_id,
                sequence=sequence,
                latitude=latitude,
                longitude=longitude,
                mra=_parse_awy_altitude(line[111:116]),
            ),
        )

    except (IndexError, ValueError):
        return None


_MCA_REMARK = re.compile(
    r"(?P<altitude>\d+)(?:\s*-)?\s*MCA\s+(?P<facility>[^,]+?)\s*,[^,]*,"
    r"\s*(?P<direction>[NS]?[EW]|[NS])\s+BND"
)


@dataclass(frozen=True)
class _Remark:
    """The text of an AWY4 or AWY5 record."""

    airway: str
    sequence: int
    text: str


def _parse_awy_remark(line: str) -> _Remark | None:
    """Read a remark that gives an altitude or a signal gap, None for any other."""
    if not line.startswith(("AWY4", "AWY5")):
        return None
    point = _parse_awy_point(line, line[:4])
    text = line[15:217].strip()
    if point is None or not re.search(r"\bMCA\b|MEA GAP AT COP", text):
        return None
    return _Remark(*point, text)


def _apply_remark(
    remark: _Remark, restriction: AirwayRestriction, facilities: dict[str, str]
) -> None:
    """Add what a remark says to the restriction of its sequence number.

    Args:
        remark: The remark
        restriction: The restriction with the remark's airway and sequence number
        facilities: The fix identifier of each facility name on the airway
    """
    if "MEA GAP AT COP" in remark.text:
        restriction.signal_gap = True
        return
    match = _MCA_REMARK.fullmatch(remark.text)
    if match is None:
        logger.warning(
            "Could not read the MCA remark on %s at sequence %d: %s",
            remark.airway,
            remark.sequence,
            remark.text,
        )
        return
    restriction.crossings += (
        Crossing(
            altitude=int(match["altitude"]),
            direction=match["direction"],
            fix=facilities.get(match["facility"]),
        ),
    )


def _apply_remarks(
    remarks: list[_Remark],
    restrictions: dict[str, dict[int, AirwayRestriction]],
    facilities: dict[str, dict[str, str]],
) -> None:
    """Add the remarks to their restrictions, logging each that has none."""
    for remark in remarks:
        restriction = restrictions.get(remark.airway, {}).get(remark.sequence)
        if restriction is None:
            logger.warning(
                "Dropped a remark on %s at sequence %d, which has no altitudes: %s",
                remark.airway,
                remark.sequence,
                remark.text,
            )
            continue
        _apply_remark(remark, restriction, facilities.get(remark.airway, {}))


def _parse_awy_lines(lines: Iterable[str]) -> AirwayData:
    """Collect the airway records of AWY.txt lines."""
    airways: dict[str, list[AirwayFix]] = {}
    restrictions: dict[str, dict[int, AirwayRestriction]] = {}
    sequences: dict[str, set[int]] = {}
    facilities: dict[str, dict[str, str]] = {}  # Fix identifiers by facility name
    remarks: list[_Remark] = []

    for line in lines:
        if restriction_record := _parse_awy1_record(line):
            airway, restriction = restriction_record
            restrictions.setdefault(airway, {})[restriction.sequence] = restriction
        if fix_record := _parse_awy2_record(line):
            airway, fix = fix_record
            airways.setdefault(airway, []).append(fix)
            names = facilities.setdefault(airway, {})
            names.setdefault(line[15:45].strip(), fix.identifier)
        if remark := _parse_awy_remark(line):
            remarks.append(remark)
        if point_record := _parse_awy2_sequence(line):
            airway, sequence = point_record
            sequences.setdefault(airway, set()).add(sequence)

    for fixes in airways.values():
        fixes.sort(key=lambda f: f.sequence)
    # A remark can come before the record it adds to
    _apply_remarks(remarks, restrictions, facilities)

    return AirwayData(
        airways=airways,
        restrictions=restrictions,
        sequences={airway: sorted(seqs) for airway, seqs in sequences.items()},
    )


@lru_cache(maxsize=1)
def load_airway_data() -> AirwayData:
    """Load airway fixes, restrictions and point sequences from one AWY.txt.

    Returns:
        The airway data, empty when AWY.txt is missing or cannot be read.
    """
    cache_path = ensure_nasr_data(["AWY"], quiet=True)
    if not cache_path:
        return AirwayData({}, {}, {})

    awy_file = cache_path / "AWY.txt"
    if not awy_file.exists():
        return AirwayData({}, {}, {})

    try:
        with open(awy_file, "r", encoding="latin-1") as f:
            return _parse_awy_lines(f)
    except OSError as error:
        logger.warning("Could not read %s: %s", awy_file, error)
        return AirwayData({}, {}, {})


def clear_nasr_cache() -> None:
    """Clear the LRU caches for NASR lookups, and forget a failed navaid load."""
    _read_navaid_data.cache_clear()
    _index_navaids.cache_clear()
    _navaid_failure.at = None
    load_airway_data.cache_clear()
