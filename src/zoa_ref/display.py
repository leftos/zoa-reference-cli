"""Display and formatting functions for CLI output."""

from collections.abc import Set as AbstractSet
from typing import Any

import click

from .airways import AirwayFix, AirwaySearchResult, FixAirwaysResult
from .atis import AtisInfo
from .charts import ChartMatch
from .cifp import CifpProcedureDetail, FixUsesResult, ProcedureLeg
from .descent import DescentMode, DescentResult, FixDescentResult
from .icao import AircraftSearchResult, AirlineSearchResult, AirportSearchResult
from .mea import MeaResult, MeaSegment
from .mea_fixes import FixNote, Reception
from .metar import MetarInfo
from .nasr import Crossing
from .navaids import NavaidSearchResult
from .nct_routes import (
    FLOW_ORDER,
    Mismatch,
    Row,
    XferAnswer,
    XferQuery,
    combine_chain,
    handoff_symbol,
    matched_items,
    row_flow_names,
)
from .positions import PositionSearchResult
from .procedures import ProcedureMatch
from .routes import FLIGHTS_HEADING, RouteSearchResult
from .scratchpads import ScratchpadFacility, ScratchpadResult


def print_table_header(title: str, header: str) -> None:
    """Print standard table header with title and column headers."""
    click.echo()
    click.echo("=" * 80)
    click.echo(title)
    click.echo("=" * 80)
    click.echo(header)
    click.echo("-" * 80)


def print_table_empty(title: str, message: str) -> None:
    """Print empty table with title and message."""
    click.echo()
    click.echo("=" * 80)
    click.echo(title)
    click.echo("=" * 80)
    click.echo(f"  {message}")
    click.echo()


def _report_unread_sections(result: RouteSearchResult, show_flights: bool) -> bool:
    """Name each unread section whose content was asked for, on stderr.

    Returns:
        True if any was named.
    """
    asked = [
        heading
        for heading in result.unread_sections
        if show_flights or heading != FLIGHTS_HEADING
    ]
    for heading in asked:
        click.echo(
            f'Couldn\'t read the "{heading}" section of the routes page.', err=True
        )
    return bool(asked)


def display_routes(
    result: RouteSearchResult,
    max_real_world: int | None = 5,
    show_flights: bool = False,
) -> None:
    """Display route search results in formatted CLI output."""
    any_unread = _report_unread_sections(result, show_flights)

    # Check if all results are empty
    has_any = (
        result.tec_aar_adr
        or result.loa_rules
        or result.real_world
        or (show_flights and result.recent_flights)
    )

    if not has_any:
        if not any_unread:
            click.echo("\nNo routes found.")
        return

    click.echo()

    # TEC/AAR/ADR Routes
    display_tec_aar_adr_table(result.tec_aar_adr)

    # LOA Rules
    display_loa_rules_table(result.loa_rules)

    # Real World Routes
    display_real_world_table(result.real_world, max_routes=max_real_world)

    # Recent Flights (only if requested)
    if show_flights:
        display_recent_flights_table(result.recent_flights)


def display_tec_aar_adr_table(routes: list) -> None:
    """Display TEC/AAR/ADR table with formatting."""
    if not routes:
        return

    click.echo("=" * 80)
    click.echo("TEC/AAR/ADR ROUTES")
    click.echo("=" * 80)

    # Header
    click.echo(f"{'Dep Rwy':<10} {'Arr Rwy':<10} {'Types':<10} Route")
    click.echo("-" * 80)

    for r in routes:
        prefix = f"{r.dep_runway:<10} {r.arr_runway:<10} {r.types:<10} "
        route_lines = [line.strip() for line in r.route.splitlines() if line.strip()]
        first, *alternates = route_lines or [""]
        click.echo(f"{prefix}{first}")
        for alternate in alternates:
            click.echo(f"{' ' * len(prefix)}{alternate}")
    click.echo()


def display_loa_rules_table(rules: list) -> None:
    """Display LOA Rules table with formatting."""
    if not rules:
        return

    click.echo("=" * 80)
    click.echo("LOA RULES")
    click.echo("=" * 80)

    # Header
    click.echo(f"{'Route':<35} {'RNAV?':<8} Notes")
    click.echo("-" * 80)

    for r in rules:
        # Truncate route if too long
        route_display = r.route[:33] + ".." if len(r.route) > 35 else r.route
        click.echo(f"{route_display:<35} {r.rnav:<8} {r.notes}")
    click.echo()


def display_real_world_table(routes: list, max_routes: int | None = None) -> None:
    """Display Real World Routes table with formatting."""
    if not routes:
        return

    click.echo("=" * 80)
    click.echo("REAL WORLD ROUTES")
    click.echo("=" * 80)

    # Limit routes if max_routes is set
    display_routes_list = routes if max_routes is None else routes[:max_routes]
    truncated = max_routes is not None and len(routes) > max_routes

    # Header
    click.echo(f"{'Freq':<10} {'Route':<45} Altitude")
    click.echo("-" * 80)

    for r in display_routes_list:
        # Truncate route if too long
        route_display = r.route[:43] + ".." if len(r.route) > 45 else r.route
        click.echo(f"{r.frequency:<10} {route_display:<45} {r.altitude}")

    if truncated:
        click.echo(
            f"\nShowing top {max_routes} of {len(routes)} routes (use -a for all)"
        )
    click.echo()


def display_recent_flights_table(flights: list) -> None:
    """Display Recent Flights table with formatting."""
    if not flights:
        return

    click.echo("=" * 80)
    click.echo("RECENT FLIGHTS")
    click.echo("=" * 80)

    # Header
    click.echo(f"{'Callsign':<12} {'Type':<8} {'Route':<40} Altitude")
    click.echo("-" * 80)

    for f in flights:
        # Truncate route if too long
        route_display = f.route[:38] + ".." if len(f.route) > 40 else f.route
        click.echo(
            f"{f.callsign:<12} {f.aircraft_type:<8} {route_display:<40} {f.altitude}"
        )
    click.echo()


def display_airlines(result: AirlineSearchResult) -> None:
    """Display airline search results in formatted CLI output."""
    if not result.results:
        print_table_empty("AIRLINE CODES", f"No airlines found for '{result.query}'.")
        return

    print_table_header(
        "AIRLINE CODES",
        f"{'ICAO':<8} {'Telephony':<15} {'Name':<35} Country",
    )

    for airline in result.results:
        name_display = (
            airline.name[:33] + ".." if len(airline.name) > 35 else airline.name
        )
        click.echo(
            f"{airline.icao_id:<8} {airline.telephony:<15} {name_display:<35} {airline.country}"
        )


def display_airport_codes(result: AirportSearchResult) -> None:
    """Display airport code search results in formatted CLI output."""
    if not result.results:
        print_table_empty("AIRPORT CODES", f"No airports found for '{result.query}'.")
        return

    print_table_header(
        "AIRPORT CODES",
        f"{'ICAO':<8} {'Local':<8} Name",
    )

    for airport in result.results:
        click.echo(f"{airport.icao_id:<8} {airport.local_id:<8} {airport.name}")


def display_aircraft(result: AircraftSearchResult) -> None:
    """Display aircraft search results in formatted CLI output."""
    if not result.results:
        print_table_empty("AIRCRAFT TYPES", f"No aircraft found for '{result.query}'.")
        return

    print_table_header(
        "AIRCRAFT TYPES",
        f"{'Type':<8} {'Manufacturer/Model':<30} {'Eng':<5} {'Wt':<4} {'CWT':<5} {'SRS':<5} LAHSO",
    )

    for ac in result.results:
        mfr_model = f"{ac.manufacturer} {ac.model}"
        mfr_display = mfr_model[:28] + ".." if len(mfr_model) > 30 else mfr_model
        click.echo(
            f"{ac.type_designator:<8} {mfr_display:<30} {ac.engine:<5} "
            f"{ac.faa_weight:<4} {ac.cwt:<5} {ac.srs:<5} {ac.lahso}"
        )


def display_atis(atis_list: list[AtisInfo]) -> None:
    """Display ATIS information in formatted CLI output."""
    for atis in atis_list:
        click.echo()
        click.echo("=" * 80)
        click.echo(f"ATIS - {atis.airport}")
        click.echo("=" * 80)
        click.echo(atis.raw_text)
    click.echo()


_FLIGHT_CAT_COLORS = {
    "VFR": "green",
    "MVFR": "blue",
    "IFR": "red",
    "LIFR": "magenta",
}


def _format_wind(metar: MetarInfo) -> str:
    """Format wind string from METAR fields."""
    if metar.wind_dir is None or metar.wind_speed is None:
        return "Calm"
    if metar.wind_speed == 0:
        return "Calm"
    gust = f"G{metar.wind_gust}" if metar.wind_gust else ""
    # wdir is "VRB" for variable winds, an int otherwise
    if isinstance(metar.wind_dir, str):
        return f"{metar.wind_dir}{metar.wind_speed:02d}{gust}KT"
    return f"{metar.wind_dir:03d}{metar.wind_speed:02d}{gust}KT"


def _format_altimeter(altim: float | None) -> str:
    """Format altimeter in inHg from hPa value."""
    if altim is None:
        return ""
    inhg = altim * 0.02953
    return f"A{inhg:.2f}"


def display_metar(metars: list[MetarInfo]) -> None:
    """Display METAR information with flight category and highlights."""
    for metar in metars:
        click.echo()
        click.echo("=" * 80)

        # Station header with flight category color
        cat = metar.flight_category or "UNK"
        cat_color = _FLIGHT_CAT_COLORS.get(cat, "white")
        header = f"METAR - {metar.station}"
        if metar.name:
            header += f" ({metar.name})"
        click.echo(header)
        click.echo("=" * 80)

        # Raw METAR
        click.echo(metar.raw)
        click.echo()

        # Flight category
        click.echo("  Flight Category: ", nl=False)
        click.secho(f"{cat}", fg=cat_color, bold=True)

        # Wind (always highlighted)
        wind_str = _format_wind(metar)
        click.echo("  Wind:            ", nl=False)
        click.secho(wind_str, fg="cyan", bold=True)

        # Altimeter (always highlighted)
        altim_str = _format_altimeter(metar.altimeter)
        if altim_str:
            click.echo("  Altimeter:       ", nl=False)
            click.secho(altim_str, fg="cyan", bold=True)

        # Visibility
        if metar.visibility:
            click.echo(f"  Visibility:      {metar.visibility} SM")

        # Lowest cloud layer and ceiling
        if metar.clouds:
            # Lowest layer = first cloud entry with a base
            lowest = None
            ceiling = None
            for cloud in metar.clouds:
                cover = cloud.get("cover", "")
                base = cloud.get("base")
                if cover and base is not None:
                    if lowest is None:
                        lowest = (cover, base)
                    # Ceiling = first BKN or OVC (or VV for obscuration)
                    if ceiling is None and cover in ("BKN", "OVC", "VV"):
                        ceiling = (cover, base)

            if lowest:
                click.echo(f"  Lowest Layer:    {lowest[0]} {lowest[1]:,}ft AGL")
            if ceiling:
                click.echo(f"  Ceiling:         {ceiling[0]} {ceiling[1]:,}ft AGL")
            elif lowest:
                click.echo("  Ceiling:         Unlimited")

        # Temperature / Dewpoint
        if metar.temp_c is not None:
            dew = (
                f" / Dewpoint: {metar.dewp_c:.1f}C" if metar.dewp_c is not None else ""
            )
            click.echo(f"  Temperature:     {metar.temp_c:.1f}C{dew}")

        # Weather phenomena
        if metar.wx_string:
            click.echo(f"  Weather:         {metar.wx_string}")

    click.echo()


def display_chart_matches(matches: list[ChartMatch]) -> None:
    """Display numbered list of matching charts."""
    click.echo("\nMultiple charts found:")
    click.echo("-" * 60)
    for i, match in enumerate(matches, start=1):
        chart = match.chart
        type_str = chart.chart_code if chart.chart_code else "?"
        click.echo(
            f"  [{i}] [{type_str:<4}] {chart.chart_name} (score: {match.score:.2f})"
        )
    click.echo()


def display_procedure_matches(matches: list[ProcedureMatch]) -> None:
    """Display numbered list of matching procedures."""
    click.echo("\nMultiple procedures found:")
    click.echo("-" * 60)
    for i, match in enumerate(matches, start=1):
        click.echo(f"  [{i}] {match.procedure.name} (score: {match.score:.2f})")
    click.echo()


def display_positions(result: PositionSearchResult) -> None:
    """Display position search results in formatted CLI output."""
    if not result.results:
        print_table_empty("POSITIONS", f"No positions found for '{result.query}'.")
        return

    print_table_header(
        "POSITIONS",
        f"{'Name':<25} {'TCP':<6} {'Callsign':<15} {'Radio Name':<18} Freq",
    )

    for pos in result.results:
        name_display = pos.name[:23] + ".." if len(pos.name) > 25 else pos.name
        callsign_display = (
            pos.callsign[:13] + ".." if len(pos.callsign) > 15 else pos.callsign
        )
        radio_display = (
            pos.radio_name[:16] + ".." if len(pos.radio_name) > 18 else pos.radio_name
        )
        click.echo(
            f"{name_display:<25} {pos.tcp:<6} {callsign_display:<15} {radio_display:<18} {pos.frequency}"
        )


def display_scratchpads(result: ScratchpadResult) -> None:
    """Display scratchpad results in formatted CLI output."""
    if not result.scratchpads:
        print_table_empty(
            "SCRATCHPADS", f"No scratchpads found for '{result.facility}'."
        )
        return

    print_table_header(
        f"SCRATCHPADS - {result.facility}",
        f"{'Code':<12} Meaning",
    )

    for sp in result.scratchpads:
        click.echo(f"{sp.code:<12} {sp.meaning}")


def display_scratchpad_facilities(facilities: list[ScratchpadFacility]) -> None:
    """Display available scratchpad facilities."""
    if not facilities:
        click.echo("\nNo facilities found.")
        return

    click.echo("\nAvailable facilities:")
    click.echo("-" * 40)
    # Display as comma-separated list
    values = [fac.value for fac in facilities]
    click.echo(f"  {', '.join(values)}")


def display_navaids(result: NavaidSearchResult) -> None:
    """Display navaid search results in compact CLI output."""
    if not result.results:
        click.echo(f"\nNo navaids found for '{result.query}'.")
        return

    for navaid in result.results:
        # Format: FMG - MUSTANG VORTAC (Las Vegas, NV) [36.0228, -115.0033]
        location_parts = []
        if navaid.city:
            location_parts.append(navaid.city)
        if navaid.state:
            location_parts.append(navaid.state)
        location = ", ".join(location_parts) if location_parts else "Unknown"

        click.echo(
            f"{navaid.ident} - {navaid.name} {navaid.navaid_type} "
            f"({location}) [{navaid.latitude:.4f}, {navaid.longitude:.4f}]"
        )


def display_descent(result: DescentResult) -> None:
    """Display descent calculation results."""
    if result.mode == DescentMode.DISTANCE_NEEDED:
        assert result.target_alt is not None and result.distance_needed is not None
        alt_change = result.current_alt - result.target_alt
        click.echo(
            f"\n{alt_change:,} ft descent requires {result.distance_needed:.1f} nm"
        )
    else:
        assert result.distance_nm is not None and result.altitude_at is not None
        assert result.altitude_lost is not None
        click.echo(
            f"\nAt {result.distance_nm:.1f} nm: {result.altitude_at:,} ft "
            f"({result.altitude_lost:,} ft descended)"
        )


def display_fix_descent(result: FixDescentResult) -> None:
    """Display fix-to-fix descent calculation results."""
    click.echo(
        f"\n{result.from_point} -> {result.to_point}: "
        f"{result.distance_nm:.1f} nm, {result.altitude_available:,} ft descent available"
    )


def _airway_fix_label(fix: AirwayFix, highlight_fixes: list[str] | None) -> str:
    """Label a fix for airway output: navaids get their name, highlights get brackets."""
    from .navaids import get_navaid_name

    label = fix.identifier
    if fix.is_navaid:
        name = get_navaid_name(fix.identifier)
        if name:
            label = f"{fix.identifier} ({name})"

    if highlight_fixes and fix.identifier in highlight_fixes:
        label = click.style(f"[{label}]", fg="yellow", bold=True)
    return label


def display_airway(result: AirwaySearchResult) -> None:
    """Display airway information with fixes.

    Shows the airway identifier, direction, and list of fixes, one block per
    continuous segment with a line naming each gap between segments.
    Navaids show their full name in parentheses.
    If a highlight fix is specified, it's marked with brackets.
    """
    if not result.airway:
        click.echo(f"\nAirway '{result.query}' not found.")
        return

    airway = result.airway

    # Header with direction
    direction_str = f" ({airway.direction})" if airway.direction else ""
    segments_str = f" in {len(airway.segments)} segments" if len(airway.segments) > 1 else ""
    click.echo()
    click.echo(f"AIRWAY {airway.identifier}{direction_str} - {len(airway.fixes)} fixes{segments_str}")
    click.echo()

    previous: list[AirwayFix] | None = None
    for segment in airway.segments:
        if previous:
            click.echo(f"  (no airway between {previous[-1].identifier} and {segment[0].identifier})")
        for line in _wrap_fix_parts([_airway_fix_label(fix, result.highlight_fixes) for fix in segment]):
            click.echo(line)
        previous = segment
    click.echo()


def _wrap_fix_parts(fix_parts: list[str]) -> list[str]:
    """Join fix labels with ".." and wrap to a reasonable line length.

    Uses click.unstyle to measure visible length (without ANSI codes).
    """
    max_width = 75
    lines = []
    current_line = ""
    current_visible_len = 0

    for part in fix_parts:
        separator = ".." if current_line else ""
        part_visible_len = len(click.unstyle(part))
        test_visible_len = current_visible_len + len(separator) + part_visible_len

        if test_visible_len > max_width and current_line:
            lines.append(current_line + "..")
            current_line = part
            current_visible_len = part_visible_len
        else:
            current_line = current_line + separator + part
            current_visible_len = test_visible_len

    if current_line:
        lines.append(current_line)
    return lines


def display_fix_airways(result: FixAirwaysResult) -> None:
    """Display all airways that contain a given fix, with its neighbours on its segment."""
    if not result.airways:
        click.echo(f"\nNo airways found containing '{result.query}'.")
        return

    fix = result.query.upper()
    click.echo()
    click.echo(f"FIX {fix} - found on {len(result.airways)} airway(s)")
    click.echo()

    for airway in result.airways:
        direction_str = f" ({airway.direction})" if airway.direction else ""

        # Build a snippet of fixes around the queried fix, within its segment
        segment = next((s for s in airway.segments if any(f.identifier == fix for f in s)), None)
        if segment is None:
            continue
        idx = next(i for i, f in enumerate(segment) if f.identifier == fix)

        # Show up to 2 fixes before and after
        start = max(0, idx - 2)
        end = min(len(segment), idx + 3)
        snippet_parts = [_airway_fix_label(f, [fix]) for f in segment[start:end]]

        prefix = ".." if start > 0 else ""
        suffix = ".." if end < len(segment) else ""
        snippet = prefix + "..".join(snippet_parts) + suffix

        click.echo(
            f"  {airway.identifier:<6}{direction_str:<14} "
            f"{len(airway.fixes):>2} fixes   {snippet}"
        )

    click.echo()


def _gnss_mark(is_gnss: bool) -> str:
    return " (GNSS)" if is_gnss else ""


def _echo_mea_verdict(result: MeaResult) -> None:
    """Print the safety status, or the maximum MEA when no altitude was given."""
    required = " - GNSS REQUIRED" if result.gnss_airways else ""
    if result.altitude is None:
        from_gnss = any(s.is_gnss and s.mea == result.max_mea for s in result.segments)
        click.echo(f"Maximum MEA: {result.max_mea:,} ft{_gnss_mark(from_gnss)}")
    elif result.is_safe:
        click.echo(
            click.style(
                f"SAFE: {result.altitude:,} ft meets MEA requirement of {result.max_mea:,} ft{required}",
                fg="green",
            )
        )
    elif result.is_safe is False:
        click.echo(
            click.style(
                f"WARNING: {result.altitude:,} ft is BELOW required MEA of {result.max_mea:,} ft",
                fg="yellow",
                bold=True,
            )
        )
    else:
        click.echo(
            click.style(
                f"INCOMPLETE: {result.altitude:,} ft meets the known MEAs (up to {result.max_mea:,} ft), "
                f"but part of the route has no MEA data{required}",
                fg="yellow",
            )
        )
    if result.altitude is not None and result.gnss_airways:
        click.echo(f"GNSS MEAs used on: {', '.join(result.gnss_airways)}.")
    click.echo()


_BOUND = {
    "N": "northbound",
    "NE": "northeastbound",
    "E": "eastbound",
    "SE": "southeastbound",
    "S": "southbound",
    "SW": "southwestbound",
    "W": "westbound",
    "NW": "northwestbound",
}
_UNNAMED_FIX = "a fix the FAA doesn't name"


def _bound(crossing: Crossing) -> str:
    """Spell out a crossing's direction after a space, empty when it has none."""
    if crossing.direction is None:
        return ""
    return f" {_BOUND.get(crossing.direction, crossing.direction)}"


def _fix_note_text(note: FixNote) -> str:
    """Describe an altitude at a fix."""
    if isinstance(note, Reception):
        return f"Identify {note.fix} at or above {note.altitude:,} (MRA)"
    if note.fix is None:
        return f"Minimum crossing altitude {note.altitude:,}{_bound(note)}, at {_UNNAMED_FIX} (MCA)"
    return f"Cross {note.fix}{_bound(note)} at or above {note.altitude:,} (MCA)"


def _echo_crossings_above(result: MeaResult) -> None:
    """Warn about each crossing altitude above the altitude asked about."""
    for crossing in result.crossings_above:
        click.echo(
            click.style(
                f"WARNING: {result.altitude:,} ft is below the {crossing.altitude:,} ft needed to cross "
                f"{crossing.fix or _UNNAMED_FIX}{_bound(crossing)} (MCA)",
                fg="yellow",
            )
        )


def _segment_altitudes(seg: MeaSegment) -> str:
    """Write the altitudes that apply along a segment."""
    items = [
        (seg.mea, f"MEA {{:,}} ft{_gnss_mark(seg.is_gnss)}"),
        (seg.gnss_beside, "{:,} (GNSS)"),
        (seg.dme, "{:,} (DME/DME/IRU)"),
        (seg.moca, "MOCA {:,}"),
        (seg.maa, "MAA {:,}"),
    ]
    return "   ".join(text.format(altitude) for altitude, text in items if altitude)


def _echo_mea_segment(label: str, seg: MeaSegment) -> None:
    """Print one segment after its padded label, with its notes under the MEA."""
    click.echo(f"{label}{_segment_altitudes(seg)}")
    notes = [_fix_note_text(note) for note in (*seg.crossings, *seg.receptions)]
    if seg.signal_gap:
        notes.append("Gap in navigation signal coverage at the MEA")
    for note in notes:
        click.echo(" " * len(label) + note)


def _echo_all_met(result: MeaResult) -> None:
    """Say that no segment has an MEA above the altitude asked about."""
    if result.missing:
        click.echo("All segments with an MEA meet the specified altitude.")
    else:
        click.echo("All segments meet the specified altitude requirement.")


def _echo_mea_segments(result: MeaResult) -> None:
    """Print the segments listed, or say that all of them are met."""
    if not result.segments:
        if result.altitude is not None:
            _echo_all_met(result)
        return

    if result.altitude is not None:
        click.echo(f"Segments exceeding {result.altitude:,} ft:")
        click.echo("-" * 60)

    # Highest MEA first
    segments = sorted(result.segments, key=lambda s: s.mea, reverse=True)
    labels = [f"  {seg.airway} {seg.segment_start} -> {seg.segment_end}" for seg in segments]
    width = max(len(label) for label in labels) + 4
    for label, seg in zip(labels, segments):
        _echo_mea_segment(label.ljust(width), seg)


def _echo_mea_notes(result: MeaResult) -> None:
    """Print how the route was read, the altitudes no segment shows and the gaps."""
    for fix, airway in result.off_airway:
        click.echo(f"{fix} is not on {airway}, so all of {airway} is counted.")
    for airway, other in result.unclear_junctions:
        click.echo(
            f"Where {airway} meets {other} is unclear, so all of {airway} is counted."
        )
    for name, key, others in result.read_as:
        verb = "exists" if len(others) == 1 else "exist"
        click.echo(f"{name} is read as {key}; {' and '.join(others)} also {verb}.")
    for airway, note in result.loose_notes:
        click.echo(f"{airway}: {_fix_note_text(note)}")
    if result.missing:
        click.echo(f"No MEA data for: {', '.join(result.missing)}")


def _xfer_classes(row: Row, answer: XferAnswer) -> str:
    """Return the classes a row answers for, as a line opens with them."""
    return " ".join(answer.shown_classes[row["id"]]) or "All"


def _with_symbol(sector: str) -> str:
    """Return a receiving sector's name followed by its handoff symbol, when it has one."""
    return f"{sector} {handoff_symbol(sector)}".rstrip()


def _xfer_first_field(row: Row, query: XferQuery) -> str:
    """Return who a line names: the other sector, or both sides for the LOA's ZOA side."""
    if query.sector.casefold() != "zoa" and row["from"]:
        return row["from"] if query.entry else _with_symbol(row["to"])
    if row["direction"] == "loa_departure":
        origin = row["from"] or "/".join(row["from_airports"])
        return f"{origin} to {_with_symbol(row['to'])}".strip()
    return f"{row['from']} to {_with_symbol(row['to']) or 'first sector entered'}"


def format_xfer_line(
    row: Row,
    query: XferQuery,
    answer: XferAnswer,
    chosen: AbstractSet[str],
    class_width: int,
) -> str:
    """Format one answered row as a single terse line.

    Args:
        row: The row to print.
        query: What was asked. Classes lead the line only when no class was asked for.
        answer: The answer holding the row, which says the classes it answers for.
        chosen: The chosen flows, holding the parent of any specific flow.
        class_width: The width to pad the classes to, the widest in the answer.

    Returns:
        The row's fields joined by commas, each left out when blank.
    """
    flows = "/".join(row_flow_names(row, chosen))
    first = _xfer_first_field(row, query) + (f" ({flows})" if flows else "")
    fields = (
        first,
        " or ".join(matched_items(row, query)),
        " or ".join(row["route"]),
        row["altitude"],
        row["info"],
        *row["qualifiers"],
        row["restrictions"],
        row["source"],
    )
    line = ", ".join(field for field in fields if field)
    if query.aircraft:
        return line
    return f"{_xfer_classes(row, answer).ljust(class_width)}  {line}"


def _display_xfer_mismatch(row: Row, mismatch: Mismatch) -> None:
    """Print both versions of a cell an exit row and its entry row disagree on."""
    exit_row, entry_row, field = mismatch.exit_row, mismatch.entry_row, mismatch.field
    other_table = "entry" if row["direction"] == "exit" else "exit"
    for line in (
        f"Warning: the {other_table} table disagrees on {field}:",
        f"{exit_row['from']} exit, SOP p{exit_row['page']}: {exit_row[field] or '(blank)'}",
        f"{entry_row['to']} entry, SOP p{entry_row['page']}: {entry_row[field] or '(blank)'}",
    ):
        click.secho(f"  {line}", fg="yellow")


def _display_xfer_chains(query: XferQuery, answer: XferAnswer) -> None:
    """Print, once for each receiving sector that combines, the sectors it combines to."""
    if query.entry:
        return
    for sector in dict.fromkeys(row["to"] for row in answer.rows):
        chain = combine_chain(sector)
        if chain:
            click.echo(f"{sector} combines to {', then '.join(chain)}")


def format_pacp_lines(query: XferQuery, answer: XferAnswer) -> list[str]:
    """Format the P-ACP part of an answer.

    Args:
        query: What was asked, which says whether to print the entries or their count.
        answer: What the lookup found.

    Returns:
        One line for each entry, or one line counting them, or none without entries.
    """
    if not answer.pacp:
        return []
    if query.pacp:
        return [_format_pacp_entry(entry) for entry in answer.pacp]
    count = len(answer.pacp)
    pronoun = "it" if count == 1 else "them"
    return [f"P-ACP: {count} may apply, add --pacp to read {pronoun}"]


def _format_pacp_entry(entry: dict[str, Any]) -> str:
    """Format one P-ACP entry with its sector, flows, letter and source."""
    flows = "/".join(entry["flows"])
    sector = f"{entry['sector']} ({flows})" if flows else entry["sector"]
    source = f"SOP §{entry['section']} p{entry['page']}"
    return f"P-ACP {sector} {entry['letter']}: {entry['text']} {source}"


def _display_xfer_pacp(query: XferQuery, answer: XferAnswer) -> None:
    """Print the P-ACP part of an answer."""
    for line in format_pacp_lines(query, answer):
        click.echo(line)


def display_xfer(
    query: XferQuery, answer: XferAnswer, chosen: AbstractSet[str]
) -> None:
    """Print an NCT handoff answer, closing with the flows it used.

    Args:
        query: What was asked.
        answer: What the lookup found.
        chosen: The flows the lookup used.
    """
    class_width = max(
        (len(_xfer_classes(row, answer)) for row in answer.rows), default=0
    )
    for row in answer.rows:
        click.echo(format_xfer_line(row, query, answer, chosen, class_width))
        for mismatch in answer.mismatches.get(row["id"], []):
            _display_xfer_mismatch(row, mismatch)
    _display_xfer_chains(query, answer)
    _display_xfer_pacp(query, answer)
    if not answer.rows:
        click.echo("No specific instructions: hand off en route at any altitude.")
    if not answer.matches_anywhere:
        click.echo(
            f"No row matches {query.target} anywhere in the SOP or LOA: check the spelling.",
            err=True,
        )
    names = " ".join(flow for flow in FLOW_ORDER if flow in chosen)
    click.echo(f"Flows: {names}")


def display_mea(result: MeaResult) -> None:
    """Display MEA analysis results."""
    click.echo()

    if result.max_mea is None:
        if result.missing:
            click.echo("No MEA found for this route.")
        else:
            click.echo("No airways found in route (or no MEA data available).")
        _echo_crossings_above(result)
    else:
        _echo_mea_verdict(result)
        _echo_crossings_above(result)
        if result.crossings_above:
            click.echo()
        _echo_mea_segments(result)

    _echo_mea_notes(result)


def _format_restriction(leg: ProcedureLeg) -> tuple[str, str]:
    """Format altitude and speed restrictions for display below a fix.

    Returns tuple of (altitude_str, speed_str) for separate display lines.
    """
    alt_str = str(leg.altitude) if leg.altitude and leg.altitude.altitude1 else ""
    speed_str = str(leg.speed) if leg.speed and leg.speed.speed else ""
    return alt_str, speed_str


def _get_unique_fixes(legs: list[ProcedureLeg]) -> list[ProcedureLeg]:
    """Get unique fixes from a leg list, keeping first occurrence."""
    seen = set()
    result = []
    for leg in legs:
        fix_id = leg.fix_identifier
        # Skip runway/airport references
        if fix_id.startswith("RW") or fix_id.startswith("K") and len(fix_id) == 4:
            continue
        if fix_id not in seen:
            seen.add(fix_id)
            result.append(leg)
    return result


def _route_signature(fixes: list[ProcedureLeg]) -> str:
    """Create a signature string for a route to detect identical routes.

    Combines fix names with their altitude and speed restrictions.
    """
    parts = []
    for leg in fixes:
        alt, spd = _format_restriction(leg)
        parts.append(f"{leg.fix_identifier}|{alt}|{spd}")
    return ";".join(parts)


def _format_runway_label(rwy_name: str) -> str:
    """Format CIFP runway name to readable label.

    CIFP uses special suffixes:
    - B = both (L and R)
    - A = all runways
    - L/C/R = standard left/center/right

    Examples:
        RW28B -> RWY 28s
        RW28L -> RWY 28L
        RW10 -> RWY 10
    """
    # Strip "RW" prefix
    rwy = rwy_name.removeprefix("RW")

    # Handle special CIFP suffixes
    if rwy.endswith("B"):
        # "Both" - 28B means 28L and 28R
        return f"RWY {rwy[:-1]}L/{rwy[:-1]}R"
    elif rwy.endswith("A"):
        # "All" runways with this heading
        return f"RWY {rwy[:-1]} (all)"

    return f"RWY {rwy}"


def _draw_horizontal_route(fixes: list[ProcedureLeg], indent: str = "  ") -> None:
    """Draw fixes horizontally with restrictions below.

    Layout:
      SCOLA--->TEXSS--->HLDMM--->CHIME--->KLOCK
      FL280-FL240       16000A   13000-12000
                        280K-    250K

    Each fix is only padded as much as needed for its restriction text.
    """
    if not fixes:
        return

    arrow = "--->"

    # Calculate per-fix column widths (just enough to fit fix name and restrictions)
    col_widths = []
    for leg in fixes:
        fix_name = leg.fix_identifier
        alt, spd = _format_restriction(leg)
        width = max(len(fix_name), len(alt), len(spd))
        col_widths.append(width)

    # Build the three lines: fixes, altitudes, speeds
    fix_line = indent
    alt_line = indent
    spd_line = indent

    for i, leg in enumerate(fixes):
        fix_name = leg.fix_identifier
        alt, spd = _format_restriction(leg)
        width = col_widths[i]

        if i > 0:
            fix_line += arrow
            alt_line += " " * len(arrow)
            spd_line += " " * len(arrow)

        fix_line += fix_name.ljust(width)
        alt_line += alt.ljust(width)
        spd_line += spd.ljust(width)

    click.echo(fix_line)
    # Only print restriction lines if there's content
    if alt_line.strip():
        click.echo(alt_line)
    if spd_line.strip():
        click.echo(spd_line)


def display_procedure_detail(proc: CifpProcedureDetail) -> None:
    """Display procedure as horizontal ASCII art diagram.

    Shows the procedure with:
    - Fix names in brackets laid out horizontally
    - Altitude restrictions on line below
    - Speed restrictions on line below that
    - Transitions shown as separate routes
    """
    click.echo()

    # Header
    proc_type_display = proc.procedure_type
    if proc.approach_type:
        proc_type_display = f"{proc.approach_type} APPROACH"
    if proc.runway:
        proc_type_display += f" RWY {proc.runway}"

    click.echo("=" * 70)
    click.echo(f"  {proc.airport} - {proc.identifier} ({proc_type_display})")
    click.echo("=" * 70)

    # Get common route fixes
    common_fixes = _get_unique_fixes(proc.common_legs)

    if proc.procedure_type == "STAR":
        _display_star_horizontal(proc, common_fixes)
    elif proc.procedure_type == "SID":
        _display_sid_horizontal(proc, common_fixes)
    else:  # APPROACH
        _display_approach_horizontal(proc, common_fixes)

    click.echo()


def _display_star_horizontal(
    proc: CifpProcedureDetail, common_fixes: list[ProcedureLeg]
) -> None:
    """Display STAR procedure horizontally."""

    common_fix_names = {f.fix_identifier for f in common_fixes}

    # Prepare transition data
    meaningful_transitions: dict[str, list[ProcedureLeg]] = {}
    for name, legs in proc.transitions.items():
        trans_fixes = _get_unique_fixes(legs)
        trans_only = [
            f for f in trans_fixes if f.fix_identifier not in common_fix_names
        ]
        # Skip if only fix is the transition name itself (redundant)
        if trans_only and not (
            len(trans_only) == 1 and trans_only[0].fix_identifier == name
        ):
            meaningful_transitions[name] = trans_only

    # Prepare runway transition data (grouped by identical routes)
    rwy_groups: dict[str, list[str]] = {}  # route_signature -> [rwy_names]
    rwy_fixes_map: dict[str, list[ProcedureLeg]] = {}  # route_signature -> fixes

    for rwy_name, legs in proc.runway_transitions.items():
        rwy_fixes = _get_unique_fixes(legs)
        rwy_only = [f for f in rwy_fixes if f.fix_identifier not in common_fix_names]
        if rwy_only:
            sig = _route_signature(rwy_only)
            if sig not in rwy_groups:
                rwy_groups[sig] = []
                rwy_fixes_map[sig] = rwy_only
            rwy_groups[sig].append(rwy_name)

    # If single transition + single runway group, show everything as one continuous route
    if len(meaningful_transitions) == 1 and len(rwy_groups) == 1:
        _trans_name, trans_fixes = next(iter(meaningful_transitions.items()))

        # Build fully merged route: transition -> common -> runway
        continuous_route: list[ProcedureLeg] = list(trans_fixes)

        for fix in common_fixes:
            if (
                not continuous_route
                or fix.fix_identifier != continuous_route[-1].fix_identifier
            ):
                continuous_route.append(fix)

        rwy_fixes = next(iter(rwy_fixes_map.values()))
        for fix in rwy_fixes:
            if (
                not continuous_route
                or fix.fix_identifier != continuous_route[-1].fix_identifier
            ):
                continuous_route.append(fix)

        rwy_names = next(iter(rwy_groups.values()))
        rwy_labels = [_format_runway_label(n) for n in sorted(rwy_names)]
        combined_rwy = rwy_labels[0]
        for label in rwy_labels[1:]:
            rwy_num = label.replace("RWY ", "")
            combined_rwy += f"/{rwy_num}"

        click.echo()
        click.echo(f"  {combined_rwy}:")
        click.echo()
        _draw_horizontal_route(continuous_route, "    ")
        return

    # Entry transitions (show separately if multiple)
    if meaningful_transitions:
        click.echo()
        click.secho("  TRANSITIONS:", fg="green", bold=True)
        for name, trans_only in sorted(meaningful_transitions.items()):
            click.echo()
            click.echo(f"  {name}:")
            _draw_horizontal_route(trans_only, "    ")

    # Merge common route + runway transition when there's only one runway group
    if len(rwy_groups) == 1:
        # Build merged route: common -> runway
        merged_route: list[ProcedureLeg] = list(common_fixes)

        # Add runway transition (skip duplicate first fix)
        rwy_fixes = next(iter(rwy_fixes_map.values()))
        for fix in rwy_fixes:
            if (
                not merged_route
                or fix.fix_identifier != merged_route[-1].fix_identifier
            ):
                merged_route.append(fix)

        # Get runway label
        rwy_names = next(iter(rwy_groups.values()))
        rwy_labels = [_format_runway_label(n) for n in sorted(rwy_names)]
        combined_rwy = rwy_labels[0]
        for label in rwy_labels[1:]:
            rwy_num = label.replace("RWY ", "")
            combined_rwy += f"/{rwy_num}"

        # Add header if there were transitions shown above
        if meaningful_transitions:
            click.echo()
            click.secho("  COMMON ROUTE:", fg="yellow", bold=True)

        click.echo()
        click.echo(f"  {combined_rwy}:")
        click.echo()
        _draw_horizontal_route(merged_route, "    ")
    else:
        # Multiple runway transitions - show common route and transitions separately
        if common_fixes:
            click.echo()
            click.secho("  COMMON ROUTE:", fg="yellow", bold=True)
            click.echo()
            _draw_horizontal_route(common_fixes, "    ")

        if rwy_groups:
            click.echo()
            click.secho("  RUNWAY TRANSITIONS:", fg="cyan", bold=True)

            for sig, rwy_names in sorted(rwy_groups.items(), key=lambda x: x[1][0]):
                rwy_labels = [_format_runway_label(n) for n in sorted(rwy_names)]
                if not rwy_labels:
                    continue
                combined_label = rwy_labels[0]
                for label in rwy_labels[1:]:
                    rwy_num = label.replace("RWY ", "")
                    combined_label += f"/{rwy_num}"
                click.echo()
                click.echo(f"  {combined_label}:")
                _draw_horizontal_route(rwy_fixes_map[sig], "    ")


def _display_sid_horizontal(
    proc: CifpProcedureDetail, common_fixes: list[ProcedureLeg]
) -> None:
    """Display SID procedure horizontally."""

    common_fix_names = {f.fix_identifier for f in common_fixes}

    # Prepare runway transition data (grouped by identical routes)
    rwy_groups: dict[str, list[str]] = {}
    rwy_fixes_map: dict[str, list[ProcedureLeg]] = {}

    for rwy_name, legs in proc.runway_transitions.items():
        rwy_fixes = _get_unique_fixes(legs)
        rwy_only = [f for f in rwy_fixes if f.fix_identifier not in common_fix_names]
        if rwy_only:
            sig = _route_signature(rwy_only)
            if sig not in rwy_groups:
                rwy_groups[sig] = []
                rwy_fixes_map[sig] = rwy_only
            rwy_groups[sig].append(rwy_name)

    # Prepare exit transition data
    meaningful_transitions: dict[str, list[ProcedureLeg]] = {}
    for name, legs in proc.transitions.items():
        trans_fixes = _get_unique_fixes(legs)
        trans_only = [
            f for f in trans_fixes if f.fix_identifier not in common_fix_names
        ]
        if trans_only:
            meaningful_transitions[name] = trans_only

    # Check if we can display as a single continuous route:
    # - Exactly one runway transition group
    # - At most one exit transition (or none)
    can_merge = len(rwy_groups) == 1 and len(meaningful_transitions) <= 1

    if can_merge:
        # Build single continuous route: runway -> common -> exit
        continuous_route: list[ProcedureLeg] = []

        # Add runway transition
        rwy_fixes = next(iter(rwy_fixes_map.values()))
        continuous_route.extend(rwy_fixes)

        # Add common route (skip if first fix duplicates last of previous)
        for fix in common_fixes:
            if (
                not continuous_route
                or fix.fix_identifier != continuous_route[-1].fix_identifier
            ):
                continuous_route.append(fix)

        # Add exit transition (if any), skip duplicate first fix
        exit_name = ""
        if meaningful_transitions:
            exit_name, exit_fixes = next(iter(meaningful_transitions.items()))
            for fix in exit_fixes:
                if (
                    not continuous_route
                    or fix.fix_identifier != continuous_route[-1].fix_identifier
                ):
                    continuous_route.append(fix)

        # Get runway label
        rwy_names = next(iter(rwy_groups.values()))
        rwy_labels = [_format_runway_label(n) for n in sorted(rwy_names)]
        combined_rwy = rwy_labels[0]
        for label in rwy_labels[1:]:
            rwy_num = label.replace("RWY ", "")
            combined_rwy += f"/{rwy_num}"

        # Display as single route
        label = combined_rwy
        if exit_name:
            label += f" -> {exit_name}"
        click.echo()
        click.echo(f"  {label}:")
        click.echo()
        _draw_horizontal_route(continuous_route, "    ")
        return

    # Otherwise, display sections separately

    # Runway transitions
    if rwy_groups:
        click.echo()
        click.secho("  RUNWAY TRANSITIONS:", fg="cyan", bold=True)

        for sig, rwy_names in sorted(rwy_groups.items(), key=lambda x: x[1][0]):
            rwy_labels = [_format_runway_label(n) for n in sorted(rwy_names)]
            if not rwy_labels:
                continue
            combined_label = rwy_labels[0]
            for label in rwy_labels[1:]:
                rwy_num = label.replace("RWY ", "")
                combined_label += f"/{rwy_num}"
            click.echo()
            click.echo(f"  {combined_label}:")
            _draw_horizontal_route(rwy_fixes_map[sig], "    ")

    # Common route
    if common_fixes:
        click.echo()
        click.secho("  COMMON ROUTE:", fg="yellow", bold=True)
        click.echo()
        _draw_horizontal_route(common_fixes, "    ")

    # Exit transitions
    if meaningful_transitions:
        click.echo()
        click.secho("  EXIT TRANSITIONS:", fg="green", bold=True)

        for name, trans_only in sorted(meaningful_transitions.items()):
            click.echo()
            click.echo(f"  {name}:")
            _draw_horizontal_route(trans_only, "    ")


def _display_approach_horizontal(
    proc: CifpProcedureDetail, common_fixes: list[ProcedureLeg]
) -> None:
    """Display approach procedure horizontally."""

    common_fix_names = {f.fix_identifier for f in common_fixes}

    # Transitions
    if proc.transitions:
        click.echo()
        click.secho("  TRANSITIONS:", fg="green", bold=True)

        for name, legs in sorted(proc.transitions.items()):
            trans_fixes = _get_unique_fixes(legs)
            # Filter out common route fixes
            trans_only = [
                f for f in trans_fixes if f.fix_identifier not in common_fix_names
            ]
            if trans_only:
                click.echo()
                click.echo(f"  {name}:")
                _draw_horizontal_route(trans_only, "    ")

    # Final approach
    if common_fixes:
        click.echo()
        click.secho("  FINAL APPROACH:", fg="yellow", bold=True)
        click.echo()
        _draw_horizontal_route(common_fixes, "    ")


def display_fix_uses(result: FixUsesResult) -> None:
    """Display all procedures that use a given fix."""
    if not result.procedures:
        click.echo(f"\nNo procedures found containing '{result.fix}'.")
        return

    click.echo()
    click.echo(f"FIX {result.fix} - found on {len(result.procedures)} procedure(s)")
    click.echo()

    # Group by airport
    airports: dict[str, list] = {}
    for proc in result.procedures:
        if proc.airport not in airports:
            airports[proc.airport] = []
        airports[proc.airport].append(proc)

    type_colors = {"STAR": "cyan", "SID": "green", "APPROACH": "yellow"}

    for airport, procs in airports.items():
        click.secho(f"  {airport}:", bold=True)
        for proc in procs:
            color = type_colors.get(proc.procedure_type, "white")
            label = f"{proc.procedure_type:<8}"

            # Build procedure name
            if proc.procedure_type == "APPROACH":
                name = f"{proc.approach_type}"
                if proc.runway:
                    name += f" RWY {proc.runway}"
                name += f" ({proc.procedure_id})"
            else:
                name = proc.procedure_id

            click.echo("    ", nl=False)
            click.secho(label, fg=color, nl=False)
            click.echo(f" {name}")
        click.echo()
