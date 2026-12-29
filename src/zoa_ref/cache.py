"""AIRAC-aware caching for ZOA Reference Tool.

This module provides caching infrastructure with automatic invalidation
based on AIRAC (Aeronautical Information Regulation And Control) cycles.
AIRAC cycles are 28 days and follow a predictable schedule.

Chart PDFs and analysis results are cached per-AIRAC cycle and automatically
invalidate when a new cycle begins.
"""

import json
import logging
import os
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from zoa_ref.config import CACHE_DIR

logger = logging.getLogger(__name__)

# AIRAC epoch: Cycle 2501 effective date
# All AIRAC cycles can be calculated from this reference point
AIRAC_EPOCH = date(2025, 1, 23)
CYCLE_DAYS = 28


# --- Writing Files ---


def write_whole(dest_file: Path, data: bytes) -> None:
    """Write data to dest_file so that a cut file never takes its name."""
    part_file = dest_file.with_name(f"{dest_file.name}.{os.getpid()}.part")
    try:
        part_file.write_bytes(data)
        try:
            os.replace(part_file, dest_file)
        except PermissionError:
            # Only a whole file takes this name, and Windows refuses to replace
            # one that another process has open
            if not dest_file.exists():
                raise
    finally:
        part_file.unlink(missing_ok=True)


# --- AIRAC Cycle Calculation ---


def get_current_airac_cycle() -> tuple[str, date, date]:
    """Calculate current AIRAC cycle and its date boundaries.

    AIRAC cycles follow a predictable 28-day schedule. This function
    calculates the current cycle ID and its exact start/end dates
    from a known epoch (cycle 2501 = January 23, 2025).

    Returns:
        Tuple of (cycle_id, start_date, end_date)
        Example: ("2512", date(2025, 11, 27), date(2025, 12, 24))
    """
    # Use UTC date: AIRAC cycles roll over at 0000 UTC, so a local-time
    # call near midnight UTC could land in the wrong cycle.
    today = datetime.now(tz=timezone.utc).date()
    days_since_epoch = (today - AIRAC_EPOCH).days
    cycle_number = days_since_epoch // CYCLE_DAYS  # 0-indexed from 2501

    # Calculate year and cycle within year
    # Note: There are 13 cycles per year (28 * 13 = 364 days)
    year = 2025 + (cycle_number // 13)
    cycle_in_year = (cycle_number % 13) + 1
    cycle_id = f"{year % 100:02d}{cycle_in_year:02d}"

    start_date = AIRAC_EPOCH + timedelta(days=cycle_number * CYCLE_DAYS)
    end_date = start_date + timedelta(days=CYCLE_DAYS - 1)

    return cycle_id, start_date, end_date


def extract_airac_from_url(pdf_url: str) -> str | None:
    """Extract AIRAC cycle identifier from FAA chart URL.

    FAA chart URLs contain the AIRAC cycle in the path:
    https://aeronav.faa.gov/d-tpp/2512/filename.PDF

    Args:
        pdf_url: URL to an FAA chart PDF

    Returns:
        AIRAC cycle identifier (e.g., "2512") or None if not found
    """
    match = re.search(r"/d-tpp/(\d{4})/", pdf_url)
    return match.group(1) if match else None


def get_airac_for_caching(pdf_url: str | None = None) -> str:
    """Get the AIRAC cycle to use for caching.

    If a PDF URL is provided and contains an AIRAC cycle, use that.
    Otherwise, calculate the current cycle from the epoch.

    Args:
        pdf_url: Optional URL to extract AIRAC from

    Returns:
        AIRAC cycle identifier (e.g., "2512")
    """
    if pdf_url:
        airac = extract_airac_from_url(pdf_url)
        if airac:
            return airac

    cycle_id, _, _ = get_current_airac_cycle()
    return cycle_id


# --- Chart PDF Caching ---


def _sanitize_filename(name: str) -> str:
    """Sanitize a string for use as a filename."""
    # Replace spaces and special chars with underscores
    safe = re.sub(r"[^\w\-.]", "_", name)
    # Collapse multiple underscores
    safe = re.sub(r"_+", "_", safe)
    return safe.strip("_")


def get_chart_cache_path(airport: str, chart_name: str, airac: str) -> Path:
    """Get the cache path for a chart PDF.

    Args:
        airport: Airport code (e.g., "OAK")
        chart_name: Chart name (e.g., "CNDEL FIVE")
        airac: AIRAC cycle (e.g., "2512")

    Returns:
        Path to the cached PDF file
    """
    safe_name = _sanitize_filename(chart_name)
    return CACHE_DIR / "charts" / airac / airport.upper() / f"{safe_name}.pdf"


def get_cached_chart_pdf(airport: str, chart_name: str, airac: str) -> bytes | None:
    """Retrieve a cached chart PDF.

    Args:
        airport: Airport code
        chart_name: Chart name
        airac: AIRAC cycle

    Returns:
        PDF bytes if cached, None otherwise
    """
    cache_path = get_chart_cache_path(airport, chart_name, airac)
    if cache_path.exists():
        try:
            return cache_path.read_bytes()
        except OSError:
            return None
    return None


def cache_chart_pdf(
    airport: str, chart_name: str, pdf_data: bytes, airac: str
) -> Path | None:
    """Cache a chart PDF.

    Args:
        airport: Airport code
        chart_name: Chart name
        pdf_data: PDF bytes to cache
        airac: AIRAC cycle

    Returns:
        Path to cached file, or None if caching failed
    """
    cache_path = get_chart_cache_path(airport, chart_name, airac)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(cache_path, pdf_data)
        return cache_path
    except OSError:
        return None


def get_cached_chart_pdf_by_url(pdf_url: str) -> bytes | None:
    """Retrieve a cached chart PDF by its URL.

    Extracts the AIRAC cycle and generates a cache key from the URL.

    Args:
        pdf_url: Full URL to the chart PDF

    Returns:
        PDF bytes if cached, None otherwise
    """
    airac = extract_airac_from_url(pdf_url)
    if not airac:
        return None

    # Extract filename from URL as cache key
    # URL format: https://aeronav.faa.gov/d-tpp/2512/00294CNDEL.PDF
    match = re.search(r"/([^/]+\.PDF)$", pdf_url, re.IGNORECASE)
    if not match:
        return None

    filename = match.group(1)
    cache_path = CACHE_DIR / "charts" / airac / "by_url" / filename

    if cache_path.exists():
        try:
            return cache_path.read_bytes()
        except OSError:
            return None
    return None


def cache_chart_pdf_by_url(pdf_url: str, pdf_data: bytes) -> Path | None:
    """Cache a chart PDF using its URL as the key.

    Args:
        pdf_url: Full URL to the chart PDF
        pdf_data: PDF bytes to cache

    Returns:
        Path to cached file, or None if caching failed
    """
    airac = extract_airac_from_url(pdf_url)
    if not airac:
        return None

    # Extract filename from URL
    match = re.search(r"/([^/]+\.PDF)$", pdf_url, re.IGNORECASE)
    if not match:
        return None

    filename = match.group(1)
    cache_path = CACHE_DIR / "charts" / airac / "by_url" / filename

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(cache_path, pdf_data)
        return cache_path
    except OSError:
        return None


# --- Analysis Result Caching ---


def get_analysis_cache_path(
    airport: str, chart_name: str, analysis_type: str, airac: str
) -> Path:
    """Get the cache path for chart analysis results.

    Args:
        airport: Airport code
        chart_name: Chart name
        analysis_type: Type of analysis ("star" or "iap")
        airac: AIRAC cycle

    Returns:
        Path to the cached JSON file
    """
    safe_name = _sanitize_filename(chart_name)
    return (
        CACHE_DIR
        / "analysis"
        / airac
        / airport.upper()
        / f"{safe_name}_{analysis_type}.json"
    )


def get_cached_analysis(
    airport: str, chart_name: str, analysis_type: str, airac: str
) -> dict | None:
    """Retrieve cached analysis results.

    Args:
        airport: Airport code
        chart_name: Chart name
        analysis_type: Type of analysis ("star" or "iap")
        airac: AIRAC cycle

    Returns:
        Analysis dict if cached, None otherwise
    """
    cache_path = get_analysis_cache_path(airport, chart_name, analysis_type, airac)
    if cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
    return None


def cache_analysis(
    airport: str, chart_name: str, analysis_type: str, analysis: dict, airac: str
) -> None:
    """Cache analysis results.

    Args:
        airport: Airport code
        chart_name: Chart name
        analysis_type: Type of analysis ("star" or "iap")
        analysis: Analysis data to cache
        airac: AIRAC cycle
    """
    cache_path = get_analysis_cache_path(airport, chart_name, analysis_type, airac)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(analysis, f)
    except OSError:
        pass


# --- Procedure Headings Caching (AIRAC-aware) ---


def get_headings_cache_path(uuid: str, airac: str) -> Path:
    """Get the cache path for procedure headings.

    Args:
        uuid: Procedure UUID
        airac: AIRAC cycle

    Returns:
        Path to the cached JSON file
    """
    safe_uuid = uuid.replace("/", "_").replace("\\", "_")
    return CACHE_DIR / "procedures" / "headings" / airac / f"{safe_uuid}.json"


def get_cached_headings(uuid: str, airac: str) -> list[dict] | None:
    """Retrieve cached procedure headings.

    Args:
        uuid: Procedure UUID
        airac: AIRAC cycle

    Returns:
        List of heading dicts if cached, None otherwise
    """
    cache_path = get_headings_cache_path(uuid, airac)
    if cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("headings", [])
        except (OSError, json.JSONDecodeError):
            return None
    return None


def cache_headings(uuid: str, headings: list[dict], airac: str) -> None:
    """Cache procedure headings.

    Args:
        uuid: Procedure UUID
        headings: List of heading dicts to cache
        airac: AIRAC cycle
    """
    cache_path = get_headings_cache_path(uuid, airac)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"headings": headings}, f)
    except OSError:
        pass


# --- Procedure PDF Caching (AIRAC-aware) ---


def get_procedure_pdfs_dir() -> Path:
    """Get the folder that holds the cached procedure PDFs, one folder per cycle."""
    return CACHE_DIR / "procedures" / "pdfs"


def get_procedure_pdf_cache_path(uuid: str, airac: str) -> Path:
    """Get the cache path for a procedure PDF.

    Args:
        uuid: Procedure UUID
        airac: AIRAC cycle

    Returns:
        Path to the cached PDF file
    """
    safe_uuid = uuid.replace("/", "_").replace("\\", "_")
    return get_procedure_pdfs_dir() / airac / f"{safe_uuid}.pdf"


def get_cached_procedure_pdf(uuid: str, airac: str) -> bytes | None:
    """Retrieve a cached procedure PDF.

    Args:
        uuid: Procedure UUID
        airac: AIRAC cycle

    Returns:
        PDF bytes if cached, None otherwise
    """
    cache_path = get_procedure_pdf_cache_path(uuid, airac)
    if cache_path.exists():
        try:
            return cache_path.read_bytes()
        except OSError:
            return None
    return None


def get_newest_procedure_pdf(uuid: str) -> bytes | None:
    """Retrieve a procedure PDF's copy from the newest AIRAC cycle that cached it.

    Args:
        uuid: Procedure UUID

    Returns:
        PDF bytes, or None if no cycle holds a copy or the newest one is empty or
        can't be read
    """
    try:
        cycles = sorted(
            (
                folder.name
                for folder in get_procedure_pdfs_dir().iterdir()
                if re.fullmatch(r"[0-9]{4}", folder.name)
            ),
            reverse=True,
        )
        for cycle in cycles:
            cache_path = get_procedure_pdf_cache_path(uuid, cycle)
            if cache_path.exists():
                return cache_path.read_bytes() or None
    except FileNotFoundError:
        return None
    except OSError as error:
        logger.debug("Can't read the cached copy of procedure %s: %s", uuid, error)
    return None


def cache_procedure_pdf(uuid: str, pdf_data: bytes, airac: str) -> Path | None:
    """Cache a procedure PDF.

    Args:
        uuid: Procedure UUID
        pdf_data: PDF bytes to cache
        airac: AIRAC cycle

    Returns:
        Path to cached file, or None if caching failed
    """
    cache_path = get_procedure_pdf_cache_path(uuid, airac)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(cache_path, pdf_data)
        return cache_path
    except OSError:
        return None


# --- Cache Cleanup ---


def cleanup_old_airac_caches(keep_cycles: int = 2) -> int:
    """Remove cache directories for old AIRAC cycles.

    Keeps the most recent cycles and removes older ones to prevent
    cache bloat.

    Args:
        keep_cycles: Number of recent cycles to keep (default: 2)

    Returns:
        Number of directories removed
    """
    current_cycle, _, _ = get_current_airac_cycle()
    removed = 0

    # Check each AIRAC-based cache directory
    for cache_type in ["charts", "analysis", "processed"]:
        cache_base = CACHE_DIR / cache_type
        if not cache_base.exists():
            continue

        for airac_dir in cache_base.iterdir():
            if not airac_dir.is_dir():
                continue

            # Check if this looks like an AIRAC cycle directory
            if not re.match(r"^\d{4}$", airac_dir.name):
                continue

            # Skip if it's a recent cycle
            try:
                cycle_num = int(airac_dir.name)
                current_num = int(current_cycle)

                # Simple comparison - if more than keep_cycles behind, remove
                # This works because AIRAC cycles increment predictably
                if current_num - cycle_num > keep_cycles:
                    shutil.rmtree(airac_dir)
                    removed += 1
            except (ValueError, OSError):
                continue

    # Drop links in the current folder whose target cycle is gone
    removed += _remove_dangling_current_links()

    # Also clean up procedure headings cache
    headings_base = CACHE_DIR / "procedures" / "headings"
    if headings_base.exists():
        for airac_dir in headings_base.iterdir():
            if not airac_dir.is_dir():
                continue

            if not re.match(r"^\d{4}$", airac_dir.name):
                continue

            try:
                cycle_num = int(airac_dir.name)
                current_num = int(current_cycle)

                if current_num - cycle_num > keep_cycles:
                    shutil.rmtree(airac_dir)
                    removed += 1
            except (ValueError, OSError):
                continue

    # Clean up procedure PDFs cache
    pdfs_base = CACHE_DIR / "procedures" / "pdfs"
    if pdfs_base.exists():
        for airac_dir in pdfs_base.iterdir():
            if not airac_dir.is_dir():
                continue

            if not re.match(r"^\d{4}$", airac_dir.name):
                continue

            try:
                cycle_num = int(airac_dir.name)
                current_num = int(current_cycle)

                if current_num - cycle_num > keep_cycles:
                    shutil.rmtree(airac_dir)
                    removed += 1
            except (ValueError, OSError):
                continue

    # Clean up old CIFP data files
    cifp_base = CACHE_DIR / "cifp"
    if cifp_base.exists():
        for cifp_file in cifp_base.iterdir():
            if not cifp_file.is_file():
                continue

            # CIFP files are named like "FAACIFP18-2512"
            match = re.match(r"^FAACIFP\d+-(\d{4})$", cifp_file.name)
            if not match:
                continue

            try:
                cycle_num = int(match.group(1))
                current_num = int(current_cycle)

                if current_num - cycle_num > keep_cycles:
                    cifp_file.unlink()
                    removed += 1
            except (ValueError, OSError):
                continue

    # Clean up old NASR data directories
    nasr_base = CACHE_DIR / "nasr"
    if nasr_base.exists():
        for nasr_dir in nasr_base.iterdir():
            if not nasr_dir.is_dir():
                continue

            # NASR directories are named by cycle ID (e.g., "2512")
            if not re.match(r"^\d{4}$", nasr_dir.name):
                continue

            try:
                cycle_num = int(nasr_dir.name)
                current_num = int(current_cycle)

                if current_num - cycle_num > keep_cycles:
                    shutil.rmtree(nasr_dir)
                    removed += 1
            except (ValueError, OSError):
                continue

    return removed


def clear_all_airac_cache() -> int:
    """Clear all AIRAC-based cache data.

    Does NOT clear time-based caches (ICAO codes, etc.)

    Returns:
        Number of items removed
    """
    removed = 0

    for cache_type in [
        "charts",
        "analysis",
        "cifp",
        "chart_lists",
        "nasr",
        "processed",
    ]:
        cache_base = CACHE_DIR / cache_type
        if cache_base.exists():
            try:
                shutil.rmtree(cache_base)
                removed += 1
            except OSError:
                pass

    headings_base = CACHE_DIR / "procedures" / "headings"
    if headings_base.exists():
        try:
            shutil.rmtree(headings_base)
            removed += 1
        except OSError:
            pass

    return removed


# --- Processed PDF Caching (for browser viewing) ---


def get_processed_pdf_path(filename: str, airac: str) -> Path:
    """Get the cache path for a processed PDF (chart or procedure).

    These are the final PDFs opened by the browser, distinct from the raw
    cached PDFs used for download caching.

    Args:
        filename: Pre-sanitized filename (e.g., "ZOA_OAK_ILS_RWY_28R.pdf")
        airac: AIRAC cycle (e.g., "2512")

    Returns:
        Path to the processed PDF file
    """
    cache_dir = CACHE_DIR / "processed" / airac
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / filename


def link_stable_pdf(target: Path) -> Path:
    """Point a stable, AIRAC-independent link at a processed PDF.

    The browser history for opened PDFs is baked into the AIRAC cycle folder
    of their file URL, so it stops matching each cycle. This keeps a link at
    ``processed/current/<name>.pdf`` pointing at the cycle path instead.

    A symlink is preferred; a hardlink or a byte copy stands in where the
    platform or filesystem refuses one.

    Args:
        target: The processed PDF to link to (usually under a cycle folder)

    Returns:
        Path to the link inside the ``processed/current`` folder
    """
    current_dir = CACHE_DIR / "processed" / "current"
    current_dir.mkdir(parents=True, exist_ok=True)
    link_path = current_dir / target.name

    if link_path.is_symlink() and link_path.resolve() == target.resolve():
        return link_path

    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()

    try:
        link_path.symlink_to(target)
    except OSError:
        try:
            os.link(target, link_path)
        except OSError:
            shutil.copy2(target, link_path)
    return link_path


def _remove_dangling_current_links() -> int:
    """Remove links in the current folder whose target no longer exists.

    Returns:
        Number of dangling links removed
    """
    current_dir = CACHE_DIR / "processed" / "current"
    if not current_dir.exists():
        return 0

    removed = 0
    for entry in current_dir.iterdir():
        if entry.is_symlink() and not entry.exists():
            try:
                entry.unlink()
                removed += 1
            except OSError:
                continue
    return removed


# --- Chart List Caching (for autocomplete) ---


def get_chart_list_cache_path(airport: str, airac: str) -> Path:
    """Get the cache path for a chart list.

    Args:
        airport: Airport code (e.g., "OAK")
        airac: AIRAC cycle (e.g., "2512")

    Returns:
        Path to the cached JSON file
    """
    return CACHE_DIR / "chart_lists" / airac / f"{airport.upper()}.json"


def get_cached_chart_list(airport: str) -> list[str] | None:
    """Retrieve cached chart names for an airport.

    Uses current AIRAC cycle for cache lookup.

    Args:
        airport: Airport code

    Returns:
        List of chart names if cached, None otherwise
    """
    airac = get_airac_for_caching()
    cache_path = get_chart_list_cache_path(airport, airac)

    if cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("charts") or None
        except (OSError, json.JSONDecodeError):
            return None
    return None


def cache_chart_list(airport: str, chart_names: list[str]) -> None:
    """Cache chart names for an airport.

    Uses current AIRAC cycle for cache storage.

    Args:
        airport: Airport code
        chart_names: List of chart names to cache
    """
    airac = get_airac_for_caching()
    cache_path = get_chart_list_cache_path(airport, airac)

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"charts": chart_names}, f)
    except OSError:
        pass
