# Main Plan — zoa-reference-cli
<!-- plan-doc-hygiene: 2026-12-28 4bd7925 -->

Index of active and pending work. One checkbox per task; link to subplans for detail.
Fresh agents: start here, work top-down (current focus → next up → backlog).

## Current focus

### Auto-update (owner)

- [ ] **Add auto-update, opt-in.** `branch: feat/auto-update` (#4). The owner asked for it on 2026-12-28. Design and rulings in [auto-update.md](./auto-update.md): one-shot commands say a new version exists, interactive mode downloads it quietly, and `update` switches at once.

  The mechanism is measured and chosen: a new version is unpacked beside the installed one, which starts it. Steps 1 (tested, uninterrupted releases that carry their commit) and 2 (the rules in [auto-update-invariants.md](./auto-update-invariants.md)) are done, step 1 on `feat/auto-update`. Step 3, the hand-over at start, is built and waits for one fix round: the `wip:` commit on `auto-update-step3`, with the review's findings and the decisions in `docs/plans/auto-update-step3-fixes.md` there.

## Backlog

- [ ] **Take the NCT lookup further.** Ideas kept from its design, none settled: look up by callsign through the VATSIM data feed, naming who is online in a combine chain; trace a whole flight through NCT and out to ZOA; print sector cards or practice drills from the same data; read the sector shapes from the SOP's diagrams, to name the first sector entered. What the lookup does today is in [`../nct-route-lookup.md`](../nct-route-lookup.md).
- [ ] **Forget a failed CIFP load instead of keeping it for the session.** One dropped CIFP download makes fixes, airports and procedures look unknown until an interactive session restarts, because the `lru_cache`d loaders keep the empty result: `waypoints.py` (three loaders), `cifp.py` (`get_navaids` and the other cached readers) and `get_airway` in `airways.py`, which also keeps an airway built without its navaids. Chart-name completion has the same fault: `ChartListCache` fetches each airport once, at startup.

  `_load_navaid_data` in `nasr.py` shows the rule to follow: keep only a good load, and try a failed one again after a minute or once the file exists. Found by review of the dropped-download fix.
- [ ] **Keep only whole, real PDFs in the chart and SOP caches.** The processed copies are still written straight to their final path (`open_procedure_pdf` in `commands.py`, `download_and_merge_pdfs` and `download_and_rotate_pdf` in `charts.py`), so a full disk ends in a traceback and leaves a cut PDF.

  `download_pdf` in `charts.py` and `_download_pdf` in `procedures.py` also cache any reply for the whole cycle, an HTML error page included: check for a PDF first. Found by review of the dropped-download fix.
- [ ] **Upgrade Playwright so Linux users on Ubuntu 26.04 get a browser.** The locked Playwright 1.60.0 refuses to install Chromium there (`Playwright does not support chromium on ubuntu26.04-x64`), so every command that needs a browser fails. The CI is pinned to `ubuntu-24.04` in `.github/workflows/test.yml` and `release.yml` on `feat/auto-update` for the same reason; unpin it with the upgrade. The Mac builder needs the new Chromium installed, or its browser tests skip without a word. Found by the first CI run of PR #4.
- [ ] **Replace `nest_asyncio` before Python 3.16.** `enable_nested_event_loops` in `src/zoa_ref/input.py` is the only caller of `nest_asyncio.apply()`, which calls `asyncio.get_event_loop_policy` (`nest_asyncio.py:40`, `:71`), slated for removal in 3.16.

  Interactive mode needs it: with Playwright's sync API running, `session.prompt` fails with `asyncio.run() cannot be called from a running event loop` without the patch. One way out is running the prompt on its own thread. Found when moving the call out of module import.
- [ ] **Clear the `ruff check` findings.** `uvx ruff check src tests` reports 126 findings, 39 of them auto-fixable. Examples are the `try`/`except`/`pass` blocks in `src/zoa_ref/procedures.py` (`_extract_pdf_bookmarks`, `_search_pdf_text_for_heading`, `find_text_in_section`), which hide PDF failures as "not found". Fix the auto-fixable set in its own commit, then the rest by rule. It touches nearly every file, so it runs after the items above land.
