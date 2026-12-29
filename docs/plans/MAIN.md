# Main Plan — zoa-reference-cli
<!-- plan-doc-hygiene: 2026-12-28 4bd7925 -->

Index of active and pending work. One checkbox per task; link to subplans for detail.
Fresh agents: start here, work top-down (current focus → next up → backlog).

## Current focus

### Auto-update (owner)

- [ ] **Add auto-update, opt-in.** `branch: feat/auto-update` (#4). The owner asked for it on 2026-12-28. Design and rulings in [auto-update.md](./auto-update.md): one-shot commands say a new version exists, interactive mode downloads it quietly, and `update` switches at once.

  The mechanism is measured and chosen: a new version is unpacked beside the installed one, which starts it. Steps 1 (tested, uninterrupted releases that carry their commit), 2 (the rules in [auto-update-invariants.md](./auto-update-invariants.md)) and 3 (the hand-over at start) are on `feat/auto-update`, whose copy of the rules is the newer one.

  Step 4, the check and download, is next. Its rules are invariants 4 to 6, 9, 12 to 14 and 16, and "What the next steps must respect" in the branch's copy of the rules.
  - [ ] **Merge `main` into `feat/auto-update` before Step 4.** `main` has Playwright 1.66.1, so `test.yml` and `release.yml` on the branch go back from `ubuntu-24.04` to the latest Ubuntu. The `ksfo_cifp` fixture in its `tests/conftest.py` clears caches that `get_navaids` and `get_terminal_waypoints` no longer have: the cached part is now keyed by the file's path, so the clearing can go.

### NCT route lookup

- [ ] **NCT entry and exit route lookup (`zoa xfer`, `zoa flow`).** `branch: feat/nct-xfer` (#2). Design in [nct-route-lookup.md](./nct-route-lookup.md): a reviewed data file from the NCT SOP and NCT-ZOA LOA, a terse typed lookup for use on position, a persistent flow setting and a reciprocal checker for errata.

  The owner approved the design on 2026-11-08 and asked for all seven Steps, pausing for the data review. All seven are on `feat/nct-xfer` and ship with #2: the extractor, the reviewed data (rulings in `docs/nct-data-rulings.md` on the branch), the core and reciprocal checker (errata in `docs/nct-errata.md`), `zoa xfer`, `zoa flow`, the symbols, combine chains and P-ACP lines, and the warning when a downloaded SOP or LOA is not the reviewed one.

  The branch has `main` up to e89dfca merged in, so it needs one more merge before PR #2 (`cache.py`, `commands.py` and the docs changed since). Its design is in `docs/nct-route-lookup.md` there, and its suite passes. What is left is the owner's own try, asked for on 2026-12-29 and put off that day ("Not now"), and then the merge, which the owner confirms. The merge also takes this section out of the plan.

  Try it with `uv run --project X:\dev\zoa-reference-cli.wt\feat-nct-xfer zoa xfer morgan SFO J`.
  - [ ] **Owner question: should `zoa xfer` print the general rules?** The data carries SOP §1-13 and §1-15 and LOA §2 (what RV and Direct mean, who has control for turns and descent), and the design said an answer must apply them. No answer prints them today.

## Backlog

- [ ] **Fail a browser test on the builder when its Chromium is missing.** The 12 tests in `tests/test_routes_scrape.py`, and those beside the prompt, skip without a word, so a run there can pass with them unrun. Skip only on a developer's own machine. Suggested by gate (GATE-1412).
- [ ] **Replace `nest_asyncio` before Python 3.16.** `enable_nested_event_loops` in `src/zoa_ref/input.py` is the only caller of `nest_asyncio.apply()`, which calls `asyncio.get_event_loop_policy` (`nest_asyncio.py:40`, `:71`), slated for removal in 3.16.

  Interactive mode needs it: with Playwright's sync API running, `session.prompt` fails with `asyncio.run() cannot be called from a running event loop` without the patch. One way out is running the prompt on its own thread. Found when moving the call out of module import.
- [ ] **Clear the `ruff check` findings.** `uvx ruff check src tests` reports 126 findings, 39 of them auto-fixable. Examples are the `try`/`except`/`pass` blocks in `src/zoa_ref/procedures.py` (`_extract_pdf_bookmarks`, `_search_pdf_text_for_heading`, `find_text_in_section`), which hide PDF failures as "not found". Fix the auto-fixable set in its own commit, then the rest by rule. It touches nearly every file, so it runs after the items above land.
