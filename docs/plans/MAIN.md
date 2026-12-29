# Main Plan — zoa-reference-cli
<!-- plan-doc-hygiene: 2026-12-28 4bd7925 -->

Index of active and pending work. One checkbox per task; link to subplans for detail.
Fresh agents: start here, work top-down (current focus → next up → backlog).

## Current focus

### Auto-update (owner)

- [ ] **Add auto-update, opt-in.** `branch: feat/auto-update`. The owner asked for it on 2026-12-28. Design and rulings in [auto-update.md](./auto-update.md): one-shot commands say a new version exists, interactive mode downloads it quietly, and `update` switches at once.

  The mechanism is measured and chosen: a new version is unpacked beside the installed one, which starts it. Next: open `feat/auto-update` and work the design's steps in order.

### Lookup bugs from users and the web Terminal comparison

Found by comparing the web Terminal (vzoa/info-tool-web) with the CLI on 125 sample commands (inbox request 20261229-062007 from info-tool-web), and by a user's pull request. All were reproduced on `main` at 4bd7925.


- [ ] **`zoa mea` shows every minimum and maximum altitude in the data (owner).** Asked for on 2026-12-28: MOCA and any other altitude the FAA gives for an airway, such as MCA, MRA, MAA and the GNSS and DME/DME/IRU MEAs. Design, layout and column positions in [mea-altitudes.md](./mea-altitudes.md); the owner chose to print everything, always. The MEA itself, GNSS MEAs and the MOCA already print.

- [ ] **Download Chromium only when a command needs a browser (owner).** `main` in `src/zoa_ref/cli.py` calls `ensure_chromium_installed` before every command, so with no connection and no complete Chromium even `zoa mea` stops with an error. The owner ruled on 2026-12-28 that the first command that needs a browser, or the first interactive session, downloads it. Found by review of the cut-off download fix.

- [ ] **Say when a part of an airway is discontinued in `zoa mea`.** Column 106 of an `AWY1` record is `X` where the airway is discontinued after that point. `_parse_awy1_record` in `src/zoa_ref/nasr.py` ignores it, and 37 such records still carry an MEA (J70 at sequence 170, J501 at 110), so those legs print as if they could be flown. Found while planning the altitude listing.

- [ ] **A dropped FAA download ends the command in a traceback.** `_download_nasr_file` in `src/zoa_ref/nasr.py` doesn't catch a connection that breaks while the body is read (`http.client.IncompleteRead`, `ConnectionResetError`), as `ensure_cifp_data` does. Found by review of the release workflow.

### NCT route lookup

- [ ] **NCT entry and exit route lookup (`zoa xfer`, `zoa flow`).** `branch: feat/nct-xfer` (#2). Design in [nct-route-lookup.md](./nct-route-lookup.md): a reviewed data file from the NCT SOP and NCT-ZOA LOA, a terse typed lookup for use on position, a persistent flow setting and a reciprocal checker for errata.

  The owner approved the design on 2026-11-08 and asked for all seven Steps, pausing for the data review. Steps 1 to 5 are on `feat/nct-xfer` and ship with #2: the extractor, the reviewed data (rulings in `docs/plans/nct-data-rulings.md` on the branch), the core and reciprocal checker (errata in `docs/nct-errata.md`), `zoa xfer`, and `zoa flow` (896361a).

  Step 6 (the combine chain and P-ACP lines) is next, then Step 7 (the stale-source warning), beside the matching fixes below.

  The answer rules for `zoa xfer`, owner rulings included, are under "Decisions" in [nct-route-lookup.md](./nct-route-lookup.md).

  At the merge, the design's decisions move into a subsystem doc, `docs/nct-route-lookup.md`, and both plan files are archived. They stay in the plan until then, since the feature isn't on `main`. The owner confirms the merge.
  - [ ] **At the merge, add the NCT route lookup to `docs/ARCHITECTURE.md`'s Task Index.** Five runs (about $28) read 15 to 21 files before editing because no entry document names `tools/extract_nct_routes.py` or `src/zoa_ref/nct_routes.py`; one row for the extractor and one for the lookup and checker, pointing at `docs/nct-route-lookup.md`. friction d2 zoa-reference-cli (harness retro 2026-11-15).
  - [ ] **Warn when reciprocal rows spell the same item differently.** Decided and measured in [nct-matching-fixes.md](./nct-matching-fixes.md), together with the two polish items below; one brief covers all three. On `feat/nct-xfer`, `woodside SQL` prints no conflict though Woodside's `OSI Heading 110` differs from the entry table's `OSI RV 110°`, because the entry row says `SQL GPS`, which isn't the same item (`_is_candidate` in `src/zoa_ref/nct_routes.py`). The errata list both as no-reciprocal lines. Found by review of `zoa xfer`.
  - [ ] **polish: hint at quoting a multi-word target.** On `feat/nct-xfer`, `zoa xfer grove San Jose` errors with `Unknown aircraft class 'Jose'`, which doesn't say to quote `San Jose`. Found by review of `zoa xfer`.
  - [ ] **polish: limit `Monterey Runway 10` to MRY.** On `feat/nct-xfer`, any Monterey complex member finds that row, so `zoa xfer licke SNS --flow SFOE` prints it, labelled, though it isn't SNS traffic. Found by review of `zoa xfer`.
  - [ ] **Refuse a reference table with a ruled row below its end.** On `feat/nct-xfer`, `_reference_grid` in `tools/extract_nct_routes.py` checks only for text within 15 pt, so a future SOP revision whose last row has deep top padding could lose it. A ruled-row check gave no false failure on SOP v1.13. Found by review of the extractor.

## Backlog

- [ ] **polish: name the approach type and runway in the `zoa cifp` header.** It reads `SFO - I28R (APPROACH)` because `do_cifp_lookup` passes the raw id, and `get_procedure_detail` in `src/zoa_ref/cifp.py` sets the type and runway only for a typed approach name. Found while fixing names with a space.
- [ ] **Close a shared session's page in `finally`.** `do_route_lookup` and `do_atis_lookup` in `src/zoa_ref/commands.py` close the page only when nothing raises, so an unexpected error in interactive mode leaves it open. Found by the routes follow-up.
- [ ] **Replace `nest_asyncio` before Python 3.16.** `enable_nested_event_loops` in `src/zoa_ref/input.py` is the only caller of `nest_asyncio.apply()`, which calls `asyncio.get_event_loop_policy` (`nest_asyncio.py:40`, `:71`), slated for removal in 3.16.

  Interactive mode needs it: with Playwright's sync API running, `session.prompt` fails with `asyncio.run() cannot be called from a running event loop` without the patch. One way out is running the prompt on its own thread. Found when moving the call out of module import.
- [ ] **Clear the `ruff check` findings.** `uvx ruff check src tests` reports 126 findings, 39 of them auto-fixable. Examples are the `try`/`except`/`pass` blocks in `src/zoa_ref/procedures.py` (`_extract_pdf_bookmarks`, `_search_pdf_text_for_heading`, `find_text_in_section`), which hide PDF failures as "not found". Fix the auto-fixable set in its own commit, then the rest by rule. It touches nearly every file, so it runs after the items above land.
