# zoa-reference-cli — architecture

A Python CLI (`zoa`) for quick lookups against ZOA's Reference Tool (charts, routes, ATIS, ICAO codes, SOPs) plus FAA CIFP and NASR data (procedures, navaids, airways). One package, `src/zoa_ref/`, in four layers: entry points (`cli.py`, `interactive.py`), shared command implementations (`commands.py`, `display.py`), feature modules (charts, procedures, routes, approaches, and so on) and a data layer (`cifp.py`, `nasr.py`, `cache.py`, `config.py`).

The rule that shapes it: command logic lives once in `commands.py`, and both the Click CLI and the interactive loop call it, so the two front ends stay at parity. `cache.py` and `config.py` sit at the bottom and are AIRAC-cycle aware (28-day cycles); the data modules download once per cycle and cache under `~/.zoa-ref/`.

## Task Index

| Task | Files, in order | Deep doc |
|---|---|---|
| Add or change a command | `src/zoa_ref/commands.py` (the `do_*` function) → `src/zoa_ref/cli.py` (Click command) → `src/zoa_ref/interactive.py` (`_handle_*_interactive` and the `INTERACTIVE_COMMANDS` registry) → `src/zoa_ref/cli_utils.py` (`COMMAND_HELP`, `INTERACTIVE_HELP_COMMANDS`) → `src/zoa_ref/autocomplete.py` (`INTERACTIVE_COMMANDS`) | `CLAUDE.md` (Key Patterns) |
| Change chart lookup or name matching | `src/zoa_ref/charts.py` (`ChartQuery.parse`) → `src/zoa_ref/fuzzy.py` → `src/zoa_ref/commands.py` (`do_chart_lookup`, `do_list_charts`) → `tests/test_charts_chart_code.py` | [`../.claude/rules/charts.md`](../.claude/rules/charts.md) |
| Fix a CIFP (ARINC 424) parsing bug | `src/zoa_ref/cifp.py` → `tests/conftest.py` (`make_cifp_line`) → the matching `tests/test_cifp_*.py` | [`plans/archive/cifp-parser-drift-from-yaat.md`](plans/archive/cifp-parser-drift-from-yaat.md) |
| Change the `cifp` or `uses` output | `src/zoa_ref/commands.py` (`do_cifp_lookup`, `do_uses_lookup`) → `src/zoa_ref/display.py` → `src/zoa_ref/cifp.py` | none |
| Change navaid or airway data | `src/zoa_ref/nasr.py` → `src/zoa_ref/navaids.py` → `src/zoa_ref/airways.py` → `tests/test_nasr_awy.py`, `tests/test_airways.py`, `tests/test_completion_after_failure.py` | none |
| Change the `mea` lookup | `src/zoa_ref/mea_route.py` (how a typed route is read) → `src/zoa_ref/mea.py` (which altitudes apply along a segment) → `src/zoa_ref/mea_fixes.py` (crossing and reception altitudes at a fix) → `src/zoa_ref/nasr.py` (`load_airway_data`) → `src/zoa_ref/display.py` (`display_mea`) → `tests/test_mea.py`, `tests/test_mea_route.py`, `tests/test_mea_fixes.py`, `tests/test_mea_display.py` | [`mea-altitudes.md`](mea-altitudes.md) |
| Change fix coordinates, `distance` or `bearing` | `src/zoa_ref/waypoints.py` → `src/zoa_ref/distance.py` → `tests/test_bearing.py`, `tests/test_bearing_cli.py` | none |
| Change `approaches` / `apps` | `src/zoa_ref/approaches.py` → `src/zoa_ref/commands.py` (`do_approaches_lookup`) → `src/zoa_ref/cifp.py` (`get_star_data`, `get_all_stars`) → `tests/test_approaches_star_resolution.py` | [`../.claude/rules/charts.md`](../.claude/rules/charts.md) |
| Change SOP / procedure lookup | `src/zoa_ref/procedures.py` (`ProcedureQuery.parse`) → `src/zoa_ref/cache.py` (PDF and heading caches) → `src/zoa_ref/commands.py` → `tests/test_procedure_query.py` | none |
| Change METAR, ATIS or ICAO lookups | `src/zoa_ref/metar.py`, `src/zoa_ref/atis.py`, `src/zoa_ref/icao.py` → `src/zoa_ref/display.py` → `tests/test_metar_display.py`, `tests/test_dropped_downloads.py` | none |
| Change AIRAC-cycle caching | `src/zoa_ref/cache.py` → `src/zoa_ref/config.py` → `tests/test_airac.py`, `tests/test_dropped_downloads.py` | none |
| Change browser handling or the hotkey | `src/zoa_ref/browser.py` → `src/zoa_ref/playwright_bootstrap.py` → `src/zoa_ref/hotkey.py` → `src/zoa_ref/cli_utils.py` (`open_in_browser`) | none |
| Change interactive tab completion | `src/zoa_ref/autocomplete.py` (`ZoaCompleter`) → `src/zoa_ref/completers.py` → `tests/test_completion_after_failure.py` | none |
| Change constants, URLs or cache paths | `src/zoa_ref/config.py` | none |
| Change the standalone build or release | `build_exe.py` → `.github/workflows/release.yml` → `src/zoa_ref/playwright_bootstrap.py` | none |
| Prove an install route ships the data file | `pyproject.toml` (package data) → `build_exe.py` (`--add-data`) → run `zoa xfer morgan SFO J` from a built wheel and from the frozen exe, which needs no browser | none |
| Change the checkout install or `run.py` | `install.py` (`ensure_installed`, `choose_bin_dir`, `offer_aliases`) → `run.py` → `tests/test_install.py` | [`../README.md`](../README.md) (From a checkout) |
| Change how NCT handoff data is drafted from the PDFs | `tools/extract_nct_routes.py` (`capture_pdf`, then `normalize`) → `tests/test_extract_nct_routes.py` → `tests/fixtures/nct_extract/` | [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md) |
| Correct a value in the NCT data, or review a new SOP or LOA version | `tools/nct_corrections.json` → `tools/apply_nct_review.py` (`--sop`, `--loa`: the PDFs as downloaded) → `src/zoa_ref/data/nct_routes.json` → `tests/test_apply_nct_review.py`, `tests/test_nct_routes_data.py` | [`plans/nct-data-rulings.md`](plans/nct-data-rulings.md) |
| Tell whether a source PDF changed, or stamp a new version | `src/zoa_ref/data/nct_routes.json` (`source`) → `tools/apply_nct_review.py` (`stamp_source`) → `src/zoa_ref/cache.py` (`get_newest_procedure_pdf`) → `src/zoa_ref/nct_routes.py` (`stale_documents`) → `src/zoa_ref/commands.py` (`_stale_document_notices`) → `tests/test_nct_stale_source.py` | [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md) |
| Change which NCT rows apply under a flow, or how conflicts are judged | `src/zoa_ref/nct_routes.py` → `tests/test_nct_routes.py` | [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md) |
| Change what `zoa xfer` answers or how it prints | `src/zoa_ref/nct_routes.py` (`lookup`) → `src/zoa_ref/display.py` (`format_xfer_line`, `display_xfer`) → `src/zoa_ref/commands.py` (`do_xfer_lookup`, `_printed_answer`) → the five command registries → `tests/test_nct_xfer.py`, `tests/test_nct_pacp.py` | [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md) |
| Change how the NCT flows are stored, shown or set (`zoa flow`) | `src/zoa_ref/flow_setting.py` → `src/zoa_ref/commands.py` (`do_flow`, `resolve_xfer_flows`) → `tests/test_flow_setting.py`, `tests/test_flow_setting_lock.py` | none |
| Regenerate the NCT errata list | `tools/check_nct_reciprocals.py` → `tools/nct_errata_known.md` (the hand-found items) → `docs/nct-errata.md` (generated) → `tests/test_check_nct_reciprocals.py` | [`nct-errata.md`](nct-errata.md) |

## Layers

Modules are flat in `src/zoa_ref/`; the import graph below was read from the `from zoa_ref.X import` and `from .X import` statements.

- **Entry points** (`cli.py`, `interactive.py`): `cli.py` holds the Click group (`main`, with `ImplicitChartGroup` from `cli_utils.py` so `zoa OAK CNDEL5` becomes a chart lookup) and one command per feature. `interactive.py` holds the prompt loop, `_handle_*_interactive` handlers and the `INTERACTIVE_COMMANDS` prefix registry. Both delegate to `commands.py`. `interactive.py` imports `main` from `cli.py` inside each handler, and `cli.py` imports `interactive` at module level.
- **Shared commands and output** (`commands.py`, `display.py`): `commands.py` owns the `do_*` implementations for both front ends and imports nearly every feature module. `display.py` formats every result type and imports the feature modules for their types only.
- **CLI support** (`cli_utils.py`, `input.py`, `autocomplete.py`, `completers.py`): help text (`COMMAND_HELP`), `InteractiveContext`, browser preference, prompt session and history, tab completion. `autocomplete.py` and `completers.py` reach into `commands.py`, `charts.py`, `procedures.py`, `navaids.py`, `nasr.py`, `atis.py` and `cache.py`.
- **Feature modules** (`charts.py`, `procedures.py`, `routes.py`, `atis.py`, `metar.py`, `icao.py`, `positions.py`, `scratchpads.py`, `frequency.py`, `descent.py`, `distance.py`, `mea.py`, `mea_fixes.py`, `mea_route.py`, `approaches.py`, `airways.py`, `fuzzy.py`, `nct_routes.py`, `flow_setting.py`): one lookup each, apart from `flow_setting.py`.

  `flow_setting.py` stores the NCT flows per area with the time each was set; it imports `config.py` and `nct_routes.py`.

  `nct_routes.py` is the core over the reviewed NCT handoff data. It decides which rows apply under the active flows (`applicable_rows`, `rows_for`, `row_applies`, `VALID_FLOW_SETS`).

  It also decides which rows are reciprocal or in conflict (`find_reciprocals`, `conflicts`, `conflicts_by_row`, `conflicts_in_file`), pairing two printings of one item by `pairing_key` where a lookup matches by `item_key`, and `lookup` answers an `XferQuery` with an `XferAnswer`: the rows that match the target, with a catch-all row answering only for the classes no named row covers. `do_xfer_lookup` in `commands.py` is the one command that calls `lookup`, as `zoa xfer`; `display.py` prints the answer (`format_xfer_line`, `display_xfer`).

  `stale_documents` in `nct_routes.py`, which imports `cache.py` for it, lists the source documents whose newest cached PDF differs from the data's source stamp, and `do_xfer_lookup` prints a line for each.

  `charts.py` uses the charts API and `pypdf`; `procedures.py` extracts SOP PDF text. `approaches.py` reads both `charts.py` and `cifp.py`; `charts.py` in turn imports `approaches.py`, `cifp.py`, `fuzzy.py` and `navaids.py`.
- **Browser** (`browser.py`, `playwright_bootstrap.py`, `hotkey.py`): `BrowserSession` wraps Playwright's sync API; `playwright_bootstrap.py`, called from `BrowserSession.start` and from interactive startup, points Playwright at `~/.zoa-ref/browsers` and downloads Chromium there when a browser folder lacks Playwright's `INSTALLATION_COMPLETE` file; `hotkey.py` is Windows-only (ctypes) global-hotkey focus management.
- **Data** (`cifp.py`, `nasr.py`, `navaids.py`, `waypoints.py`): `cifp.py` downloads and parses FAA CIFP; `nasr.py` downloads and parses NASR (navaids, airways); `navaids.py` re-exports navaid functions from `nasr.py` and adds aliasing; `waypoints.py` builds coordinate lookups from CIFP and navaids. `cifp.py` imports `cache.py` and `navaids.py`; `nasr.py` imports `cache.py`.
- **Foundation** (`cache.py`, `config.py`): `config.py` holds constants (cache dir, TTL, base URLs) and imports nothing from the package. `cache.py` imports only `config.py` and owns AIRAC math (`AIRAC_EPOCH`, `get_current_airac_cycle`), the per-cycle caches and `write_whole`, which gives a file its real name only when it is complete.

Stated rule (`CLAUDE.md`): both the CLI and interactive mode use the shared `do_*` functions in `commands.py`, so new command logic goes there and not in a CLI or interactive handler.

- **Dev tools** (`tools/`): scripts that are not part of the package and don't ship. `tools/extract_nct_routes.py` drafts NCT handoff data from the SOP and LOA PDFs, using `pdfplumber` from the `extract` dependency group: `uv run --group extract python tools/extract_nct_routes.py --sop <pdf> --loa <pdf> --out <json>`. `tools/apply_nct_review.py` applies `tools/nct_corrections.json` to that draft and writes the reviewed `src/zoa_ref/data/nct_routes.json`.

  The applier's `--sop` and `--loa` take the reviewed PDFs as downloaded, named by their file id, from `~/.zoa-ref/cache/procedures/pdfs/<cycle>/`, and it records each one's file id and SHA-256 in `source`.

  `tools/check_nct_reciprocals.py` writes the errata list, `docs/nct-errata.md`, from that data and `tools/nct_errata_known.md`: `uv run python tools/check_nct_reciprocals.py [--out PATH]`. It prints one summary line and exits 0 even when it finds mismatches. `nct_routes.py` judges each pair; the tool aggregates and renders that, and its one judgement of its own pairs the lines `nct_routes.py` left uncovered into two-receiver claims. Nothing in `src/zoa_ref/` may import from `tools/`.

## Integration Footguns

- **NCT corrections are bound to one draft.** `tools/nct_corrections.json` opens with an `expect_draft` hash, so any change to the extractor's output fails `tools/apply_nct_review.py` until the draft is reviewed again and the hash updated. A new document version needs that review; `docs/plans/nct-data-rulings.md` is its starting point.
- **The source stamp hashes the PDF as downloaded.** `stale_documents` and `tools/apply_nct_review.py` use the files under `procedures/pdfs/<cycle>/`; the renamed copies under `processed/` are rewritten and never match.
- **The errata list is generated and compared byte for byte.** `docs/nct-errata.md` is never edited by hand, and `tests/test_check_nct_reciprocals.py` fails when it is stale. A change to `src/zoa_ref/data/nct_routes.json`, to the matching in `nct_routes.py` or to `tools/nct_errata_known.md` needs `tools/check_nct_reciprocals.py` rerun.
- **`rows_for` needs every row.** It decides which tables a specific flow displaces from the rows it is given, so passing it a pre-filtered list changes the answer. A lookup narrows with `applicable_rows` over all rows and filters by sector, destination or class afterwards, and judges a row's conflicts with `conflicts_in_file`, which reads the whole packaged file for the same reason.
- **Piped output is UTF-8.** NCT rows print arrows that a legacy code page can't encode, so `main` in `cli.py` calls `_use_utf8_output` to reconfigure stdout and stderr for every command.
- **A data file ships two ways.** Anything under `src/zoa_ref/data/` needs `[tool.setuptools.package-data]` in `pyproject.toml` for the wheel and the `--add-data` argument in `build_exe.py` for the standalone build.
- **The NCT extractor lists its non-handoff pages.** `SOP_NON_HANDOFF_PAGES` and `LOA_NON_HANDOFF_PAGES` in `tools/extract_nct_routes.py` name the pages whose ruled grids are not handoff tables, and any other unrecognised grid fails the run. A new document version with shifted pages fails until a person checks those pages and updates the lists.
- **A command lives in five registries.** Adding a command means a `@main.command` in `cli.py`, an entry in `INTERACTIVE_COMMANDS` in `interactive.py`, `COMMAND_HELP` and `INTERACTIVE_HELP_COMMANDS` in `cli_utils.py`, and `INTERACTIVE_COMMANDS` (a plain list) in `autocomplete.py`. No test enforces that they agree, so a missed one shows up as a command missing in interactive mode, help or tab completion.

  An `INTERACTIVE_COMMANDS` prefix ending in a space also matches its word typed alone (`match_command` in `interactive.py`), so its handler has to print something for empty arguments.
- **The flows file is read and replaced under one lock.** Every read and replace of `nct_flows.json` goes through `flow_setting.py`, which holds an operating-system lock on `nct_flows.lock`, since several copies of `zoa` can run at once.

  A change holds the lock from its read to its replace (`change_flow_setting`); a lookup reads without it when it can't be had (`load_flow_setting`).
- **`_printed_answer` repeats what `display.py` prints.** A lookup names an assumed area only when another flow there changes the printed answer, which `_printed_answer` in `commands.py` judges from `format_xfer_line`, the mismatch fields and `format_pacp_lines`.

  A change to what `_display_xfer_mismatch` or `display_xfer` prints needs the same change there.
- **Unknown first argument means a chart query.** `ImplicitChartGroup.parse_args` in `cli_utils.py` rewrites any first argument that is not a registered command into `chart <args>` (and `OAK sop` into `sop OAK`), so a mistyped command runs a chart lookup instead of erroring.
- **Charts-API code renames.** The FAA renamed the arrival chart code `STAR` to `STR`; `charts.py` maps it back at the API boundary (`tests/test_charts_chart_code.py` covers it). `approaches.py` takes STARs from CIFP and uses the charts API only for approach charts, so a STAR code rename can't reach it; its `chart_code == "IAP"` filter still could.
- **CIFP fixed-column offsets.** `cifp.py` decodes 132-column ARINC 424 records by position; `tests/conftest.py` `make_cifp_line` builds test records column by column, and `tests/test_conftest_fixture.py` checks that fields land in the expected columns. A column change in the parser needs the fixture to agree.
- **AIRAC cycle drives every download cache.** `nasr.py` and `cifp.py` key their downloads on `get_current_airac_cycle()` from `cache.py`; `tests/test_airac.py` pins the cycle computation (UTC date).
- **`lru_cache` keeps a failed load for the session.** A loader behind it that answers a failure with an empty result serves that result until the process exits, unless it says otherwise.

  `_load_navaid_data` in `nasr.py` is the pattern: an empty load is not kept, answers for `NAVAID_RETRY_SECONDS` or until `NAV.txt` is on disk, and is then tried again. After a failure `ZoaCompleter` asks again only while `NAV.txt` is on disk, so a keystroke never starts a second download, and an empty chart list is never cached.
- **A downloaded file is cached through `write_whole`.** The NASR, CIFP and PDF cache writers use it (`cache.py`), so a dropped download or a full disk leaves no cut file under the real name for a later run to trust.
- **Opened PDFs go through a stable link.** `commands.py` writes each processed chart or SOP PDF to `processed/<AIRAC>/` and opens it through `processed/current/<name>.pdf` (`link_stable_pdf` in `cache.py`, called via `_stable_path`), so its `file://` URL and browser history survive a cycle change. A new open path that skips `_stable_path` gets a URL that changes every cycle.
- **Import cycle between `cli.py` and `interactive.py`.** Handlers in `interactive.py` import `main` from `cli.py` lazily inside each function, because `cli.py` imports `interactive_mode` at module level; a module-level import back would be circular.
- **`install.py` runs before any dependency exists.** It and `run.py` use the standard library only and never import `zoa_ref`; the install stamp lives in `~/.zoa-ref/install-stamp.json` and hashes `src/`, `pyproject.toml` and `uv.lock`, so a new input to the build (a file outside `src/`) also needs adding to `source_hash`.

  `uv tool install` ignores `uv.lock`, so `install.py` exports it to `~/.zoa-ref/install-constraints.txt` and passes that as `--constraints`; without it the installed `zoa` runs newer dependencies than the tests.
- **Cross-repo parity.** The CIFP parser was aligned to YAAT's parser (`docs/plans/archive/cifp-parser-drift-from-yaat.md`); a decoder fix in one repo may need the same in the other.

## Test locations

`pytest` with `testpaths = ["tests"]` and `test_*.py` files (`pyproject.toml`). New tests go in `tests/` as `test_<area>.py`.

- `tests/test_cifp_*.py`: the CIFP parser in `src/zoa_ref/cifp.py` (altitude, continuation records, fix role, fly-over, geometry, missed approach, navaids, RF arcs, route type, terminators, waypoints), built from `make_cifp_line` in `tests/conftest.py`.
- `tests/test_cifp_command.py`: the `cifp` command end to end, typed with spaces, dots and transitions, and its header line.
- `tests/test_cifp_procedure_names.py`, `tests/test_cifp_approach_types.py`: how a typed or charted name resolves to CIFP ids (`_procedure_id_prefixes`, `_parse_approach_name`), and the `cifp` command end to end.
- `tests/test_conftest_fixture.py`: the `make_cifp_line` fixture itself.
- `tests/test_nasr_awy.py`: NASR AWY parsing in `nasr.py`.
- `tests/test_nasr_download.py`: that a dropped or failed NASR download is reported and leaves no cut file.
- `tests/test_dropped_downloads.py`: that a METAR, chart, PDF or CIFP download that drops or can't be saved, or a NASR folder that can't be created, is reported without a traceback, and that the CIFP and PDF cache writers leave no cut file.
- `tests/test_completion_after_failure.py`: when a failed navaid load is tried again (`nasr.py`), that tab completion starts no second download, and that an empty chart list is not cached.
- `tests/test_airways.py`: CIFP airway parsing in `airways.py`, its split into continuous segments, and the `airway` output in `display.py`.
- `tests/test_mea.py`, `tests/test_mea_route.py`, `tests/test_mea_display.py`: which segment and direction each MEA belongs to, how a typed route is read, and the SAFE, WARNING and INCOMPLETE verdicts.
- `tests/test_mea_fixes.py`: which leg and direction show a crossing or reception altitude.
- `tests/test_airac.py`: AIRAC cycle math in `cache.py`.
- `tests/test_stable_pdf_link.py`: the `processed/current/` links in `cache.py` (symlink, hardlink and copy fallbacks, dangling-link cleanup).
- `tests/test_bearing.py`, `tests/test_bearing_cli.py`: bearing and distance calculation and the `bearing` / `distance` commands through `CliRunner` on `zoa_ref.cli.main`.
- `tests/test_point_lookup.py`: the order `get_point_coordinates` (`waypoints.py`) tries navaids, airports, fixes and navaid names in.
- `tests/test_approaches_star_resolution.py`: STAR resolution from CIFP for `approaches` / `apps` (`resolve_star`), on synthetic CIFP files.
- `tests/test_charts_chart_code.py`: chart-code normalisation in `charts.py`.
- `tests/test_metar_display.py`: METAR output formatting.
- `tests/test_shared_page.py`: that every lookup in `commands.py` closes the page it opened on the shared browser session, also when the fetch fails.
- `tests/test_atis_command.py`: which ATIS fetch `atis all` and `atis <airport>` make, from both front ends.
- `tests/test_terminal_escapes.py`: that the console title and terminal reset codes (`cli_utils.py`) go only to a terminal.
- `tests/test_install.py`: the root `install.py` (bin dir choice, source hash and install stamp, alias block upsert, the lock export and the `uv tool install` call), loaded by file path since it is not in the package.
- `tests/test_input_nested_loops.py`: that importing `input.py` leaves asyncio unpatched and interactive startup patches it before any browser.
- `tests/test_playwright_bootstrap.py`: when the downloaded Chromium counts as complete (`playwright_bootstrap.py`), and that only a browser session or interactive startup asks for it. Nothing is downloaded.
- `tests/test_procedure_query.py`: section and search term parsing in `ProcedureQuery` (`procedures.py`).
- `tests/test_routes_scrape.py`: `search_routes` in `routes.py` against a local copy of the routes page's structure, in headless Chromium (skipped if Chromium isn't installed).
- `tests/test_extract_nct_routes.py`: the dev-only `tools/extract_nct_routes.py`, loaded by file path, fed saved page captures from `tests/fixtures/nct_extract/` so it needs neither the PDFs nor `pdfplumber`.
- `tests/test_apply_nct_review.py`: the corrections applier, its guards and its source stamp, on small synthetic drafts and PDFs.
- `tests/test_nct_routes_data.py`: the committed `src/zoa_ref/data/nct_routes.json` against the owner's rulings and values typed from the pages.
- `tests/test_nct_pacp.py`: which P-ACP lines an `xfer` answer counts, and how `--pacp` prints them.
- `tests/test_nct_routes.py`: the core in `nct_routes.py` (which rows apply under each flow set, specific-flow displacement, reciprocals and conflicts).
- `tests/test_nct_xfer.py`: `zoa xfer`: target matching, catch-all and airport-filed rows, flow assumption, and the output lines.
- `tests/test_nct_stale_source.py`: the `xfer` lines about a downloaded SOP or LOA that differs from the reviewed one. The autouse `nct_pdfs_dir` fixture in `tests/conftest.py` keeps every test away from the real PDF cache.
- `tests/test_flow_setting.py`: the stored flows in `flow_setting.py`, the `flow` command and the flow notices of `xfer`. The `nct_flows_file` fixture in `tests/conftest.py` keeps every test away from the real setting.
- `tests/test_flow_setting_lock.py`: the lock around the flows file; it exercises the lock of the platform it runs on, so the Windows lock needs Windows.
- `tests/test_interactive_args.py`: option parsing in interactive mode (`parse_interactive_args`) and what `xfer` and `flow` refuse.
- `tests/test_interactive_dispatch.py`: how the interactive loop finds a command's handler (`match_command`).
- `tests/test_check_nct_reciprocals.py`: the errata tool, including that the committed `docs/nct-errata.md` is current.
- Untested: the browser, hotkey and ICAO modules have no tests, in the interactive loop only command dispatch and argument handling do, and in `procedures.py` only the query parsing does.

## Deep docs

- [`GLOSSARY.md`](GLOSSARY.md): project-specific terms.
- [`mea-altitudes.md`](mea-altitudes.md): what `zoa mea` prints and how it reads the FAA's airway records.
- [`plans/MAIN.md`](plans/MAIN.md): the plan index.
- [`plans/nct-route-lookup.md`](plans/nct-route-lookup.md): design for the NCT entry and exit route lookup.
- [`plans/nct-data-rulings.md`](plans/nct-data-rulings.md): the owner's rulings on the NCT data, the starting point for reviewing a new document version.
- [`nct-errata.md`](nct-errata.md): generated list of NCT SOP and LOA cells that disagree with their reciprocal, rows with no reciprocal and the items found by hand.
- [`plans/archive/cifp-parser-drift-from-yaat.md`](plans/archive/cifp-parser-drift-from-yaat.md): CIFP parser parity review against YAAT, with the resolution log.
- [`../CLAUDE.md`](../CLAUDE.md): overview, install and test commands, and the parity and checkout-install rules.
- [`../.claude/rules/charts.md`](../.claude/rules/charts.md): notes on chart, SOP, approach and descent behaviour, loaded when those modules are read.
- [`../README.md`](../README.md): install and usage.
