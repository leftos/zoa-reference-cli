"""Interactive mode handlers and main loop."""

import sys
import time
import webbrowser
from collections.abc import Callable

import click

from .autocomplete import ChartListCache, ZoaCompleter
from .browser import BrowserSession
from .cli_utils import (
    InteractiveContext,
    ParsedArgs,
    parse_interactive_args,
    print_interactive_help,
    print_command_help,
)
from .config import AIRSPACE_URL, TDLS_URL, STRIPS_URL
from .commands import (
    do_icao_lookup,
    do_navaid_lookup,
    do_airway_lookup,
    do_descent_calc,
    do_fix_descent,
    do_mea_lookup,
    do_metar_lookup,
    do_route_lookup,
    do_atis_lookup,
    do_chart_lookup,
    do_charts_browse,
    do_list_charts,
    handle_sop_command,
    do_position_lookup,
    do_scratchpad_lookup,
    do_approaches_lookup,
    do_setbrowser,
    do_sethotkey,
    do_clear_hotkey,
    do_cifp_lookup,
    do_uses_lookup,
    do_vatsim_radar,
    do_xfer_lookup,
    do_flow,
)
from .descent import is_fix_identifier
from .icao import CodesPage
from .nct_routes import XferQuery
from .input import (
    create_prompt_session,
    enable_nested_event_loops,
    prompt_with_history,
    NoDuplicatesFileHistory,
    HISTORY_FILE,
)


def _refuse_unknown_options(parsed: ParsedArgs) -> bool:
    """Print an error for each option the command doesn't know, telling whether there was one."""
    for word in parsed.unknown:
        click.echo(f"Unknown option '{word}'.", err=True)
    return bool(parsed.unknown)


def _parse_number(option: str, value: str) -> int | None:
    """Read an option's whole number, or print an error and return None."""
    try:
        return int(value)
    except ValueError:
        click.echo(f"Invalid value for {option}: '{value}' isn't a number.", err=True)
        return None


def _handle_list_interactive(args: str) -> None:
    """Handle 'list <airport> [chart_type] [search_term]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        # Import here to avoid circular import
        from .cli import main

        print_command_help("list", main)
        return

    airport = parsed.positional[0]
    chart_type = parsed.positional[1] if len(parsed.positional) > 1 else None
    search_term = parsed.positional[2] if len(parsed.positional) > 2 else None
    do_list_charts(airport, chart_type, search_term)


def _handle_charts_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'charts <query>' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("charts", main)
        return
    query_str = " ".join(parsed.positional)

    # Get or create visible browser session for charts browsing
    visible_session = ctx.get_or_create_visible_session()
    do_charts_browse(query_str, visible_session=visible_session)


def _handle_route_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'route <departure> <arrival> [options]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={
            "all": ("-a", "--all"),
            "flights": ("-f", "--flights"),
            "browser": ("--browser",),
        },
        option_defs={"top": ("-n", "--top")},
    )

    if parsed.show_help or len(parsed.positional) < 2:
        from .cli import main

        print_command_help("route", main)
        return

    try:
        top_n = int(parsed.options.get("top", 5))
    except ValueError:
        top_n = 5

    do_route_lookup(
        parsed.positional[0],
        parsed.positional[1],
        browser=parsed.flags.get("browser", False),
        show_all=parsed.flags.get("all", False),
        show_flights=parsed.flags.get("flights", False),
        top_n=top_n,
        headless_session=ctx.headless_session,
    )


def _handle_metar_interactive(args: str) -> None:
    """Handle 'metar <station...>' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("metar", main)
        return

    do_metar_lookup(parsed.positional)


def _handle_atis_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'atis [airport|all|-a]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"all": ("-a", "--all")},
    )

    if parsed.show_help:
        from .cli import main

        print_command_help("atis", main)
        return

    # "atis all" or "atis -a" means show all
    show_all = parsed.flags.get("all", False)
    if parsed.positional and parsed.positional[0].upper() == "ALL":
        show_all = True
        parsed.positional.pop(0)

    airport = parsed.positional[0] if parsed.positional else None

    do_atis_lookup(
        airport,
        show_all=show_all,
        headless_session=ctx.headless_session,
    )


def _handle_airline_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'airline <query> [--browser] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"browser": ("--browser",), "no_cache": ("--no-cache",)},
    )
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("airline", main)
        return

    do_icao_lookup(
        "airline",
        " ".join(parsed.positional),
        browser=parsed.flags.get("browser", False),
        no_cache=parsed.flags.get("no_cache", False),
        codes_page=ctx.codes_page,
        headless_session=ctx.headless_session,
    )


def _handle_airport_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'airport <query> [--browser] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"browser": ("--browser",), "no_cache": ("--no-cache",)},
    )
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("airport", main)
        return

    do_icao_lookup(
        "airport",
        " ".join(parsed.positional),
        browser=parsed.flags.get("browser", False),
        no_cache=parsed.flags.get("no_cache", False),
        codes_page=ctx.codes_page,
        headless_session=ctx.headless_session,
    )


def _handle_aircraft_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'aircraft <query> [--browser] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"browser": ("--browser",), "no_cache": ("--no-cache",)},
    )
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("aircraft", main)
        return

    do_icao_lookup(
        "aircraft",
        " ".join(parsed.positional),
        browser=parsed.flags.get("browser", False),
        no_cache=parsed.flags.get("no_cache", False),
        codes_page=ctx.codes_page,
        headless_session=ctx.headless_session,
    )


def _handle_chart_interactive(query: str, ctx: InteractiveContext) -> None:
    """Handle implicit chart lookup in interactive mode.

    Supports flags: -r (rotate 90), --rotate 90/180/270, --no-rotate, --link/-l
    """
    parsed = parse_interactive_args(
        query,
        flag_defs={
            "rotate_flag": ("-r",),
            "no_rotate": ("--no-rotate",),
            "link_only": ("--link", "-l"),
        },
        option_defs={"rotate": ("--rotate",)},
    )

    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("chart", main)
        return

    # Determine rotation
    if parsed.options.get("rotate"):
        rotation = _parse_number("--rotate", parsed.options["rotate"])
        if rotation is None:
            return
    elif parsed.flags.get("rotate_flag"):
        rotation = 90
    elif parsed.flags.get("no_rotate"):
        rotation = 0
    else:
        rotation = None  # Auto-detect

    link_only = parsed.flags.get("link_only", False)

    # Get session if in playwright mode (not needed if link_only)
    visible_session = (
        ctx.get_or_create_visible_session()
        if ctx.use_playwright and not link_only
        else None
    )

    do_chart_lookup(
        " ".join(parsed.positional),
        link_only=link_only,
        rotation=rotation,
        visible_session=visible_session,
    )


def _handle_sop_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'sop <query> [--list] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"list": ("--list",), "no_cache": ("--no-cache",)},
    )

    if parsed.show_help:
        from .cli import main

        print_command_help("sop", main)
        return

    # Convert positional args to tuple for handle_sop_command
    # This preserves the ability to handle quoted strings from the original input
    query_tuple = tuple(parsed.positional)

    handle_sop_command(
        query_tuple,
        list_procs=parsed.flags.get("list", False),
        no_cache=parsed.flags.get("no_cache", False),
        headless_session=ctx.headless_session,
    )


def _handle_vr_interactive(args: str) -> None:
    """Handle 'vr' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        option_defs={"zoom": ("-z", "--zoom")},
    )
    if parsed.show_help:
        from .cli import main

        print_command_help("vr", main)
        return
    airports = parsed.positional if parsed.positional else None
    zoom = None
    if parsed.options.get("zoom"):
        zoom = _parse_number("--zoom", parsed.options["zoom"])
        if zoom is None:
            return
    do_vatsim_radar(airports, zoom)


def _handle_vis_interactive(args: str) -> None:
    """Handle 'vis' command in interactive mode."""
    webbrowser.open(AIRSPACE_URL)
    click.echo("Opened airspace visualizer")


def _handle_tdls_interactive(args: str) -> None:
    """Handle 'tdls' command in interactive mode."""
    facility = args.strip()
    if facility:
        url = f"{TDLS_URL}{facility.upper()}"
        webbrowser.open(url)
        click.echo(f"Opened TDLS for {facility.upper()}")
    else:
        webbrowser.open(TDLS_URL)
        click.echo("Opened TDLS")


def _handle_strips_interactive(args: str) -> None:
    """Handle 'strips' command in interactive mode."""
    facility = args.strip()
    if facility:
        url = f"{STRIPS_URL}{facility.upper()}"
        webbrowser.open(url)
        click.echo(f"Opened flight strips for {facility.upper()}")
    else:
        webbrowser.open(STRIPS_URL)
        click.echo("Opened flight strips")


def _handle_position_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'position <query> [--browser] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"browser": ("--browser",), "no_cache": ("--no-cache",)},
    )
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("position", main)
        return

    do_position_lookup(
        " ".join(parsed.positional),
        browser=parsed.flags.get("browser", False),
        no_cache=parsed.flags.get("no_cache", False),
        headless_session=ctx.headless_session,
    )


def _handle_scratchpad_interactive(args: str, ctx: InteractiveContext) -> None:
    """Handle 'scratchpad [facility] [--list] [--no-cache]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"list": ("--list",), "no_cache": ("--no-cache",)},
    )

    if parsed.show_help:
        from .cli import main

        print_command_help("scratchpad", main)
        return

    facility = parsed.positional[0] if parsed.positional else None

    do_scratchpad_lookup(
        facility,
        list_facs=parsed.flags.get("list", False),
        no_cache=parsed.flags.get("no_cache", False),
        headless_session=ctx.headless_session,
    )


def _handle_navaid_interactive(args: str) -> None:
    """Handle 'navaid <query>' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("navaid", main)
        return

    do_navaid_lookup(" ".join(parsed.positional))


def _handle_airway_interactive(args: str) -> None:
    """Handle 'airway <id> [highlight...]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("airway", main)
        return

    airway_id = parsed.positional[0]
    highlights = parsed.positional[1:] if len(parsed.positional) > 1 else None
    do_airway_lookup(airway_id, highlights)


def _handle_descent_interactive(args: str) -> None:
    """Handle 'descent <current_alt> <target_or_distance>' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or len(parsed.positional) < 2:
        from .cli import main

        print_command_help("descent", main)
        return

    first_arg = parsed.positional[0]
    second_arg = parsed.positional[1]

    # If both arguments are fix/airport/navaid identifiers, use fix-to-fix mode
    if is_fix_identifier(first_arg) and is_fix_identifier(second_arg):
        do_fix_descent(first_arg, second_arg)
    else:
        do_descent_calc(first_arg, second_arg)


def _handle_approaches_interactive(args: str) -> None:
    """Handle 'approaches <airport> <star_or_fix> [runways...]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or len(parsed.positional) < 2:
        from .cli import main

        print_command_help("approaches", main)
        return

    # Remaining positional args after airport and star_or_fix are runway filters
    runways = parsed.positional[2:] if len(parsed.positional) > 2 else None
    do_approaches_lookup(parsed.positional[0], parsed.positional[1], runways)


def _handle_mea_interactive(args: str) -> None:
    """Handle 'mea <route> [-a <altitude>]' command in interactive mode."""
    parsed = parse_interactive_args(
        args,
        option_defs={"altitude": ("-a", "--altitude")},
    )
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("mea", main)
        return

    route = " ".join(parsed.positional)

    # Parse altitude if provided
    altitude = None
    if parsed.options.get("altitude"):
        try:
            altitude = int(parsed.options["altitude"])
        except ValueError:
            pass

    do_mea_lookup(route, altitude)


def _handle_xfer_interactive(args: str) -> None:
    """Handle 'xfer <sector> <target> [class] [-f <flows>] [-e] [--pacp]' in interactive mode."""
    parsed = parse_interactive_args(
        args,
        flag_defs={"entry": ("-e", "--entry"), "pacp": ("--pacp",)},
        option_defs={"flow": ("-f", "--flow")},
    )
    if not parsed.show_help and _refuse_unknown_options(parsed):
        return
    if parsed.show_help or not 2 <= len(parsed.positional) <= 3:
        from .cli import main

        print_command_help("xfer", main)
        return

    sector, target, *aircraft = parsed.positional
    query = XferQuery(
        sector,
        target,
        aircraft[0] if aircraft else "",
        parsed.flags.get("entry", False),
        parsed.flags.get("pacp", False),
    )
    do_xfer_lookup(query, ",".join(parsed.option_values.get("flow", [])))


def _handle_flow_interactive(args: str) -> None:
    """Handle 'flow [flows...]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help:
        from .cli import main

        print_command_help("flow", main)
        return
    if _refuse_unknown_options(parsed):
        return

    do_flow(" ".join(parsed.positional))


def _handle_setbrowser_interactive(args: str) -> None:
    """Handle 'setbrowser [browser]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help:
        from .cli import main

        print_command_help("setbrowser", main)
        return

    browser = parsed.positional[0] if parsed.positional else None
    do_setbrowser(browser)


def _handle_sethotkey_interactive(
    args: str, ctx: InteractiveContext | None = None
) -> None:
    """Handle 'sethotkey [clear]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help:
        from .cli import main

        print_command_help("sethotkey", main)
        return

    if parsed.positional and parsed.positional[0].lower() in ("clear", "none", "off"):
        do_clear_hotkey(ctx)
        return

    do_sethotkey(ctx)


def _handle_cifp_interactive(args: str) -> None:
    """Handle 'cifp <airport> <procedure>' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or len(parsed.positional) < 2:
        from .cli import main

        print_command_help("cifp", main)
        return

    airport = parsed.positional[0]
    procedure = " ".join(parsed.positional[1:])
    do_cifp_lookup(airport, procedure)


def _handle_uses_interactive(args: str) -> None:
    """Handle 'uses <fix> [airport] [type]' command in interactive mode."""
    parsed = parse_interactive_args(args)
    if parsed.show_help or not parsed.positional:
        from .cli import main

        print_command_help("uses", main)
        return

    from .cifp import parse_uses_filters

    airport_filter, type_filter = parse_uses_filters(parsed.positional[1:])
    do_uses_lookup(
        parsed.positional[0], airport_filter=airport_filter, type_filter=type_filter
    )


# Command registry: maps command prefix to (handler, prefix_length, needs_context)
# needs_context indicates whether the handler requires InteractiveContext
INTERACTIVE_COMMANDS: dict[str, tuple] = {
    "list ": (_handle_list_interactive, 5, False),
    "charts ": (_handle_charts_interactive, 7, True),
    "route ": (_handle_route_interactive, 6, True),
    "metar ": (_handle_metar_interactive, 6, False),
    "atis": (_handle_atis_interactive, 4, True),
    "sop ": (_handle_sop_interactive, 4, True),
    "proc ": (_handle_sop_interactive, 5, True),
    "airline ": (_handle_airline_interactive, 8, True),
    "al ": (_handle_airline_interactive, 3, True),
    "airport ": (_handle_airport_interactive, 8, True),
    "ap ": (_handle_airport_interactive, 3, True),
    "aircraft ": (_handle_aircraft_interactive, 9, True),
    "ac ": (_handle_aircraft_interactive, 3, True),
    "navaid ": (_handle_navaid_interactive, 7, False),
    "airway ": (_handle_airway_interactive, 7, False),
    "aw ": (_handle_airway_interactive, 3, False),
    "descent ": (_handle_descent_interactive, 8, False),
    "des ": (_handle_descent_interactive, 4, False),
    "approaches ": (_handle_approaches_interactive, 11, False),
    "apps ": (_handle_approaches_interactive, 5, False),
    "mea ": (_handle_mea_interactive, 4, False),
    "xfer ": (_handle_xfer_interactive, 5, False),
    "flow ": (_handle_flow_interactive, 5, False),
    "cifp ": (_handle_cifp_interactive, 5, False),
    "uses ": (_handle_uses_interactive, 5, False),
    "position ": (_handle_position_interactive, 9, True),
    "pos ": (_handle_position_interactive, 4, True),
    "scratchpad ": (_handle_scratchpad_interactive, 11, True),
    "scratch ": (_handle_scratchpad_interactive, 8, True),
    "vr": (_handle_vr_interactive, 2, False),
    "vis": (_handle_vis_interactive, 3, False),
    "tdls": (_handle_tdls_interactive, 4, False),
    "strips": (_handle_strips_interactive, 6, False),
    "setbrowser": (_handle_setbrowser_interactive, 10, False),
    "sethotkey": (_handle_sethotkey_interactive, 9, True),
}


def _airport_sop_args(query: str) -> str | None:
    """Rewrite 'OAK sop 2-2' as the sop handler's 'OAK 2-2', or return None for another query."""
    parts = query.split(None, 2)
    if len(parts) < 2 or parts[1].lower() not in ("sop", "proc"):
        return None
    return " ".join([parts[0], *parts[2:]])


def match_command(query: str) -> tuple[Callable[..., None], str, bool] | None:
    """Find the registered command a query starts with, with or without 'zoa' before it.

    A prefix ending in a space also matches its word typed alone. In 'zoa sop 2-2' the
    'zoa' is the facility, so that query matches no command.

    Args:
        query: What the user typed, without surrounding whitespace.

    Returns:
        The handler, its arguments and whether it needs the context, or None when no
        command matches.
    """
    first_word, _, rest = query.partition(" ")
    if first_word.lower() == "zoa" and _airport_sop_args(query) is None:
        query = rest.lstrip()
    lower_query = query.lower()
    for prefix, (handler, prefix_len, needs_ctx) in INTERACTIVE_COMMANDS.items():
        is_bare_word = prefix.endswith(" ") and lower_query == prefix[:-1]
        if is_bare_word or lower_query.startswith(prefix):
            return handler, query[prefix_len:], needs_ctx
    return None


class StartupStep:
    """Prints one startup progress line: the label, then the outcome and time taken.

    The label prints on entry and the outcome on exit, so a slow step shows
    what it is waiting on. The body may set ``outcome`` to replace "done";
    an exception prints "failed" and propagates.
    """

    def __init__(self, label: str):
        self.label = label
        self.outcome = "done"
        self._start = 0.0

    def __enter__(self) -> "StartupStep":
        click.echo(f"  {self.label}... ", nl=False)
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        elapsed = time.perf_counter() - self._start
        if exc_type is not None:
            self.outcome = "failed"
        click.echo(f"{self.outcome} ({elapsed:.1f}s)")
        return False


def _restore_saved_hotkey(ctx: InteractiveContext) -> None:
    """Re-register the saved global hotkey, if any (Windows only)."""
    if sys.platform != "win32":
        return

    from .hotkey import HotkeyManager, format_hotkey, load_hotkey_preference

    saved = load_hotkey_preference()
    if not saved:
        return

    modifiers, vk_code = saved
    with StartupStep(f"Restoring hotkey {format_hotkey(modifiers, vk_code)}") as step:
        manager = HotkeyManager()
        if manager.register(modifiers, vk_code):
            ctx.hotkey_manager = manager
        else:
            step.outcome = "could not register"


def _start_interactive(use_playwright: bool):
    """Load everything interactive mode needs, printing a progress line per step.

    Returns:
        The interactive context and the prompt session.
    """
    enable_nested_event_loops()
    click.echo("Starting up...")

    with StartupStep("Prefetching chart lists") as step:
        chart_cache = ChartListCache()
        chart_cache.prefetch_airports()  # Uses major airports + user's top 10
        step.outcome = "running in background"

    with StartupStep("Launching headless browser"):
        headless_session = BrowserSession(headless=True)
        headless_session.start()

    with StartupStep("Loading ICAO codes page") as step:
        codes_page = CodesPage(headless_session)
        if not codes_page.ensure_ready():
            step.outcome = "unavailable, will retry on first lookup"

    visible_session = None
    if use_playwright:
        with StartupStep("Launching visible browser"):
            visible_session = headless_session.create_child_session(headless=False)

    ctx = InteractiveContext(
        headless_session=headless_session,
        codes_page=codes_page,
        use_playwright=use_playwright,
        visible_session=visible_session,
    )

    _restore_saved_hotkey(ctx)

    with StartupStep("Loading command history"):
        # Shared history for both auto-suggest and the completion menu
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        history = NoDuplicatesFileHistory(str(HISTORY_FILE))
        completer = ZoaCompleter(chart_cache=chart_cache, history=history)
        prompt_session = create_prompt_session(completer=completer, history=history)

    return ctx, prompt_session


def interactive_mode(use_playwright: bool = False):
    """Run in interactive mode for continuous lookups.

    Args:
        use_playwright: If True, use Playwright browser with tab management.
                       If False (default), use system browser via webbrowser.open().
    """
    # Import here to avoid circular import at module level
    from .cli import main

    click.echo("ZOA Reference CLI - Interactive Mode")
    if use_playwright:
        click.echo("(Using Playwright browser with tab management)")

    startup_start = time.perf_counter()
    ctx, prompt_session = _start_interactive(use_playwright)
    click.echo(f"Ready in {time.perf_counter() - startup_start:.1f}s")
    click.echo()

    click.echo("=" * 50)
    print_interactive_help()
    click.echo("=" * 50)
    click.echo()

    ctrl_c_exit = False
    try:
        while True:
            try:
                query = prompt_with_history(prompt_session)
            except KeyboardInterrupt:
                query = None
            if query is None:
                click.echo("\nGoodbye!")
                ctrl_c_exit = True
                break

            query = query.strip()
            if not query:
                continue

            lower_query = query.lower()

            if lower_query in ("quit", "exit", "q"):
                click.echo("Goodbye!")
                break

            if lower_query == "help":
                print_interactive_help()
                click.echo()
                continue

            if lower_query.startswith("help "):
                cmd_name = query[5:].strip()
                if cmd_name:
                    if not print_command_help(cmd_name, main):
                        click.echo(f"Unknown command: {cmd_name}")
                        click.echo(
                            "Available commands: chart, charts, list, route, atis, sop, proc, airline (al), airport (ap), aircraft (ac)"
                        )
                else:
                    print_interactive_help()
                click.echo()
                continue

            # Check command registry
            matched = match_command(query)
            if matched is not None:
                handler, args, needs_ctx = matched
                if needs_ctx:
                    handler(args, ctx)
                else:
                    handler(args)
                click.echo()
                continue

            # Handle explicit "chart" command prefix (alias for implicit chart lookup)
            if lower_query.startswith("chart "):
                query = query[6:].strip()
                if not query:
                    click.echo(
                        "Usage: chart <airport> <chart>  (e.g., chart OAK CNDEL5)"
                    )
                    click.echo()
                    continue
                # Fall through to chart lookup below

            # Check for "AIRPORT sop/proc" pattern before chart fallback
            sop_args = _airport_sop_args(query)
            if sop_args is not None:
                _handle_sop_interactive(sop_args, ctx)
                click.echo()
                continue

            # Treat as chart lookup (default command)
            _handle_chart_interactive(query, ctx)
            click.echo()

    finally:
        # Clean up hotkey manager before browser sessions
        if ctx.hotkey_manager is not None:
            ctx.hotkey_manager.cleanup()

        ctx.codes_page.close()
        # Stop child session first (visible browser), then parent (headless)
        # Parent owns the Playwright instance, so it must be stopped last
        if ctx.visible_session is not None:
            ctx.visible_session.stop()
        ctx.headless_session.stop()

        # Suppress asyncio "Task exception was never retrieved" on Ctrl+C exit
        if ctrl_c_exit:
            import os

            sys.stderr = open(os.devnull, "w")
