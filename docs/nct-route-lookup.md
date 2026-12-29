# NCT route lookup

`zoa xfer` answers one question for a controller on position: given a sector, the active flows, an aircraft class and a destination or route, which handoff row of the NCT SOP or the NCT-ZOA LOA applies. `zoa flow` holds the active flows. The reviewed data's known discrepancies are listed in [nct-errata.md](nct-errata.md), and the rulings behind the data in [nct-data-rulings.md](nct-data-rulings.md).

The core is `src/zoa_ref/nct_routes.py`, the stored flows are `flow_setting.py`, the commands are `do_xfer_lookup` and `do_flow` in `commands.py`, and the printing is in `display.py`.

## Why it exists

The documents are not organized the way a controller asks the question.

- The SOP files rows by sector, then flow, then neighbouring sector, and prints each handoff twice: as an exit in one sector and an entry in the next.
- The LOA (Attachment 3) files rows by ZOA sector and geography.
- The vocabulary shifts between them: the SOP's "Napa CX" is the LOA's "Wine Country", and "San Jose CX" needs SOP §1-4 to know which airports it holds.
- Some airports have their own SOP sections in only a few sectors, and elsewhere appear in row labels.

So the lookup is terse and typed, works offline, and every answer is a real row with its SOP or LOA section and page. No language model writes an answer: a confidently wrong altitude is worse than a slow search.

## What a query reads

`zoa xfer <sector> <target> [class]` reads the rows out of the sector: its exit rows and its LOA departures. `--entry` reads the rows into it: its entry rows and LOA arrivals. The sector `zoa` is the LOA's ZOA side, giving LOA arrivals, or LOA departures with `--entry`.

A sector that no row names, or a class that no row carries, is refused with the known names, since a typo is not a lack of instructions. A target of more than one word has to be quoted, and the unknown-class error says so.

### Which rows apply under a flow?

A row has `table_flows`, from its table's title, and `flows`, from its label or destination. It applies when each of the two is empty or names an active flow. `flow_parents` in the data makes SFO10 and SFO19 subsets of SFOE, and OAKE and SJCE subsets of SFOW. `rows_for` then narrows the rows that apply, over the whole file.

- **Tables are overrides, not exhaustive.** A table of any flow lists only what needs overriding where "en route, any altitude" doesn't work. When no row applies, the answer says to hand off en route at any altitude, and nothing falls back to another flow's table.
- **An OAKE or SJCE table replaces the sector's SFOW table**, per direction, when the sector has such a table and the flow is active.
- **Otherwise a row of an active specific flow replaces the row of its parent or of a sibling**, when both share the sector, direction, departure airports and qualifiers, and the specific rows cover every item and class of the replaced one. The two may name different receiving sectors.
- **SFO10 and SFO19 replace only row by row, never a whole table**, because their SOP sections hold a few rows and the rest of the SFOE rows keep answering.
- **Plain SFOE does not say which runway**, so SFOE, SFO10 and SFO19 rows all apply and each line names its row's flow. Under plain SFOW, OAKE and SJCE rows don't apply, since SFOW alone means OAK and SJC run west.
- **A complex and its airports narrow by what was asked.** When a specific flow's row names the asked airport and a row for its complex would be replaced by it, the complex row is dropped. Another airport of the complex still gets the complex row, since the specific row says nothing about it, and asking for the complex itself prints both.

### What does a target match?

A target matches a destination, route, qualifier or, on the LOA's `zoa --entry` side, a departure airport. Matching is by whole words, ignoring case and filler words, so a fix finds a cell that lists several fixes. A target of several words matches them in a row. A four-letter `K` identifier also matches without the `K`, and `Rwy` equals `Runway`.

A destination also reaches rows through complexes. An airport matches rows naming its complex, by `CX` name, alias or bare name, and rows saying `Landing NCT`. A complex, typed by name or alias, matches rows naming it or any of its airports, and `Landing NCT`.
A qualifier starting `Except` or `Excluding` never names a target. One starting `Except` also removes its row for the target it names, only while the flow it mentions, if any, is chosen.

**Monterey Runway 10 answers only for MRY and for the complex itself.** The place name is a constant in `nct_routes.py` (`_NAMESAKES`), because the runway is MRY's although other airports belong to the Monterey complex. Renaming the data item to `MRY Runway 10` was rejected: it changes unrelated answers and departs from the printed page.

### Catch-all and airport-filed rows

**A catch-all answers only when nothing else does.** An `All others` or bare `All` row of a SOP table answers a target only for the classes that no other row of that table names it for. The unit is the item and class, so with no class asked the catch-all answers for the classes left over. With `--entry`, a catch-all gives way to the sender's own exit rows, so both directions of one handoff give the same answer. LOA rows are never catch-alls. Catch-alls print last.

**Airport-filed LOA departures answer sector lookups.** The LOA files some departures to ZOA by departure airport rather than by NCT sector. A lookup out of a sector prints such a row when none of the sector's own named rows answers the target for the class asked, and the row's destination or route names it. A catch-all doesn't count as answering. A target that is the row's own departure airport doesn't count as named, so an airport's `DP` row stays out of a lookup for that airport.

### What a line shows

A line holds the receiver (the sender with `--entry`), the matched destinations when they say more than the target, the route, altitude, info, qualifiers, restrictions and source, with blank fields left out. The class list leads the line only when no class was asked, and a row of a specific flow names it beside the receiver. An airport-filed line opens with the airports, and a LOA arrival with no receiver reads "first sector entered".

A longer destination is printed so the controller can see why there are two rows. A row matched by a qualifier or a departure airport prints its destinations for the same reason.

A receiving NCT sector also carries its handoff symbol, and below the rows each receiver that combines gets one line, such as `Licke combines to Toga, then Morgan`. The chain is the SOP's, printed whole even when it passes through the sector asking. `--entry` answers and ZOA areas get neither. The chain does not say who is online.

A target that matches no row of the file under any flow also prints a spelling hint. Every answer closes with a `Flows:` line.

## Conflicts

Where an exit row and its reciprocal entry row disagree on altitude, info or restrictions, the lookup prints both cells and pages under the row. It warns only for the class asked and for the item the row was matched by. Neither version is picked, since the documents don't say which wins.

Reciprocals are SOP rows of opposite direction between the same two sectors that share a class and an item and both apply under the flows. A qualified row pairs only with rows of the same qualifiers; an unqualified one prefers unqualified rows. A difference that another of either side's rows settles is not reported, and a blank info or restrictions cell against a printed one is not a difference.

Items pair by `pairing_key`, which is `item_key` with a trailing `GPS` dropped, a trailing `fixes` made singular and a leading `Monterey Runway` read as `MRY Runway`. Lookups and catch-alls keep `item_key`.

Broader rules (one item's words inside another's, dropping runway numbers or direction and procedure words) were rejected: they join different runways, directions or procedures. An umbrella item such as an airport and its runway-specific item stays unpaired, as do cells that no word rule splits cleanly.

`tools/check_nct_reciprocals.py` runs the same core over every valid flow set and writes [nct-errata.md](nct-errata.md), with the hand-found items of `tools/nct_errata_known.md`. The checker and the lookup share the judgement so they can't disagree. It also lists rows with no reciprocal and handoffs where two receivers are claimed.

## P-ACP lines

An answer counts the P-ACP lines that may apply and `--pacp` prints them. They are not printed unasked, because picking them by the names they mention also catches rules that don't apply and can run long.

A line counts when its sector gives or receives an answered row, its flows (if any) include an active one, and its text names, as whole words, the other sector, the target or one of the row's destination or route items. An airport-filed row, which names no sender, brings the lines of the sector asked about. A target or item also counts without a leading `RV` or a trailing `STAR`, `DP` or `SID`, and as the complexes it stands for. `All` is no search term, and a line counts once.

Under OAKE or SJCE the SFOW lines count too, unlike rows: hiding a restriction is worse than one line too many.

## Flows: stored and assumed

`zoa flow` shows the flows, and `zoa flow <flows>` stores them per area (Bay, Sacramento, Reno) in `~/.zoa-ref/`. `--flow` overrides for one lookup. Naming a flow in one area leaves the others' stored flows alone. Naming any Bay flow replaces the whole Bay choice.

OAKE and SJCE need SFOW, because OAK and SJC can run east only while SFO runs west, and the two can be on together. The SOP's plans with SFOE and OAK or SJC west are not settable, since those airports can't run west while SFO runs east. SFO10 and SFO19 imply SFOE and are set one at a time. A specific flow implies its parent.

Each area takes the typed flow, else the stored one, else the default (SFOW, SMFS, RNOS). A default is never stored. A lookup says what it assumed:

- With nothing stored and nothing typed, it always says all three defaults are assumed.
- Otherwise it names an assumed area only when another flow there would change what the lookup prints, P-ACP count included.
- A stored flow older than `STALE_AFTER` in `flow_setting.py` is still used, and the lookup says how old it is.
- A stored file that can't be read or is invalid is reported, and the lookup carries on as if nothing were stored.

Every read and replace of the flows file is locked, since several copies of `zoa` can run at once.

## Source stamp

The data's `source` block holds each document's version, date, file id and the SHA-256 of the PDF it was reviewed from. A lookup compares it with the newest copy that `zoa sop` has already cached, and warns on stderr when they differ, while still answering from the reviewed data. It never downloads or parses a PDF and says nothing when there is no copy, so a revision inside an AIRAC cycle goes unseen until a later download.

## The data file and its review

The CLI reads only `src/zoa_ref/data/nct_routes.json` and never parses PDFs for this feature, so an answer is a reviewed value and the lookup works offline. It is JSON with one row per line, to keep diffs readable, and ships in the wheel and the standalone build.

A row is one handoff: `from`, `to`, `from_airports`, `table_flows`, `flows`, `dest_or_route`, `route`, `qualifiers`, `aircraft`, `altitude`, `info`, `restrictions` and its source. A cell splits into several items only when every item is a recognisable destination or route, and otherwise stays whole, so a condition is never broken into false items.

Beside the rows are the flows and their parents, the sectors with their symbols, frequencies and "combines to", the complexes, the aliases, the P-ACP lines and the general rules.

The general rules (`rules`: SOP §1-13 and §1-15, LOA §2 and the Attachment 3 notes) are prose the tables rely on. They are carried in the data and the lookup does not print them, so a controller applies them: what `RV`, `Direct` and `FDIO` mean, the TEC or filed route when none is listed, and the default control of the receiving facility. Of LOA §2(n), an empty "Handoff To" prints as "first sector entered", since naming the sector needs sector geometry.

The data is made in stages:

1. `tools/extract_nct_routes.py` drafts it from both PDFs, adding `doubts` to rows that look wrong.
2. The draft is checked row by row against the rendered pages, and doubtful cells are ruled on. [nct-data-rulings.md](nct-data-rulings.md) holds the rulings.
3. `tools/apply_nct_review.py` applies `tools/nct_corrections.json` to exactly that draft, drops the doubts and stamps the source.

The traps the extractor handles, and a reviewer should look for:

- Merged cells come through as gaps filled from the cell above.
- Wrapped text arrives as extra rows, told apart from real rows only by the ruled lines.
- Raw column counts vary, so columns are mapped from the header positions.
- Some merged labels are floating text boxes that also appear as one-column tables.
- A flow can sit in the sector label, the route or the info column.
- Some cells need a human reading, such as two altitudes in one cell.
