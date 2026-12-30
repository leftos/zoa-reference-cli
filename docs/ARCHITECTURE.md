# zoa-reference-cli — architecture

A Python CLI (`zoa`) for quick lookups against ZOA's Reference Tool (charts, routes, ATIS, ICAO codes, SOPs) plus FAA CIFP and NASR data (procedures, navaids, airways). One package, `src/zoa_ref/`, in four layers: entry points (`handover.py`, `cli.py`, `interactive.py`), shared command implementations (`commands.py`, `display.py`), feature modules (charts, procedures, routes, approaches, and so on) and a data layer (`cifp.py`, `nasr.py`, `cache.py`, `config.py`).

The rule that shapes it: command logic lives once in `commands.py`, and both the Click CLI and the interactive loop call it, so the two front ends stay at parity. `cache.py` and `config.py` sit at the bottom and are AIRAC-cycle aware (28-day cycles); the data modules download once per cycle and cache under `~/.zoa-ref/`.

## Task Index

| Task | Files, in order | Deep doc |
|---|---|---|
| Add or change a command | `src/zoa_ref/commands.py` (the `do_*` function) → `src/zoa_ref/cli.py` (Click command) → `src/zoa_ref/interactive.py` (`_handle_*_interactive` and the `INTERACTIVE_COMMANDS` registry) → `src/zoa_ref/cli_utils.py` (`COMMAND_HELP`, `INTERACTIVE_HELP_COMMANDS`) → `src/zoa_ref/autocomplete.py` (`INTERACTIVE_COMMANDS`) | `CLAUDE.md` (Key Patterns) |
| Change chart lookup or name matching | `src/zoa_ref/charts.py` (`ChartQuery.parse`) → `src/zoa_ref/fuzzy.py` → `src/zoa_ref/commands.py` (`do_chart_lookup`, `do_list_charts`) → `tests/test_charts_chart_code.py`, `tests/test_whole_pdfs.py` | [`../.claude/rules/charts.md`](../.claude/rules/charts.md) |
| Fix a CIFP (ARINC 424) parsing bug | `src/zoa_ref/cifp.py` → `tests/conftest.py` (`make_cifp_line`) → the matching `tests/test_cifp_*.py` | [`plans/archive/cifp-parser-drift-from-yaat.md`](plans/archive/cifp-parser-drift-from-yaat.md) |
| Change the `cifp` or `uses` output | `src/zoa_ref/commands.py` (`do_cifp_lookup`, `do_uses_lookup`) → `src/zoa_ref/display.py` → `src/zoa_ref/cifp.py` | none |
| Change navaid or airway data | `src/zoa_ref/nasr.py` → `src/zoa_ref/navaids.py` → `src/zoa_ref/airways.py` → `tests/test_nasr_awy.py`, `tests/test_airways.py`, `tests/test_completion_after_failure.py` | none |
| Change the `mea` lookup | `src/zoa_ref/mea_route.py` (how a typed route is read) → `src/zoa_ref/mea.py` (which altitudes apply along a segment) → `src/zoa_ref/mea_fixes.py` (crossing and reception altitudes at a fix) → `src/zoa_ref/nasr.py` (`load_airway_data`) → `src/zoa_ref/display.py` (`display_mea`) → `tests/test_mea.py`, `tests/test_mea_route.py`, `tests/test_mea_fixes.py`, `tests/test_mea_display.py` | [`mea-altitudes.md`](mea-altitudes.md) |
| Change fix coordinates, `distance` or `bearing` | `src/zoa_ref/waypoints.py` → `src/zoa_ref/distance.py` → `tests/test_bearing.py`, `tests/test_bearing_cli.py` | none |
| Change `approaches` / `apps` | `src/zoa_ref/approaches.py` → `src/zoa_ref/commands.py` (`do_approaches_lookup`) → `src/zoa_ref/cifp.py` (`get_star_data`, `get_procedure_detail`, `get_all_stars`) → `tests/test_approaches_star_resolution.py`, `tests/test_approaches_star_altitude.py` | [`../.claude/rules/charts.md`](../.claude/rules/charts.md) |
| Change SOP / procedure lookup | `src/zoa_ref/procedures.py` (`ProcedureQuery.parse`) → `src/zoa_ref/cache.py` (PDF and heading caches) → `src/zoa_ref/commands.py` → `tests/test_procedure_query.py` | none |
| Change METAR, ATIS or ICAO lookups | `src/zoa_ref/metar.py`, `src/zoa_ref/atis.py`, `src/zoa_ref/icao.py` → `src/zoa_ref/display.py` → `tests/test_metar_display.py`, `tests/test_dropped_downloads.py` | none |
| Change AIRAC-cycle caching | `src/zoa_ref/cache.py` → `src/zoa_ref/config.py` → `tests/test_airac.py`, `tests/test_dropped_downloads.py` | none |
| Change browser handling or the hotkey | `src/zoa_ref/browser.py` → `src/zoa_ref/playwright_bootstrap.py` → `src/zoa_ref/hotkey.py` → `src/zoa_ref/cli_utils.py` (`open_in_browser`) | none |
| Change interactive tab completion | `src/zoa_ref/autocomplete.py` (`ZoaCompleter`) → `src/zoa_ref/completers.py` → `tests/test_completion_after_failure.py` | none |
| Change constants, URLs or cache paths | `src/zoa_ref/config.py` | none |
| Change how a downloaded version is started | `src/zoa_ref/handover.py` → `build_exe.py` (the generated entry script and `--hidden-import=zoa_ref.cli`) → `pyproject.toml` (`[project.scripts]`) → `tests/test_handover.py` → `tests/test_build_exe.py` | [`plans/auto-update-invariants.md`](plans/auto-update-invariants.md) |
| Change the standalone build or release | `build_exe.py` → `.github/workflows/release.yml` → `src/zoa_ref/playwright_bootstrap.py` | none |
| Change the checkout install or `run.py` | `install.py` (`ensure_installed`, `choose_bin_dir`, `offer_aliases`) → `run.py` → `tests/test_install.py` | [`../README.md`](../README.md) (From a checkout) |

## Layers

Modules are flat in `src/zoa_ref/`; the import graph below was read from the `from zoa_ref.X import` and `from .X import` statements.

- **Entry points** (`handover.py`, `cli.py`, `interactive.py`): the installed program starts in `handover.py` (`main`), which uses the standard library only and imports `zoa_ref.cli` inside a function. It starts a downloaded version as a child process and passes its exit code on, and in every doubt runs the installed command in its own process.

  `cli.py` holds the Click group (`main`, with `ImplicitChartGroup` from `cli_utils.py` so `zoa OAK CNDEL5` becomes a chart lookup) and one command per feature. `interactive.py` holds the prompt loop, `_handle_*_interactive` handlers and the `INTERACTIVE_COMMANDS` prefix registry. Both delegate to `commands.py`. `interactive.py` imports `main` from `cli.py` inside each handler, and `cli.py` imports `interactive` at module level.
- **Shared commands and output** (`commands.py`, `display.py`): `commands.py` owns the `do_*` implementations for both front ends and imports nearly every feature module. `display.py` formats every result type and imports the feature modules for their types only.
- **CLI support** (`cli_utils.py`, `input.py`, `autocomplete.py`, `completers.py`): help text (`COMMAND_HELP`), `InteractiveContext`, browser preference, prompt session and history, tab completion. `autocomplete.py` and `completers.py` reach into `commands.py`, `charts.py`, `procedures.py`, `navaids.py`, `nasr.py`, `atis.py` and `cache.py`.
- **Feature modules** (`charts.py`, `procedures.py`, `routes.py`, `atis.py`, `metar.py`, `icao.py`, `positions.py`, `scratchpads.py`, `frequency.py`, `descent.py`, `distance.py`, `mea.py`, `mea_fixes.py`, `mea_route.py`, `approaches.py`, `airways.py`, `fuzzy.py`): one lookup each. `charts.py` uses the charts API and `pypdf`; `procedures.py` extracts SOP PDF text. `approaches.py` reads both `charts.py` and `cifp.py`; `charts.py` in turn imports `approaches.py`, `cifp.py`, `fuzzy.py` and `navaids.py`.
- **Browser** (`browser.py`, `playwright_bootstrap.py`, `hotkey.py`): `BrowserSession` wraps Playwright's sync API; `playwright_bootstrap.py`, called from `BrowserSession.start` and from interactive startup, points Playwright at `~/.zoa-ref/browsers` and downloads Chromium there when a browser folder lacks Playwright's `INSTALLATION_COMPLETE` file; `hotkey.py` is Windows-only (ctypes) global-hotkey focus management.
- **Data** (`cifp.py`, `nasr.py`, `navaids.py`, `waypoints.py`): `cifp.py` downloads and parses FAA CIFP; `nasr.py` downloads and parses NASR (navaids, airways); `navaids.py` re-exports navaid functions from `nasr.py` and adds aliasing; `waypoints.py` builds coordinate lookups from CIFP and navaids. `cifp.py` imports `cache.py` and `navaids.py`; `nasr.py` imports `cache.py`.
- **Foundation** (`cache.py`, `config.py`): `config.py` holds constants (cache dir, TTL, base URLs) and imports nothing from the package. `cache.py` imports only `config.py` and owns AIRAC math (`AIRAC_EPOCH`, `get_current_airac_cycle`), the per-cycle caches and `write_whole`, which gives a file its real name only when it is complete.

Stated rule (`CLAUDE.md`): both the CLI and interactive mode use the shared `do_*` functions in `commands.py`, so new command logic goes there and not in a CLI or interactive handler.

## Integration Footguns

- **A command lives in five registries.** Adding a command means a `@main.command` in `cli.py`, an entry in `INTERACTIVE_COMMANDS` in `interactive.py`, `COMMAND_HELP` and `INTERACTIVE_HELP_COMMANDS` in `cli_utils.py`, and `INTERACTIVE_COMMANDS` (a plain list) in `autocomplete.py`. No test enforces that they agree, so a missed one shows up as a command missing in interactive mode, help or tab completion.
- **Unknown first argument means a chart query.** `ImplicitChartGroup.parse_args` in `cli_utils.py` rewrites any first argument that is not a registered command into `chart <args>` (and `OAK sop` into `sop OAK`), so a mistyped command runs a chart lookup instead of erroring.
- **Charts-API code renames.** The FAA renamed the arrival chart code `STAR` to `STR`; `charts.py` maps it back at the API boundary (`tests/test_charts_chart_code.py` covers it). `approaches.py` takes STARs from CIFP and uses the charts API only for approach charts, so a STAR code rename can't reach it; its `chart_code == "IAP"` filter still could.
- **CIFP fixed-column offsets.** `cifp.py` decodes 132-column ARINC 424 records by position; `tests/conftest.py` `make_cifp_line` builds test records column by column, and `tests/test_conftest_fixture.py` checks that fields land in the expected columns. A column change in the parser needs the fixture to agree.
- **A release is published only after the tests pass.** `.github/workflows/release.yml` runs the suite on Windows, Linux and macOS through `test.yml`, which also runs on pull requests, then builds, then publishes. Concurrency is set per job: a newer push cancels older tests and builds, never a publish, which deletes the `latest` release before creating it again. The build passes its commit to `build_exe.py` in `ZOA_BUILD_COMMIT`, and the bundle carries it in `BUILD_COMMIT` beside the executable.
- **AIRAC cycle drives every download cache.** `nasr.py` and `cifp.py` key their downloads on `get_current_airac_cycle()` from `cache.py`; `tests/test_airac.py` pins the cycle computation (UTC date).
- **`lru_cache` keeps a failed load for the session.** A loader behind it that answers a failure with an empty result serves that result until the process exits, unless it says otherwise.

  The CIFP loaders (`cifp.py`, `waypoints.py`, `get_airway`) ask `ensure_cifp_data` first and cache only the part that reads its file, keyed by path, so nothing is kept without a file. After a failed download `ensure_cifp_data` waits `CIFP_RETRY_SECONDS` before the next try and says so.

  `_load_navaid_data` in `nasr.py` follows the same rule: an empty load is not kept, answers for `NAVAID_RETRY_SECONDS` or until `NAV.txt` is on disk, and is then tried again. After a failure `ZoaCompleter` asks again only while `NAV.txt` is on disk, so a keystroke never starts a second download, and an empty chart list is never cached.
- **A downloaded file is cached through `write_whole`.** The NASR, CIFP and PDF cache writers use it (`cache.py`), so a dropped download or a full disk leaves no cut file under the real name for a later run to trust.

  A PDF is cached only when `is_pdf` accepts it, and a cached copy that fails the check is downloaded again. The processed copy that opens goes through `write_processed_pdf`, which writes in place when Windows won't replace a file a viewer holds open, so a new rotation still shows.
- **Opened PDFs go through a stable link.** `commands.py` writes each processed chart or SOP PDF to `processed/<AIRAC>/` and opens it through `processed/current/<name>.pdf` (`link_stable_pdf` in `cache.py`, called via `_stable_path`), so its `file://` URL and browser history survive a cycle change. A new open path that skips `_stable_path` gets a URL that changes every cycle.
- **The prompt runs on its own thread.** Playwright's sync API holds an event loop on the main thread, so `prompt_with_history` (`input.py`) runs prompt_toolkit on another. Completers and key bindings run there too and must not call Playwright. Playwright also learns of a closed tab or browser only during a call, so `_read_command` (`interactive.py`) calls `deliver_events` after each line.
- **Import cycle between `cli.py` and `interactive.py`.** Handlers in `interactive.py` import `main` from `cli.py` lazily inside each function, because `cli.py` imports `interactive_mode` at module level; a module-level import back would be circular.
- **The installed copy of `handover.py` can never be updated by the app.** Its files under `~/.zoa-ref/versions/` (`pointer.json`, `bad/`, `run/`, the version folders and their `BUILD_COMMIT`), its variables `ZOA_REF_HANDOVER` and `ZOA_REF_START_MARKER` and its exit codes 75 and 76 are permanent.

  A change must still work with every launcher already shipped, since a new download is started by an old one.
- **`handover.py` runs before every command.** Importing anything heavy, or anything from the package, at its top slows every start. It imports `zoa_ref.cli` inside a function, so PyInstaller needs `build_exe.py`'s `--hidden-import=zoa_ref.cli`.
- **`install.py` runs before any dependency exists.** It and `run.py` use the standard library only and never import `zoa_ref`; the install stamp lives in `~/.zoa-ref/install-stamp.json` and hashes `src/`, `pyproject.toml` and `uv.lock`, so a new input to the build (a file outside `src/`) also needs adding to `source_hash`.

  `uv tool install` ignores `uv.lock`, so `install.py` exports it to `~/.zoa-ref/install-constraints.txt` and passes that as `--constraints`; without it the installed `zoa` runs newer dependencies than the tests.
- **Cross-repo parity.** The CIFP parser was aligned to YAAT's parser (`docs/plans/archive/cifp-parser-drift-from-yaat.md`); a decoder fix in one repo may need the same in the other.

## Test locations

`pytest` with `testpaths = ["tests"]` and `test_*.py` files (`pyproject.toml`). New tests go in `tests/` as `test_<area>.py`.

No test may download: an autouse fixture in `tests/conftest.py` fails one that tries, so the suite gives the same result on a fresh CI runner as on a machine with a filled cache. The `ksfo_cifp` fixture serves real KSFO records from `tests/data/cifp_ksfo.txt`, and `bearing_points` serves two fixed points.

- `tests/test_cifp_*.py`: the CIFP parser in `src/zoa_ref/cifp.py` (altitude, continuation records, fix role, fly-over, geometry, missed approach, navaids, RF arcs, route type, terminators, waypoints), built from `make_cifp_line` in `tests/conftest.py`.
- `tests/test_cifp_command.py`: the `cifp` command end to end, typed with spaces, dots and transitions, and its header line.
- `tests/test_cifp_procedure_names.py`, `tests/test_cifp_approach_types.py`: how a typed or charted name resolves to CIFP ids (`_procedure_id_prefixes`, `_parse_approach_name`), and the `cifp` command end to end.
- `tests/test_conftest_fixture.py`: the `make_cifp_line` fixture itself.
- `tests/test_nasr_awy.py`: NASR AWY parsing in `nasr.py`.
- `tests/test_nasr_download.py`: that a dropped or failed NASR download is reported and leaves no cut file.
- `tests/test_dropped_downloads.py`: that a METAR, chart, PDF or CIFP download that drops or can't be saved, or a NASR folder that can't be created, is reported without a traceback, and that the CIFP and PDF cache writers leave no cut file.
- `tests/test_completion_after_failure.py`: when a failed navaid load is tried again (`nasr.py`), that tab completion starts no second download, and that an empty chart list is not cached.
- `tests/test_cifp_after_failure.py`: that no CIFP loader keeps a failed load, when a failed download is tried again, and what a lookup says meanwhile.
- `tests/test_whole_pdfs.py`: that only real PDFs are cached, and that a chart or SOP that can't be saved opens from its URL and leaves no cut file.
- `tests/test_chart_list_retry.py`: when chart-name completion fetches a failed airport again, and that it does so in the background without printing.
- `tests/test_airways.py`: CIFP airway parsing in `airways.py`, its split into continuous segments, and the `airway` output in `display.py`.
- `tests/test_mea.py`, `tests/test_mea_route.py`, `tests/test_mea_display.py`: which segment and direction each MEA belongs to, how a typed route is read, and the SAFE, WARNING and INCOMPLETE verdicts.
- `tests/test_mea_fixes.py`: which leg and direction show a crossing or reception altitude.
- `tests/test_airac.py`: AIRAC cycle math in `cache.py`.
- `tests/test_stable_pdf_link.py`: the `processed/current/` links in `cache.py` (symlink, hardlink and copy fallbacks, dangling-link cleanup).
- `tests/test_bearing.py`, `tests/test_bearing_cli.py`: bearing and distance calculation and the `bearing` / `distance` commands through `CliRunner` on `zoa_ref.cli.main`.
- `tests/test_point_lookup.py`: the order `get_point_coordinates` (`waypoints.py`) tries navaids, airports, fixes and navaid names in.
- `tests/test_approaches_star_resolution.py`: STAR resolution from CIFP for `approaches` / `apps` (`resolve_star`), on synthetic CIFP files.
- `tests/test_approaches_star_altitude.py`: the STAR's altitude at the connecting fix in `apps`, per runway, and when it says to assign one.
- `tests/test_charts_chart_code.py`: chart-code normalisation in `charts.py`.
- `tests/test_metar_display.py`: METAR output formatting.
- `tests/test_shared_page.py`: that every lookup in `commands.py` closes the page it opened on the shared browser session, also when the fetch fails.
- `tests/test_atis_command.py`: which ATIS fetch `atis all` and `atis <airport>` make, from both front ends.
- `tests/test_terminal_escapes.py`: that the console title and terminal reset codes (`cli_utils.py`) go only to a terminal.
- `tests/test_build_exe.py`: the commit `build_exe.py` records in a build's `BUILD_COMMIT` file, and that its entry script starts in `handover.py` after `freeze_support()`.
- `tests/test_handover.py`: the hand-over in `handover.py`: which pointer and identity are accepted, what the child gets, fallback and bad marks, signals, restarts and privilege checks. A script run by the test's Python stands in for the downloaded version.
- `tests/test_install.py`: the root `install.py` (bin dir choice, source hash and install stamp, alias block upsert, the lock export and the `uv tool install` call), loaded by file path since it is not in the package.
- `tests/test_prompt_beside_browser.py`: the interactive prompt beside Playwright: what a line, Ctrl+C, a signal and an error give back, and that a closed, killed or hung browser is noticed without holding a command.
- `tests/test_playwright_bootstrap.py`: when the downloaded Chromium counts as complete (`playwright_bootstrap.py`), and that only a browser session or interactive startup asks for it. Nothing is downloaded.
- `tests/test_procedure_query.py`: section and search term parsing in `ProcedureQuery` (`procedures.py`).
- `tests/test_routes_scrape.py`: `search_routes` in `routes.py` against a local copy of the routes page's structure, in headless Chromium (skipped if Chromium isn't installed).
- Untested: the browser, interactive loop, hotkey and ICAO modules have no tests, and in `procedures.py` only the query parsing does.

## Deep docs

- [`GLOSSARY.md`](GLOSSARY.md): project-specific terms.
- [`mea-altitudes.md`](mea-altitudes.md): what `zoa mea` prints and how it reads the FAA's airway records.
- [`plans/MAIN.md`](plans/MAIN.md): the plan index.
- [`plans/auto-update-invariants.md`](plans/auto-update-invariants.md): what auto-update must always hold, including the on-disk and environment protocol of the hand-over.
- [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md): design for the NCT entry and exit route lookup.
- [`plans/archive/cifp-parser-drift-from-yaat.md`](plans/archive/cifp-parser-drift-from-yaat.md): CIFP parser parity review against YAAT, with the resolution log.
- [`../CLAUDE.md`](../CLAUDE.md): overview, install and test commands, and the parity and checkout-install rules.
- [`../.claude/rules/charts.md`](../.claude/rules/charts.md): notes on chart, SOP, approach and descent behaviour, loaded when those modules are read.
- [`../README.md`](../README.md): install and usage.
