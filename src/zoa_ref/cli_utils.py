"""CLI utility functions, constants, and data classes."""

import csv
import io
import os
import shlex
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

import click

if sys.platform == "win32":
    import msvcrt

from .browser import BrowserSession
from .icao import CodesPage


# Browser process names mapped to their command names
BROWSERS = {
    "chrome.exe": "chrome",
    "msedge.exe": "msedge",
    "firefox.exe": "firefox",
    "brave.exe": "brave",
    "opera.exe": "opera",
}

# Valid browser choices for setbrowser command
VALID_BROWSERS = ["chrome", "msedge", "firefox", "brave", "opera"]


def _get_descendant_pids() -> set[int]:
    """Get all PIDs that are descendants of the current process.

    Uses wmic to build a parent->children map, then traverses from current PID.
    Returns empty set on any error (fail open - better to detect browser than not).
    """
    try:
        result = subprocess.run(
            ["wmic", "process", "get", "ProcessId,ParentProcessId", "/FORMAT:CSV"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return set()

        # Build parent -> children map
        parent_to_children: dict[int, list[int]] = {}
        reader = csv.DictReader(io.StringIO(result.stdout))
        for row in reader:
            try:
                pid = int(row.get("ProcessId", 0))
                ppid = int(row.get("ParentProcessId", 0))
                if ppid not in parent_to_children:
                    parent_to_children[ppid] = []
                parent_to_children[ppid].append(pid)
            except (ValueError, TypeError):
                continue

        # BFS from current PID to find all descendants
        current_pid = os.getpid()
        descendants: set[int] = set()
        queue = parent_to_children.get(current_pid, [])
        while queue:
            pid = queue.pop(0)
            if pid not in descendants:
                descendants.add(pid)
                queue.extend(parent_to_children.get(pid, []))

        return descendants
    except Exception:
        return set()


def get_browser_preference() -> str | None:
    """Get the user's preferred browser from config file.

    Returns:
        Browser command name (e.g., "firefox") or None if not set.
    """
    from .config import BROWSER_PREF_FILE

    try:
        if BROWSER_PREF_FILE.exists():
            browser = BROWSER_PREF_FILE.read_text().strip()
            if browser in VALID_BROWSERS:
                return browser
    except Exception:
        pass
    return None


def set_browser_preference(browser: str) -> bool:
    """Set the user's preferred browser.

    Args:
        browser: Browser command name (e.g., "firefox", "chrome")

    Returns:
        True if preference was saved successfully.
    """
    from .config import BROWSER_PREF_FILE

    if browser.lower() not in VALID_BROWSERS:
        return False

    try:
        # Ensure parent directory exists
        BROWSER_PREF_FILE.parent.mkdir(parents=True, exist_ok=True)
        BROWSER_PREF_FILE.write_text(browser.lower())
        return True
    except Exception:
        return False


def clear_browser_preference() -> bool:
    """Clear the user's browser preference (revert to auto-detect).

    Returns:
        True if preference was cleared successfully.
    """
    from .config import BROWSER_PREF_FILE

    try:
        if BROWSER_PREF_FILE.exists():
            BROWSER_PREF_FILE.unlink()
        return True
    except Exception:
        return False


# Interactive mode command help lines (ordered like website nav bar)
INTERACTIVE_HELP_COMMANDS = [
    "Weather:",
    "  metar <station...>        - Fetch METAR (e.g., metar SFO OAK)",
    "  atis <airport>            - Look up ATIS (e.g., atis SFO)",
    "Routes:",
    "  route <dep> <arr>         - Look up routes (e.g., route SFO LAX)",
    "Charts:",
    "  <airport> <chart>         - Look up a chart (e.g., OAK CNDEL5)",
    "  chart <query>             - Same as above (explicit)",
    "  charts <query>            - Browse charts in browser",
    "  list <airport> [type] [search] - List/search charts for an airport",
    "Approaches:",
    "  approaches|apps <apt> <star_or_fix> [rwy...] - Find approaches for a STAR/fix",
    "ICAO Codes:",
    "  airline|al <query>        - Look up airline codes (e.g., al UAL)",
    "  airport|ap <query>        - Look up airport codes (e.g., ap KSFO)",
    "  aircraft|ac <query>       - Look up aircraft types (e.g., ac B738)",
    "Navaids & Airways:",
    "  navaid <query>            - Look up navaid (e.g., navaid FMG)",
    "  airway|aw <id> [fix...]   - Look up airway fixes (e.g., aw V23 SAC)",
    "Positions:",
    "  position|pos <query>      - Look up ATC positions (e.g., pos NCT)",
    "Procedures:",
    "  sop|proc <query>          - Look up SOP/procedure (e.g., sop OAK)",
    "  cifp <apt> <procedure>    - Show procedure waypoints/restrictions",
    "  uses <fix> [apt] [type]   - Find procedures using a fix (e.g., uses MYJAW)",
    "Scratchpads:",
    "  scratchpad|scratch <fac>  - Look up scratchpads (e.g., scratch OAK)",
    "External Tools:",
    "  vis                       - Open ZOA airspace visualizer",
    "  vr [airport...]           - Open VATSIM Radar (e.g., vr SFO)",
    "  tdls [facility]           - Open TDLS (Pre-Departure Clearances)",
    "  strips [facility]         - Open flight strips",
    "Tools:",
    "  descent|des <arg1> <arg2>  - Descent calculator (altitudes or fixes)",
    "  mea <route> [-a <alt>]     - MEA/MOCA for route (alt in hundreds)",
    "  xfer <sector> <target> [class] [-f <flows>] [-e] [--pacp] - NCT handoff row",
    "  flow [flow...]            - Show or set the NCT flows (e.g., flow SFOW OAKE)",
    "Settings:",
    "  setbrowser [browser]      - Set preferred browser (e.g., setbrowser firefox)",
    "  sethotkey [clear]         - Set global hotkey to focus this terminal",
]

# Detailed help for individual commands (used by "help <command>")
COMMAND_HELP = {
    "chart": """
chart - Look up a chart and open the PDF directly

Opens the chart PDF in your browser. Chart names are fuzzy-matched,
so "CNDEL5" will find "CNDEL FIVE". Multi-page charts (with CONT.1,
CONT.2 pages) are automatically merged. Charts are auto-rotated
based on text orientation unless --no-rotate is specified.

\b
Examples:
  chart OAK CNDEL5       - CNDEL FIVE departure (auto-rotate)
  OAK ILS 28R            - ILS 28R approach (implicit)
  chart OAK CNDEL5 -r    - Force 90 degree rotation
  chart SFO SERFR2       - SERFR TWO arrival
""",
    "charts": """
charts - Browse charts in the Reference Tool browser

Opens the chart in the Reference Tool interface, allowing you to
browse other charts for the same airport. Use 'chart' instead if
you just want to view a single PDF.

\b
Examples:
  charts OAK CNDEL5      - Open CNDEL FIVE, browse other OAK charts
  charts SFO ILS 28L     - Open ILS 28L, browse other SFO charts
""",
    "list": """
list - List charts for an airport

Shows available charts for the specified airport. Optionally filter
by chart type, and/or search for charts containing specific text.
Type aliases: SID=DP, APP=IAP, TAXI=APD.

\b
Examples:
  list OAK               - List all OAK charts
  list SFO DP            - List SFO departure procedures
  list SFO SID           - Same as above (SID is alias for DP)
  list OAK STAR          - List OAK arrival procedures
  list SJC IAP           - List SJC instrument approaches
  list SJC APP           - Same as above (APP is alias for IAP)
  list RNO APD           - List RNO airport diagrams
  list RNO TAXI          - Same as above (TAXI is alias for APD)
  list SMF APP TENCO     - Search SMF approaches for 'TENCO'
  list OAK DP PORTE      - Search OAK departures for 'PORTE'
""",
    "route": """
route - Look up routes between two airports

Shows TEC/AAR/ADR routes, LOA rules, and real-world routes between
the specified airports. By default shows top 5 real-world routes.

\b
Examples:
  route SFO LAX          - Routes from SFO to LAX (top 5)
  route SFO LAX -a       - Show all real world routes
  route SFO LAX -f       - Include recent flights
  route SFO LAX -a -f    - Show everything
  route OAK SAN -n 10    - Show top 10 real world routes
  route SFO LAX --browser - Open routes page in browser
""",
    "metar": """
metar - Fetch current METAR weather observation

Fetches the latest METAR from aviationweather.gov for one or more
stations. Shows flight category (VFR/MVFR/IFR/LIFR), wind, and
altimeter highlighted. Accepts ICAO or FAA identifiers (SFO -> KSFO).

\b
Examples:
  metar SFO              - METAR for San Francisco
  metar KSFO             - Same (ICAO format)
  metar SFO OAK RNO      - Multiple stations at once
""",
    "atis": """
atis - Look up current ATIS for an airport

Fetches the current ATIS (Automatic Terminal Information Service)
for the specified airport. Use "atis all" or "atis -a" to show
ATIS for all supported airports.

Supported airports: SFO, OAK, SJC, SMF, RNO

\b
Examples:
  atis SFO               - ATIS for San Francisco
  atis all               - ATIS for all airports
  atis -a                - ATIS for all airports
""",
    "sop": """
sop - Look up Standard Operating Procedures (SOPs)

Opens procedure PDFs, optionally jumping to a specific section or
searching for text within a section. Multi-step lookups let you
find specific content within large documents.

\b
Examples:
  sop OAK                        - Open Oakland ATCT SOP
  sop OAK 2-2                    - Open OAK SOP at section 2-2
  sop "NORCAL TRACON"            - Open NORCAL TRACON SOP
  sop SJC "IFR Departures" SJCE  - Find SJCE in IFR Departures section
  sop NCT licke sfoe exit        - Jump to a sector's exit routes table (or entry)
  sop --list                     - List all available procedures

Alias: 'proc' is an alias for 'sop'
""",
    "proc": """
proc - Alias for 'sop' command

See 'sop --help' for full documentation.
""",
    "airline": """
airline (alias: al) - Look up airline codes

Searches for airlines by ICAO identifier (e.g., UAL), telephony
callsign (e.g., UNITED), or airline name. Results are cached for
faster subsequent lookups.

\b
Examples:
  airline UAL            - Search by ICAO code
  al united              - Search by telephony/name
  airline "Delta Air"    - Multi-word search
  al UAL --browser       - Open codes page in browser
""",
    "airport": """
airport (alias: ap) - Look up airport codes

Searches for airports by ICAO code (e.g., KSFO), FAA/local
identifier (e.g., SFO), or airport name. Results are cached.

\b
Examples:
  airport KSFO           - Search by ICAO code
  ap SFO                 - Search by FAA identifier
  airport "San Fran"     - Search by name
  ap SFO --browser       - Open codes page in browser
""",
    "aircraft": """
aircraft (alias: ac) - Look up aircraft type codes

Searches for aircraft by ICAO type designator (e.g., B738),
manufacturer (e.g., Boeing), or model name. Shows engine type,
weight class, and other operational data. Results are cached.

\b
Examples:
  aircraft B738          - Search by type designator
  ac boeing              - Search by manufacturer
  aircraft "737-800"     - Search by model
  ac B738 --browser      - Open codes page in browser
""",
    "navaid": """
navaid - Look up navaid information

Searches for navaids (VORs, VORTACs, TACANs, NDBs, etc.) by
identifier or name. Shows type, location, and coordinates.

\b
Examples:
  navaid FMG             - Search by identifier (MUSTANG VORTAC)
  navaid MUSTANG         - Search by name
  navaid SFO             - Search for San Francisco VOR
  navaid OAKLAND         - Search by city/name (partial match)
""",
    "airway": """
airway - Look up airway fixes/waypoints

Displays the sequence of fixes along a Victor, Jet, or RNAV airway.
Fixes are shown in order (W to E or N to S). Navaids show full names.
Optionally highlight one or more fixes in the list.

If the argument isn't an airway ID, shows all airways through that fix.

\b
Examples:
  airway V23             - Show V23 fixes (NW to SE)
  aw V23                 - Same (short alias)
  airway V23 SAC         - Highlight SAC in the list
  aw V23 SAC EUG LAX     - Highlight multiple fixes
  aw J60                 - Show J60 fixes
  airway SUNOL           - Find all airways through SUNOL
  aw FMG                 - Find all airways through FMG
""",
    "descent": """
descent - Calculate descent on a 3-degree glideslope

Calculates descent parameters for a standard 3-degree glideslope
(~318 ft/nm). Altitudes use FL-style notation (100 = 10,000 ft).

\b
Three modes based on arguments:
  - 3-digit altitudes: calculates distance needed to descend
  - 1-2 digit or decimal: calculates altitude at that distance
  - Two fixes/airports: calculates descent available between points

\b
Examples:
  descent 100 020        - Distance needed: 10,000 ft to 2,000 ft
  des 100 12.5           - Altitude at 12.5 nm from 10,000 ft
  des 100 5              - Altitude at 5 nm from 10,000 ft
  des 080 040            - Distance needed: 8,000 ft to 4,000 ft
  des TUDOR KSMF         - Descent available between TUDOR and SMF
  des FMG RNO            - Descent available from MUSTANG VOR to RNO

Alias: 'des' is an alias for 'descent'
""",
    "vis": """
vis - Open ZOA airspace visualizer

Opens the ZOA airspace visualization tool in your browser.
Shows sector boundaries, airspace structure, and related info.

\b
URL: https://airspace.oakartcc.org/
""",
    "tdls": """
tdls [facility] - Open TDLS (Tower Data Link Services)

Opens the TDLS tool for sending Pre-Departure Clearances (PDCs)
to pilots. Optionally specify a facility code to go directly to
that facility's page.

\b
Examples:
  tdls          - Open TDLS home page
  tdls rno      - Open TDLS for RNO

\b
URL: https://tdls.virtualnas.net/
""",
    "strips": """
strips [facility] - Open flight strips

Opens the flight strips tool in your browser.
Used for managing flight progress strips.

\b
Examples:
  strips          - Open flight strips home page
  strips nct      - Open flight strips for NCT

\b
URL: https://strips.virtualnas.net/
""",
    "position": """
position - Look up ATC position frequencies

Searches for ATC positions by name, TCP code, callsign, or frequency.
Results are cached for faster subsequent lookups.

\b
Examples:
  position NCT           - Search by TCP code
  position 125.35        - Search by frequency
  position "NorCal"      - Search by callsign/name
  position OAK           - Search for Oakland positions
  position --browser     - Open positions page in browser
  position NCT --no-cache - Force fresh data fetch

Alias: 'pos' is an alias for 'position'
""",
    "pos": """
pos - Alias for 'position' command

See 'position --help' for full documentation.
""",
    "scratchpad": """
scratchpad - Look up STARS scratchpad codes

Shows scratchpad codes used for a specific facility/airport.
Use --list to see available facilities. Results are cached.

\b
Examples:
  scratchpad OAK         - Show OAK scratchpads
  scratchpad NCT         - Show NorCal TRACON scratchpads
  scratchpad --list      - List available facilities
  scratchpad OAK --no-cache - Force fresh data fetch

Alias: 'scratch' is an alias for 'scratchpad'
""",
    "scratch": """
scratch - Alias for 'scratchpad' command

See 'scratchpad --help' for full documentation.
""",
    "approaches": """
approaches - Find approaches connected to a STAR or fix

Analyzes charts to find approach procedures that connect directly via
shared waypoints. Supports two modes:

1. STAR mode (name ends with digit): Find approaches from a STAR
2. Fix mode (no trailing digit): Find approaches using a specific fix

When a STAR endpoint or fix matches an IAF/IF on an approach, aircraft
can fly directly to the approach without vectors.

Optionally filter results by runway number(s). Partial matches work:
"17" matches 17, 17L, and 17R.

\b
Examples:
  approaches RNO SCOLA1        - Find approaches for SCOLA ONE STAR
  approaches OAK EMZOH4        - Find approaches for EMZOH FOUR STAR
  approaches RNO KLOCK         - Find approaches via KLOCK fix
  approaches OAK MYSHN         - Find approaches via MYSHN fix
  approaches SMF SLMMR5 17     - Filter to runway 17 only
  approaches RNO FMG 17 26     - Filter to runways 17 and 26

Alias: 'apps' is a shorthand for 'approaches'
""",
    "apps": """
apps - Alias for 'approaches' command

See 'approaches --help' for full documentation.
""",
    "mea": """
mea - Check MEA (Minimum Enroute Altitude) for a route

Finds the airways in a route and lists the MEA of each segment, with
every other altitude the FAA gives: the MOCA, crossing (MCA), reception
(MRA) and maximum authorized (MAA) altitudes, and the GNSS and
DME/DME/IRU MEAs. With an altitude, it checks whether that altitude is
high enough. Only the MEA decides SAFE; a crossing altitude above yours
gets its own warning.

Airways are automatically detected by pattern (V##, J##, T##, Q##).
Entry and exit points are determined from adjacent fixes.

\b
Altitude format:
  Altitudes use FL-style notation (3 digits in hundreds of feet):
  - 070 = 7,000 ft
  - 100 = 10,000 ft
  - 180 = 18,000 ft (FL180)

\b
Examples:
  mea SAC V6 SWR              - Show MEA for V6 between SAC and SWR
  mea SAC V6 SWR -a 070       - Check if 7,000 ft is safe
  mea KSFO V25 SAC J80 KRNO   - Full route with multiple airways
  mea OAK V494 MOD -a 100     - Check 10,000 ft for V494

When an altitude is specified, only segments exceeding that
altitude are listed. If all segments are at or below the
specified altitude, the route is marked as SAFE.
""",
    "xfer": """
Look up an NCT handoff row by sector and destination or route.

    \b
    SECTOR is an NCT sector, or zoa for the LOA's ZOA side.
    TARGET is a destination, fix, airway or complex.
    CLASS is an aircraft class such as J; without it every class prints.
    Flows come from "zoa flow" unless --flow names them.
    The P-ACP lines that may apply are counted, and --pacp prints them.

    \b
    Examples:
      zoa xfer morgan SFO J
      zoa xfer cedar SFO --entry
      zoa xfer grove SJC J --flow SJCE
      zoa xfer grove SJC J --pacp
      zoa xfer zoa SFO
""",
    "flow": """
Show or set the NCT flows that "zoa xfer" uses.

    \b
    FLOWS are SFOW, SFOE, SFO10, SFO19, OAKE or SJCE for the Bay,
    SMFS or SMFN for Sacramento, and RNOS or RNON for Reno.
    Without any, the stored flows print.
    An area you don't name keeps its flow.
    Naming a Bay flow replaces the whole Bay choice.

    \b
    Examples:
      zoa flow
      zoa flow SFOW OAKE
      zoa flow SMFN
""",
    "uses": """
uses - Find which procedures use a fix/waypoint

Searches all airports in the CIFP data for SIDs, STARs, and approaches
that contain the specified fix or waypoint. Optionally filter by airport
and/or procedure type.

Type filters: SID, STAR, APP (or IAP)
Airport filters: 3-letter (BUR) or 4-letter ICAO (KAPP) codes

\b
Examples:
  uses MYJAW              - Find all procedures containing MYJAW
  uses KLOCK              - Find all procedures containing KLOCK
  uses FMG                - Find all procedures containing FMG
  uses COREZ BUR          - Only procedures at BUR
  uses COREZ SID          - Only SIDs
  uses COREZ BUR SID      - Only SIDs at BUR
  uses FMG STAR           - Only STARs containing FMG
  uses FIX KAPP           - Airport APP (use ICAO to disambiguate)
""",
    "cifp": """
cifp - Display procedure waypoints with altitude/speed restrictions

Parses FAA CIFP (Coded Instrument Flight Procedures) data to show
the waypoint sequence, altitude restrictions, and speed limits for
SIDs (departures), STARs (arrivals), and approach procedures.

Unlike 'chart' which opens the PDF, this command prints structured
data to the console for quick reference.

\b
Restriction notation:
  - 12000    = At 12,000 ft (mandatory)
  - 12000A   = At or above 12,000 ft
  - 12000B   = At or below 12,000 ft
  - 8000-12000 = Between 8,000 and 12,000 ft
  - 250K     = At 250 knots (mandatory)

\b
Transition selection (dot notation):
  Use dot notation to show a specific transition as a continuous route.
  For STARs: transition.procedure (e.g., LEGGS.BDEGA4)
  For SIDs: procedure.transition (e.g., CNDEL5.SUSEY)

\b
Examples:
  cifp OAK CNDEL5         - CNDEL FIVE departure from Oakland
  cifp RNO SCOLA1         - SCOLA ONE arrival to Reno
  cifp SFO SERFR4         - SERFR FOUR arrival to SFO
  cifp RNO ILS17L         - ILS approach runway 17L at Reno
  cifp RNO RNAV17LZ       - RNAV (GPS) Z approach runway 17L
  cifp SFO LEGGS.BDEGA4   - BDEGA4 via LEGGS transition (continuous)
  cifp OAK CNDEL5.SUSEY   - CNDEL5 to SUSEY exit (continuous)
""",
    "vr": """
vr [airport...] - Open VATSIM Radar

Opens VATSIM Radar in your browser. Optionally center the map on one
or more airports. When multiple airports are given, centers on the
midpoint between them.

\b
Examples:
  vr                   - Open VATSIM Radar (no centering)
  vr SFO               - Center on San Francisco
  vr SMF RNO           - Center between Sacramento and Reno
  vr OAK -z 10         - Center on Oakland with zoom level 10

\b
URL: https://vatsim-radar.com/
""",
    "setbrowser": """
setbrowser - Set preferred browser for opening charts

Sets which browser to use when opening chart PDFs and other local files.
Without this setting, the tool auto-detects which browser is currently running.

Valid browsers: chrome, firefox, msedge, brave, opera

\b
Examples:
  setbrowser              - Show current browser preference
  setbrowser firefox      - Set Firefox as preferred browser
  setbrowser chrome       - Set Chrome as preferred browser
  setbrowser clear        - Clear preference (use auto-detect)
  setbrowser auto         - Same as clear

The preference is saved to ~/.zoa-ref/browser_pref.txt
""",
    "sethotkey": """
sethotkey - Set a global hotkey to focus this terminal (Windows only)

Enters a key listening mode where you press a key combination.
The captured combo is registered as a system-wide hotkey.
When triggered from any application, this terminal gets focus.

Requires at least one modifier (Ctrl, Alt, Shift) plus a key.
The hotkey preference is saved and auto-restored on startup.

\b
Key capture mode:
  - Press a key combination (e.g., Ctrl+Shift+F1)
  - Enter = confirm and register the hotkey
  - Esc   = clear the current capture (or cancel if empty)

\b
Examples:
  sethotkey              - Enter key capture mode
  sethotkey clear        - Remove the current hotkey
  sethotkey off          - Same as clear

The preference is saved to ~/.zoa-ref/hotkey_pref.txt
""",
    "distance": """
distance - Calculate distance between two aviation fixes/airports/navaids

Shows the great-circle distance in nautical miles and the initial bearing
from the first point to the second, along with a 16-point compass direction.

\b
Examples:
  distance KSMF SUU          - Distance and bearing from SMF to SUU
  distance OAK FMG           - Distance from Oakland to Mustang VOR
  distance TUDOR KSMF        - Distance from TUDOR fix to Sacramento
""",
    "bearing": """
bearing - Calculate bearing from one aviation fix/airport/navaid to another

Shows the initial great-circle bearing in degrees and compass direction,
plus the distance in nautical miles.

\b
Examples:
  bearing KSMF SUU           - Bearing and distance from SMF to SUU
  bearing OAK FMG            - Bearing from Oakland to Mustang VOR
  bearing TUDOR KSMF         - Bearing from TUDOR fix to Sacramento
""",
}


@dataclass
class InteractiveContext:
    """Context object for interactive mode state.

    Holds browser sessions and settings needed by interactive command handlers.
    """

    headless_session: BrowserSession
    codes_page: CodesPage
    use_playwright: bool
    visible_session: BrowserSession | None = field(default=None)
    hotkey_manager: object | None = field(default=None)

    def get_or_create_visible_session(self) -> BrowserSession:
        """Get or create the visible browser session.

        Creates a child session from headless_session if needed.
        """
        if self.visible_session is None:
            self.visible_session = self.headless_session.create_child_session(
                headless=False
            )
        elif not self.visible_session.is_connected:
            click.echo("Reopening browser...")
            self.visible_session = self.headless_session.create_child_session(
                headless=False
            )
        return self.visible_session


@dataclass
class ParsedArgs:
    """Parsed arguments from interactive command input.

    Separates positional arguments from flags and options.
    """

    positional: list[str]
    flags: dict[str, bool]
    option_values: dict[str, list[str]]
    unknown: list[str]
    show_help: bool = False

    @property
    def options(self) -> dict[str, str]:
        """Each option's last value."""
        return {name: values[-1] for name, values in self.option_values.items()}


def print_interactive_help(include_misc: bool = True) -> None:
    """Print interactive mode command help.

    Args:
        include_misc: If True, include the misc section (help, quit).
    """
    for line in INTERACTIVE_HELP_COMMANDS:
        click.echo(line)
    if include_misc:
        click.echo("Misc:")
        click.echo("  help [command]            - Show help (e.g., help sop)")
        click.echo("  quit|exit|q               - Exit the program")


def print_command_help(command: str, main_group: click.Group) -> bool:
    """Print detailed help for a specific command using Click's help formatter.

    Args:
        command: The command name to show help for.
        main_group: The main Click group to look up commands from.

    Returns:
        True if help was found and printed, False otherwise.
    """
    cmd_lower = command.lower().strip()
    # Get the Click command from the main group
    ctx = click.Context(main_group)
    cmd = main_group.get_command(ctx, cmd_lower)
    if cmd is not None:
        # Create a context for the command and print its help
        with click.Context(cmd, info_name=cmd_lower, parent=ctx) as cmd_ctx:
            click.echo(cmd.get_help(cmd_ctx))
        return True
    return False


def get_running_browser() -> str | None:
    """Check if any known browser is running and return its command name.

    If multiple browsers are running, returns the one that was started most recently.
    Excludes browser processes that are descendants of the current process
    (e.g., Playwright's Chromium instances).
    """
    try:
        # Get process list with creation time using WMIC
        result = subprocess.run(
            ["wmic", "process", "get", "Name,ProcessId,CreationDate", "/FORMAT:CSV"],
            capture_output=True,
            text=True,
            timeout=5,
        )

        if result.returncode != 0:
            return None

        # Get PIDs to exclude (Playwright browsers spawned by this process)
        exclude_pids = _get_descendant_pids()

        # Track browsers found with their creation times
        browsers_found: list[tuple[str, str]] = []  # (browser_cmd, creation_date)

        # Parse CSV output
        reader = csv.DictReader(io.StringIO(result.stdout))
        for row in reader:
            try:
                process_name = row.get("Name", "").lower()
                pid = int(row.get("ProcessId", 0))
                creation_date = row.get("CreationDate", "")

                # Skip if this is a descendant of our process
                if pid in exclude_pids:
                    continue

                # Check if this is a known browser
                for browser_name, cmd in BROWSERS.items():
                    if process_name == browser_name:
                        browsers_found.append((cmd, creation_date))
                        break
            except (ValueError, TypeError, KeyError):
                continue

        if not browsers_found:
            return None

        # If only one browser found, return it
        if len(browsers_found) == 1:
            return browsers_found[0][0]

        # Multiple browsers - return the one with the latest creation date
        # WMIC creation date format: YYYYMMDDHHMMss.mmmmmm+zzz
        # Sort by creation date (descending) and return the newest
        browsers_found.sort(key=lambda x: x[1], reverse=True)
        return browsers_found[0][0]

    except Exception:
        pass
    return None


def open_in_browser(
    file_path: str, view: str = "FitV", page: int | None = None
) -> bool:
    """Open a local file in a browser using user's preference or auto-detect.

    Args:
        file_path: Path to the local file to open.
        view: PDF view parameter (e.g., "FitV" for fit to height).
        page: Optional page number to open at.

    Returns:
        True if opened successfully.
    """
    # Convert to proper file:// URI with fragment
    file_uri = Path(file_path).as_uri()
    fragments = []
    if page:
        fragments.append(f"page={page}")
    if view:
        # Set both zoom and view to the same value since different browsers
        # and PDF engines only support one or the other
        fragments.append(f"zoom={view}")
        fragments.append(f"view={view}")
    if fragments:
        file_uri = f"{file_uri}#{'&'.join(fragments)}"

    # Check for user's preferred browser first
    browser_cmd = get_browser_preference()
    if not browser_cmd:
        # No preference set - auto-detect running browser
        browser_cmd = get_running_browser()

    if browser_cmd:
        try:
            if sys.platform == "win32":
                # On Windows, cmd's `start` resolves registered browser names
                # like "chrome" / "msedge" via App Paths without needing a full
                # path. The first "" is the mandatory window-title placeholder.
                # cmd.exe treats '&' as a command separator, and
                # subprocess.list2cmdline only quotes arguments containing
                # whitespace, so unquoted URL fragments like
                # "#zoom=FitV&view=FitV" get split into a second command.
                # Escape '&' with '^' so cmd passes a literal '&' to start.
                cmd_safe_uri = file_uri.replace("&", "^&")
                subprocess.Popen(
                    ["cmd", "/c", "start", "", browser_cmd, cmd_safe_uri],
                    close_fds=True,
                )
            else:
                # On Linux/macOS, let Python's webbrowser module resolve the
                # named browser via its platform-specific registry.
                webbrowser.get(browser_cmd).open(file_uri)
            return True
        except (OSError, webbrowser.Error):
            pass  # Fall back to default

    # Fall back to default handler
    webbrowser.open(file_uri)
    return True


def _split_args(args: str) -> list[str]:
    """Split typed arguments as a shell would, or on whitespace when a quote is unclosed."""
    try:
        return shlex.split(args)
    except ValueError:
        return args.strip().split()


def _find_alias(part: str, definitions: dict[str, tuple[str, ...]]) -> str | None:
    """Return the name of the flag or option a word is an alias of."""
    return next((name for name, found in definitions.items() if part in found), None)


def _split_attached_value(
    part: str, option_defs: dict[str, tuple[str, ...]]
) -> tuple[str, str] | None:
    """Read '--option=value' or '-ovalue' as the option's name and its value."""
    for name, aliases in option_defs.items():
        for alias in aliases:
            prefix = f"{alias}=" if alias.startswith("--") else alias
            if part.startswith(prefix):
                return name, part[len(prefix) :]
    return None


def parse_interactive_args(
    args: str,
    flag_defs: dict[str, tuple[str, ...]] | None = None,
    option_defs: dict[str, tuple[str, ...]] | None = None,
) -> ParsedArgs:
    """Parse flags and options from interactive input string.

    Args:
        args: The input string to parse (e.g., "SFO LAX -a -n 10")
        flag_defs: Map of flag_name -> tuple of aliases (e.g., {"all": ("-a", "--all")})
        option_defs: Map of option_name -> tuple of aliases that expect a value, as the
            next word or attached ("--top=10", "-n10")

    Returns:
        ParsedArgs with separated positional args, flags, and options, and the words
        starting with a dash that are none of these.
        The show_help field is True if --help or -h was specified.
    """
    flag_defs = flag_defs or {}
    option_defs = option_defs or {}

    positional: list[str] = []
    flags: dict[str, bool] = {}
    option_values: dict[str, list[str]] = {}
    unknown: list[str] = []
    show_help = False

    parts = iter(_split_args(args))
    for part in parts:
        if part in ("--help", "-h"):
            show_help = True
        elif name := _find_alias(part, option_defs):
            value = next(parts, None)
            # An option with no value after it is ignored
            if value is not None:
                option_values.setdefault(name, []).append(value)
        elif name := _find_alias(part, flag_defs):
            flags[name] = True
        elif not part.startswith("-"):
            positional.append(part)
        elif attached := _split_attached_value(part, option_defs):
            name, value = attached
            option_values.setdefault(name, []).append(value)
        else:
            unknown.append(part)

    return ParsedArgs(
        positional=positional,
        flags=flags,
        option_values=option_values,
        unknown=unknown,
        show_help=show_help,
    )


def is_page_alive(page) -> bool:
    """Check if a page is still alive by attempting a simple operation."""
    try:
        page.evaluate("1")
        return True
    except Exception:
        return False


def _has_input_ready() -> bool:
    """Check if input is available without blocking.

    Returns True if there's input ready to read (user pressed a key).
    """
    if sys.platform == "win32":
        return msvcrt.kbhit()
    else:
        import select

        return bool(select.select([sys.stdin], [], [], 0)[0])


def _consume_line() -> None:
    """Consume a line of input (after detecting input is ready)."""
    if sys.platform == "win32":
        # Read characters until we get Enter
        while True:
            ch = msvcrt.getwch()
            if ch in "\r\n":
                break
    else:
        sys.stdin.readline()


def wait_for_input_or_close(
    session: BrowserSession,
    prompt: str = "Press Enter to close browser...",
    page=None,
) -> bool:
    """Wait for user input or browser/page close.

    Uses non-blocking input polling to avoid leaving a blocking input() call
    in a background thread, which can interfere with prompt_toolkit when
    returning to interactive mode.

    Returns True if browser/page was closed by user, False if Enter was pressed.
    """
    click.echo(prompt)

    while True:
        # Check if browser disconnected or page was closed
        if not session.is_connected:
            click.echo("\nBrowser closed.")
            return True
        if page is not None and not is_page_alive(page):
            click.echo("\nBrowser closed.")
            return True

        # Check for keyboard input (non-blocking)
        if _has_input_ready():
            _consume_line()
            return False

        time.sleep(0.1)


class ImplicitChartGroup(click.Group):
    """Custom group that treats unknown commands as implicit chart queries."""

    def parse_args(self, ctx, args):
        """Parse args, treating unknown commands as chart queries."""
        # Check if we have args and the first arg isn't a known command or option
        if args and not args[0].startswith("-"):
            cmd_name = args[0]
            if self.get_command(ctx, cmd_name) is None:
                # Not a known command - check for "AIRPORT sop/proc" pattern
                # If second arg is "sop" or "proc" (case-insensitive), treat as sop command
                if len(args) >= 2 and args[1].lower() in ("sop", "proc"):
                    # Rewrite "OAK sop" -> "sop OAK"
                    args = ["sop", args[0]] + list(args[2:])
                else:
                    # Treat all args as chart query
                    # Insert 'chart' command before the args
                    args = ["chart"] + list(args)
        return super().parse_args(ctx, args)

    def format_help(self, ctx, formatter):
        """Write the same help as interactive mode."""
        click.echo("ZOA Reference CLI - Quick lookups to ZOA's Reference Tool.")
        click.echo("Usage: zoa [--playwright] [command] [args...]\n")
        print_interactive_help(include_misc=False)
        click.echo("\nRun 'zoa <command> --help' for detailed command help.")


def set_console_title(title: str) -> None:
    """Set the console window title using ANSI escape codes, on a terminal only."""
    import sys

    if not sys.stdout.isatty():
        return
    sys.stdout.write(f"\033]0;{title}\007")
    sys.stdout.flush()


def reset_terminal_state() -> None:
    """Clear terminal modes that a previous misbehaving app may have left on.

    A prior bug could launch vim inside the zoa terminal via accidental cmd.exe
    argument splitting. vim enables focus reporting (CSI ?1004h) at startup and
    only disables it on clean exit — a partial/aborted run leaves the mode
    sticky at the terminal level, so every focus change afterwards injects
    "\\e[O" / "\\e[I" into stdin and surfaces as literal "[O" at the prompt.
    Sending the disable code here clears that leftover state for the session.
    Output that isn't a terminal gets nothing.
    """
    import sys

    if not sys.stdout.isatty():
        return
    sys.stdout.write("\033[?1004l")
    sys.stdout.flush()
