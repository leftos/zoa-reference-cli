# Main Plan — zoa-reference-cli
<!-- plan-doc-hygiene: 2026-12-28 4bd7925 -->

Index of active and pending work. One checkbox per task; link to subplans for detail.
Fresh agents: start here, work top-down (current focus → next up → backlog).

## Current focus

### Auto-update (owner)

- [ ] **Add auto-update, opt-in.** `branch: feat/auto-update`. The owner asked for it on 2026-12-28. Design and rulings in [auto-update.md](./auto-update.md): one-shot commands say a new version exists, interactive mode downloads it quietly, and `update` switches at once.

  Next: measure how a running version can be replaced on Windows, then an invariant pass, then the steps.

### Lookup bugs from users and the web Terminal comparison

Found by comparing the web Terminal (vzoa/info-tool-web) with the CLI on 125 sample commands (inbox request 20261229-062007 from info-tool-web), and by a user's pull request. All were reproduced on `main` at 4bd7925.

- [ ] **do first: `zoa mea` attaches every MEA to the wrong segment.** NASR files an MEA under the point where a segment starts; `get_mea_for_route` in `src/zoa_ref/mea.py` reads it as the end, so `ALTAM V334 OAKEY` shows 2,500 ft where the FAA says 5,000. From info-tool-web's inbox request 20261229-062641, which checked it against CIFP on 2,529 legs.

  Border crossings carry records without a parsed fix, so their segments must stay listed.
- [ ] **do first: `zoa mea` ignores MEAs that depend on direction.** `AirwayRestriction.mea_opposite` is parsed in `src/zoa_ref/nasr.py` and never used. It differs from `mea` on 845 segments and is higher on 500, such as V1 at sequence 160: 2,100 ft one way and 5,000 the other. The record's direction text says which way each applies.

  In the same change, read the border points that have no MEA record from AWY2: on V21, V387 and V440A the segment before one names the fix beyond the border.
- [ ] **`zoa route` shows no LOA rules or real-world routes (#3).** The site now wraps two headings in their own container, so `_find_tables_after_h1` in `src/zoa_ref/routes.py` finds no table. PR #3 (jimpdx) fixes it, merges cleanly, passes its checks, and was tried against the live site: `route SFO LAX` lists 14 LOA rules and 20 real-world routes.

  Left for a follow-up on top of it: its four tests skip unless Playwright's default browser folder is filled, since they don't look in `~/.zoa-ref/browsers`; and a section whose table can't be read should say so instead of "No routes found." The page shows a heading only when it has a table, so a heading without one is always a failure.
- [ ] **Airport codes can resolve to an unrelated navaid.** `zoa descent FMG RNO` measures to the TURNO NDB in Oregon, because `get_point_coordinates` in `src/zoa_ref/waypoints.py` takes the first `search_navaids` result and that search falls back to partial names. Accept only an exact identifier or name there.
- [ ] **CIFP approach codes H and R are labelled the wrong way.** `H` is RNAV (RNP) and `R` is RNAV (GPS); `APPROACH_TYPE_CODES` and two `type_map` tables in `src/zoa_ref/cifp.py` have them swapped. "RNAV" should try both without ever mixing two approaches' legs, and the letter in `RNAV Y 28R` has to count.
- [ ] **`zoa atis all` fails outside interactive mode.** Only `_handle_atis_interactive` reads the word; move it into `do_atis_lookup` in `src/zoa_ref/commands.py`.
- [ ] **Procedures named after a two-word navaid aren't found by chart name.** `BIG SUR THREE` finds nothing where `BSR3` works. The one-word name pattern is written out four times in `src/zoa_ref/cifp.py` (`get_star_data`, `get_dp_data`, `find_matching_procedures`, `get_procedure_detail`).
- [ ] **Write console-title and terminal-reset escapes only to a terminal.** `set_console_title` and `reset_terminal_state` in `src/zoa_ref/cli_utils.py`, called from `main` in `src/zoa_ref/cli.py`, write `\x1b]0;ZOA Ref CLI\x07\x1b[?1004l` to stdout with no tty check, so the first line of any piped `zoa` command carries them. Found while testing `zoa xfer`, whose tests stub both.

### NCT route lookup

- [ ] **NCT entry and exit route lookup (`zoa xfer`, `zoa flow`).** `branch: feat/nct-xfer` (#2). Design in [nct-route-lookup.md](./nct-route-lookup.md): a reviewed data file from the NCT SOP and NCT-ZOA LOA, a terse typed lookup for use on position, a persistent flow setting and a reciprocal checker for errata.

  The owner approved the design on 2026-11-08 and asked for all seven Steps, pausing for the data review. Step 1 (extractor), Step 2 (reviewed data, rulings in `docs/plans/nct-data-rulings.md` on the branch) Step 3 (core and reciprocal checker, errata in `docs/nct-errata.md`) and Step 4 (`zoa xfer`, c801630, both install routes proved) are on `feat/nct-xfer` and ship with #2. Step 5 (`zoa flow`) is next: `resolve_xfer_flows` in `src/zoa_ref/commands.py` is the one place that swaps the assumed default for the stored setting.

  The answer rules for `zoa xfer`, owner rulings included, are under "Decisions" in [nct-route-lookup.md](./nct-route-lookup.md).

  At the merge, the design's decisions move into a subsystem doc, `docs/nct-route-lookup.md`, and both plan files are archived. They stay in the plan until then, since the feature isn't on `main`. The owner confirms the merge.
  - [ ] **At the merge, add the NCT route lookup to `docs/ARCHITECTURE.md`'s Task Index.** Five runs (about $28) read 15 to 21 files before editing because no entry document names `tools/extract_nct_routes.py` or `src/zoa_ref/nct_routes.py`; one row for the extractor and one for the lookup and checker, pointing at `docs/nct-route-lookup.md`. friction d2 zoa-reference-cli (harness retro 2026-11-15).
  - [ ] **Check the flow, complex and sector tables for a lost last row too.** On `feat/nct-xfer`, `build_grid` in `tools/extract_nct_routes.py` is also called directly for those tables (`:1608`, `:1672`), outside the check in `_handoff_grid`. Clipping the left border of the `sop_p6` complex table in a simulation dropped `Travis` with no error, since `_check_complete` tests only for empty. No table in SOP v1.13 or LOA CHG08 is known to hit this. Found by review of the extractor.
  - [ ] **Warn when reciprocal rows spell the same item differently.** On `feat/nct-xfer`, `woodside SQL` prints no conflict though Woodside's `OSI Heading 110` differs from the entry table's `OSI RV 110°`, because the entry row says `SQL GPS`, which isn't the same item (`_is_candidate` in `src/zoa_ref/nct_routes.py`). The errata list both as no-reciprocal lines. Found by review of `zoa xfer`.
  - [ ] **polish: hint at quoting a multi-word target.** On `feat/nct-xfer`, `zoa xfer grove San Jose` errors with `Unknown aircraft class 'Jose'`, which doesn't say to quote `San Jose`. Found by review of `zoa xfer`.
  - [ ] **polish: limit `Monterey Runway 10` to MRY.** On `feat/nct-xfer`, any Monterey complex member finds that row, so `zoa xfer licke SNS --flow SFOE` prints it, labelled, though it isn't SNS traffic. Found by review of `zoa xfer`.
  - [ ] **polish: bare `xfer` in interactive mode runs a chart lookup.** On `feat/nct-xfer`, `INTERACTIVE_COMMANDS` holds the prefix `"xfer "` and the query is stripped first, so `xfer` alone falls through to a chart lookup instead of printing its help. `mea` has the same shape. Found by review of `zoa xfer`.

## Backlog

- [ ] **Replace `nest_asyncio` before Python 3.16.** `enable_nested_event_loops` in `src/zoa_ref/input.py` is the only caller of `nest_asyncio.apply()`, which calls `asyncio.get_event_loop_policy` (`nest_asyncio.py:40`, `:71`), slated for removal in 3.16.

  Interactive mode needs it: with Playwright's sync API running, `session.prompt` fails with `asyncio.run() cannot be called from a running event loop` without the patch. One way out is running the prompt on its own thread. Found when moving the call out of module import.
- [ ] **Clear the `ruff check` findings.** `uvx ruff check src tests` reports 126 findings, 39 of them auto-fixable. Examples are the `try`/`except`/`pass` blocks in `src/zoa_ref/procedures.py` (`_extract_pdf_bookmarks`, `_search_pdf_text_for_heading`, `find_text_in_section`), which hide PDF failures as "not found". Fix the auto-fixable set in its own commit, then the rest by rule. It touches nearly every file, so it runs after the items above land.
