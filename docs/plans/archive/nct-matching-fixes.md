# NCT matching fixes: reciprocal spelling and Monterey Runway 10

What to build for the two matching items on `feat/nct-xfer`, and the measurements behind it. Line numbers are from commit c801630.

## Decisions

These are the orchestrator's, open to the owner.

- **Reciprocal spelling: the three narrow steps only.** A pairing key on top of `item_key`, for pairing only: strip a trailing ` gps`, turn a trailing `fixes` into `fix`, and a leading `monterey runway` into `mry runway`. `item_key` itself stays, since lookups and catch-alls use it. On the real data it joins three pairs, all true, and none wrongly.
- **Umbrella items stay unpaired**, such as MRY against MRY Runway 10. Their altitudes agree, so pairing would only shorten the errata list.
- **`SFO/OAK via HADLY` and `SJC Oceanic Arrivals` stay as they are.** No word rule handles them cleanly.
- **Monterey Runway 10 answers only for MRY and for the complex itself.** The place name is a constant in `nct_routes.py`. Renaming the data item was measured and rejected: it changes unrelated answers and departs from the printed page.
- **Land Monterey first or together with the spelling rule**, or SNS lookups gain a warning that isn't theirs.
- **The quoting hint** goes in the same change: when a class is unknown and the lookup had three words, say to quote a target of more than one word, such as `"San Jose"`.

## Measurements

PROTOCOL: 0 anchor: done (X:/dev/zoa-reference-cli.wt/feat-nct-xfer, feat/nct-xfer); 1 overlay: none, read CLAUDE.md; 2 README and GLOSSARY: done; 3 Task Index: done (conflict, answer and errata rows); 4 design docs: plan, rulings, MAIN.md; 5 source: nct_routes.py, check_nct_reciprocals.py, tests; 6 tree search: only for test pins.

# NCT core map: reciprocal item spelling, and Monterey Runway 10

All code paths are under X:/dev/zoa-reference-cli.wt/feat-nct-xfer. Scripts and logs: X:/dev/zoa-reference-cli/.tmp/nct-core/.

## 1. Reciprocal rows that spell one item differently

**Cause.** `_is_candidate` (src/zoa_ref/nct_routes.py:1194), `_covers` (:1039), `_shared_items` (:1047) and `_concerns_match` (:936) all compare `item_key` (:203) exactly. Woodside>Licke rows already pair through `San Jose CX`, so the info mismatch is found, but `SQL` is not among its items and the lookup filters the warning out.

**Recommended rule** (a pairing key used only for pairing, leaving `item_key` alone): on top of `item_key`, strip a trailing ` gps`, turn a trailing `fixes` into `fix`, and turn a leading `monterey runway` into `mry runway`. Apply it in the four functions above and in `_collect_two_receivers` (tools/check_nct_reciprocals.py:186). `item_key` also drives catch-all detection, the row rule and `Landing NCT` matching, and tests/test_nct_routes.py:211 pins Monterey and MRY apart there.

It newly joins 3 item pairs (SQL, Oceanic, Monterey), all true. No restriction differs in any pair below.

### Every pair found
Method: exit and entry SOP rows with the same sectors and a shared class, both answering under some valid flow set; items that share a word other than CX or Landing, where neither has an exact partner in the other row. 31 item-string pairs. Differences are those in altitude and info (blank info against printed info is not counted). Pairs sharing no such word (Napa/Travis CX, Mather/Sacramento CX, Area E/NCT) are different places and are not listed.

**True: three joined by the recommended rule, two by an optional step**

| Sectors | Exit item (ids, page) | Entry item (ids, page) | Disagree |
|---|---|---|---|
| Woodside>Licke | SQL (p71-t0-r0, r1; p71) | SQL GPS (p25-t1-r14 p25; p30-t1-r9 p30) | info |
| Licke>Seca | Monterey Runway 10 (p27-t0-r3; p27) | MRY Runway 10 (p20-t1-r5; p20) | altitude 7,000 / 5,000 |
| Toga>Sutro | Oceanic Fix (p38-t0-r7; p38) | Oceanic Fixes (p114-t1-r12; p119-t1-r15) | no |
| Nugget>Silver | RNO Arrivals from the north (p135-t0-r0) | RNO Arrivals from North (p136-t1-r0, q=Rwy 35) | no |
| Nugget>Silver | RNO Arrivals from the west (p135-t0-r1) | RNO Arrivals from West (p136-t1-r1, q=Rwy 35) | no |

(The two RNO pairs need a fourth "drop the" step. It changes no errata line, because the entry rows carry Rwy 35 qualifiers and the exit rows none, so the recommended rule leaves it out.)

**True or arguably true, not joined (owner's call)**

| Sectors | Exit | Entry | Disagree |
|---|---|---|---|
| Boulder>Seca | MRY (p51-t0-r2) | Landing MRY (p20-t1-r0) | no |
| Morgan>Seca | MRY (p22-t0-r4) | MRY Runway 10 (p20-t1-r9) | no |
| Morgan>Seca | MRY (p22-t0-r4) | MRY Runway 28 (p20-t1-r10) | no |
| Richmond>Grove | OAK Arrivals (p105-t0-r2) | OAK Runway 30 (p92-t0-r3) | no |
| Richmond>Grove | OAK Arrivals (p105-t0-r2) | OAK Landing Runway 28 (p92-t0-r5) | no |
| Seca>Laguna | SFO (p20-t0-r4) | SFO/OAK via HADLY (p65-t0-r7) | no |
| Seca>Laguna | OAK (p20-t0-r4) | SFO/OAK via HADLY (p65-t0-r7) | no |
| Boulder>Licke | SJC Oceanic Arrivals (p46-t0-r1) | SJC, q=Oceanic Arrivals (p30-t1-r1) | info |

**Wrong to join**

| Sectors | Exit / entry (ids) | Disagree | What the extra word changes |
|---|---|---|---|
| Elkhorn>Paradise | MCC Rwy 16 (p126-t0-r2, p128-t0-r2) / MCC Runway 34 (p131-t0-r6, p134-t0-r6) | altitude, info | runway |
| Elkhorn>Paradise | MCC Rwy 34 (p126-t0-r3, p128-t0-r3) / MCC Runway 16 (p131-t0-r5, p134-t0-r5) | altitude, info | runway |
| Licke>Seca | Monterey Runway 10 (p27-t0-r3) / Monterey CX (p20-t1-r7) | no | runway vs complex |
| Elkhorn>Paradise | SMF, q=Non-OPD (p128-t0-r0) / SMF Southbound Departures (p134-t0-r7) | altitude, info | direction |
| Elkhorn>Paradise | SMF Southbound Departures (p128-t0-r9) / SMF, q=Non-OPD (p134-t0-r8) | altitude, info | direction |
| Nugget>Silver | from the north (p135-t0-r0) / from West (p136-t1-r1) | altitude | direction |
| Nugget>Silver | from the west (p135-t0-r1) / from North (p136-t1-r0) | altitude | direction |
| Cedar>Morgan | East of or on T263 (p54-t0-r4) / West of T263 (p23-t0-r3) | no | direction |
| Cedar>Morgan | West of T263 (p54-t0-r0) / East of or on T263 (p23-t0-r4) | no | direction |
| Grove>Licke | SJC, q=HWD (p91-t0-r4, p96-t0-r2) / VFR SJC Arrivals (p30-t1-r11, r12) | altitude, info | procedure type |
| Grove>Licke | VFR SJC Arrivals (p91-t0-r5, r6; p96-t0-r6, r8) / SJC, q=HWD (p30-t1-r13) | altitude, info | procedure type |
| Licke>Woodside | Northbound VFR (p25-t0-r6, p30-t0-r2) / VFR Bay Tours (p71-t1-r6) | altitude | procedure type |
| Licke>Woodside | VFR Bay Tours (p25-t0-r7, p30-t0-r3) / Northbound VFR (p71-t1-r5) | altitude | procedure type |
| Woodside>Sutro | Northbound VFR (p71-t0-r3) / VFR Bay Tours (p114-t1-r3, p119-t1-r6) | info | procedure type |
| Woodside>Sutro | VFR Bay Tours (p71-t0-r4) / Northbound VFR (p114-t1-r2, p119-t1-r5) | info | procedure type |
| Seca>Laguna | HADLY (p20-t0-r3) / SFO/OAK via HADLY (p65-t0-r7) | altitude | route fix vs destination |
| Toga>Sutro | SPTNS TECKY SJC (p33-t0-r9, r10) / SJC DYBLO (p114-t1-r10) | altitude | procedure |
| Toga>Sutro | SPTNS TECKY SJC (p33-t0-r9, r10) / SJC – DYBLO (p119-t1-r13) | altitude | procedure |

### Broader rules tried
| Rule | Errata lines gone / added | Pairs it joins |
|---|---|---|
| word subset (one item's words inside the other's) | 13 / 5 | 9: SQL, both "the", Boulder>Licke, Boulder>Seca, both Morgan>Seca, both "SFO/OAK via HADLY"; no Monterey, no Oceanic |
| strip runway number | 3 / 0 | 4 wrong or doubtful: both MCC 16/34 crossings, both Morgan MRY |
| strip arrivals, departures, VFR, GPS | 6 / 2 | only SQL (unqualified or same-qualifier preference hides the others) |
| strip direction words | 0 / 0 | none |
| drop leading "Landing" | 2 / 2 | only MRY / Landing MRY |

The subset rule does not currently join the SMF or VFR SJC rows, because the same-qualifier preference in `_reciprocals_among` (:986) masks them. A new document version could expose them.

### docs/nct-errata.md under the recommended rule: 11 lines gone, 5 added
The baseline render is byte-identical to the committed file.

Gone:
- Mismatch: `Woodside | Licke | San Jose CX` info, both flow groups (replaced below).
- No reciprocal: `Licke | Seca | entry | MRY Runway 10` (all flows); `exit | Monterey Runway 10`.
- No reciprocal: `Woodside | Licke` entry `SQL GPS` x2 (p25, p30) and exit `SQL` x2 (p71).
- No reciprocal: `Toga | Sutro | exit | Oceanic Fix, BRINY` (p38); entry `Oceanic Fixes` x2 (p114, p119).

Added:
- `| Licke | Seca | Monterey Runway 10 | P, T, J |  | SFOE, SFOE+SFO10, SFOE+SFO19 | altitude | 7,000 (p27) | 5,000 (p20) |`
- `| Woodside | Licke | SQL, San Jose CX | P, T, J |  | SFOW, SFOW+OAKE | info | OSI Heading 110 (p71) | OSI RV 110° (p25) |`
- `| Woodside | Licke | SQL, San Jose CX | P, T, J |  | SFOW+SJCE, SFOW+OAKE+SJCE | info | OSI Heading 140 (p71) | OSI RV 140° (p30) |`
- `| Licke | Seca | entry | MRY Runway 10 | P, T, J |  | SFOW+SJCE, SFOW+OAKE+SJCE | p20 |`
- `| Toga | Sutro | exit | BRINY | J |  | SFOW+SJCE, SFOW+OAKE+SJCE | p38 |`

Lookup effect: `woodside SQL` and `licke SQL --entry` gain the info warning (SFOW and SJCE), and `licke MRY --flow SFOE` gains a 7,000 vs 5,000 altitude warning. The hand-found Monterey item in tools/nct_errata_known.md then partly repeats the generated line.

**Tests.** Nothing pins `SQL GPS`, `Oceanic` or the unjoined spelling. Relevant: tests/test_check_nct_reciprocals.py:393 (errata byte comparison, will fail until regenerated), :366 and :373; tests/test_nct_routes.py:211 and :375; tests/test_nct_xfer.py:104 and :362.

## 2. Monterey Runway 10

**How it matches today.** `_resolve_target` (:588) puts `monterey` in `member_of` for CVH, MRY, SNS, WVI and OAR. `_item_kind` (:684) finds no direct or queried-complex match, so `_member_kind` (:717) runs: `_holds_complex` (:677) is false (no "CX"), and the bare-name branch returns `_MATCH_COMPLEX_NAME` because the item holds "monterey".

**Other place-name-plus-runway items.** None. The only row item holding a complex name without "CX" is `sop-p27-t0-r3` (checked for all 11 complexes over destinations, routes, qualifiers and airports). The other runway items use airport codes (MRY, OAK, MCC), which match as direct words, or are runway-only qualifiers.

**Smallest change (measured).** A constant and a helper in nct_routes.py, used in the bare-name branch of `_member_kind`:

```python
_NAMESAKES = {"monterey": "mry"}

def _is_others_runway(text, key, target):
    airport = _NAMESAKES.get(key)
    return (
        airport is not None
        and airport not in target.names
        and _RWY.sub("runway", text).startswith(f"{key} runway ")
    )

# in _member_kind
if any(_holds(text, key) and not _is_others_runway(text, key, target) for key in target.member_of):
    return _MATCH_COMPLEX_NAME
```

MRY (and KMRY) still match; the complex still matches through `_matches_queried_complex`, which runs first. The data holds no airport-to-place-name mapping, so one has to be stated somewhere.

**Proof.** Before and after on scratch copies, comparing row ids, shown classes, mismatches, `matches_anywhere`, `matched_items` and `row_flow_names`: 346,920 queries each (21 sectors, 59 targets, classes blank/DH8D/J/P/T, both directions, all 28 flow sets).

384 differ, and all are the wanted change: sector Licke, exit, targets CVH, KCVH, KOAR, KSNS, KWVI, OAR, SNS, WVI, row `sop-p27-t0-r3` dropped, under the 12 SFOE flow sets and classes blank, J, P, T (8 x 4 x 12 = 384). MRY, KMRY, the complex and the typed item are unchanged.

**Limit of the proof.** The targets were MRY, SNS, OAR, CVH, WVI with K forms, Monterey, Monterey CX, both runway spellings, RUNWAY, 10, every whole item holding "Monterey", and 40 controls drawn with seed 20261228. It is not every airport and fix. The rest follows from the code: the helper can only return true for key `monterey`, which needs a target that is a Monterey member, and only for an item starting "monterey runway".

**Rejected: rename the data item to `MRY Runway 10`** (tools/nct_corrections.json). Run on the 7 Bay choices with SMFS and RNOS (86,730 queries), 1,734 differ. Besides the wanted change, typing `Monterey Runway 10` stops matching (`matches_anywhere` changes in every sector), `MRY Runway 10` gains the row, and mismatches and printed text change. It also departs from the printed page and breaks tests/test_nct_routes_data.py:105.

**Interaction with item 1.** The pairing alias adds an altitude warning to this row. Without the fix here, SNS would print that warning too.

**Tests.** No test asserts that SNS, OAR, CVH or WVI reach this row. These pin the behaviour that stays: tests/test_nct_xfer.py:293 (MRY), :338 (`Monterey Rwy 10`), :352 (complex). :512 pins member-through-complex matching for Licke.

**Current complexity** (radon cc): `_resolve_target` B7, `_member_kind` B7, `_holds_complex` A4, `_item_kind` A3; `_reciprocals_among` B8, `_is_candidate` B6, `_shared_items` A4, `_concerns_match` A4, `_covers` A3, `item_key` A2. `_collect_two_receivers` not read from the output.

## DEPENDS ON
- `zoa flow` with a stored setting (commands.py `resolve_xfer_flows`): independent of both.
- Extractor table check (tools/extract_nct_routes.py): independent. Any change to the extractor's draft invalidates `expect_draft`; neither recommended change touches data.
- Reciprocal item spelling: item 1 here. Do item 2 with or before it (see Interaction).
- Monterey Runway 10: item 2 here.
- Quoting hint for multi-word targets (cli.py:373 `xfer`): independent; `Monterey Runway 10` is such a target.
- Bare `xfer` in interactive.py (`_handle_xfer_interactive`, :472): independent.

## OPEN DECISIONS
1. Spelling rule. (a) The three narrow steps: 11 lines gone, 5 added, no false join. (b) Also drop "Landing": 2 more gone, 2 more added, joins only Boulder>Seca MRY. (c) Word subset: 9 joins, several on judgement, still misses Monterey and Oceanic. The data favours (a), with (b) safe today.
2. Umbrella items (Morgan MRY vs Runway 10/28, OAK Arrivals vs OAK Runway 28/30): leave as no-reciprocal lines, or pair them. Altitudes agree in all four, so pairing would only remove noise.
3. SFO/OAK via HADLY and Boulder>Licke Oceanic Arrivals: fix the split in the data, or leave. No rule on words handles them cleanly; Boulder>Licke would surface an info disagreement.
4. Where the Monterey namesake lives: code constant (measured, recommended) or a new data field (needs the corrections and draft-hash review).
5. Recommended pairing key separate from `item_key`, against changing `item_key`: the latter also alters lookup matching, and was not measured.

## DOC DRIFT
- docs/plans/nct-route-lookup.md:109 says Steps 1, 2 and 3 landed; commit c801630 landed Step 4 (`zoa xfer`, src/zoa_ref/nct_routes.py `lookup`). Doc is wrong; the plan owns it.
- docs/plans/MAIN.md:11 names only Steps 1 and 2 as landed; same commit. Doc is wrong; MAIN.md owns it.

## TASK INDEX GAP
none

## MISSING ENTRY POINT
none
