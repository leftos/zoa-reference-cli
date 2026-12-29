# Altitudes in `zoa mea`

What `zoa mea` prints for an airway, and how it reads the FAA's data. The code is `mea_route.py` (how a typed route is read), `mea.py` (what applies along a segment), `mea_fixes.py` (what applies at a fix), `nasr.py` (the records) and `display.py` (`display_mea`).

## What prints

Each altitude prints beside its segment wherever the FAA gives one, always. There is no switch.

- The MEA, conventional where there is one, otherwise GNSS and marked so.
- The GNSS MEA beside a conventional one, and the DME/DME/IRU MEA.
- The MOCA.
- The maximum authorized altitude (MAA), only when it isn't the usual 17,500 or 45,000.
- The minimum crossing altitude (MCA), naming the fix, only for the direction flown.
- The minimum reception altitude (MRA) of a fix.
- A line saying that the MEA has a gap in navigation signal coverage.

A route that names a whole airway shows both directions, crossing altitudes included. With an altitude, only segments whose MEA is above it are listed.

**Only the MEA decides SAFE.** A crossing altitude above the altitude asked about gets its own warning line, since it applies at one fix and not along the segment.

## Altitudes at a fix

- **A crossing altitude follows its fix, not its record.** The FAA repeats one charted segment over several points, so the fix can lie several points further along the airway than the record that carries it.
- **It shows on the leg that arrives at the fix**, or on the first leg when the flown part starts there. If that leg has no MEA, the other leg at the fix shows it. If neither has one, it prints as its own line under the segments.
- **The direction word is compared with the legs on both sides of the fix.** A leg within 15 degrees of perpendicular to the word tells nothing, because the word is rounded to 45 degrees and the bearing is true, not magnetic. When neither leg tells anything, or the two disagree at a bend, the altitude shows both ways: one line too many is safer than one missing.
- **Some altitudes are only in remarks.** An `AWY4` remark can give an MCA, naming the facility in words, and an `AWY5` remark can give a signal gap. A remark that mentions an MCA but can't be read is logged.

## Where the data is

FAA layout: `https://nfdc.faa.gov/webContent/28DaySub/<cycle date>/Layout_Data/awy_rf.txt`. Positions are 0-based slices of the `AWY1` line, except the MRA, which is on `AWY2`.

| Altitude | Value | Direction | Opposite value | Opposite direction |
|---|---|---|---|---|
| MEA | 74:79 | 79:85 | 85:90 | 90:96 |
| MAA | 96:101 | | | |
| MOCA | 101:106 | | | |
| MCA | 110:115 | 115:122 | 122:127 | 127:134 |
| GNSS MEA | 217:222 | 222:228 | 228:233 | 233:239 |
| DME/DME/IRU MEA | 279:284 | 284:290 | 290:295 | 295:301 |
| MRA (AWY2) | 111:116 | | | |

The MCA's fix is named in 239:279, as `V244 *LIN*D`: the fix is between the asterisks. Column 134 is `Y` for a signal coverage gap, and 106 is `X` where the airway is discontinued.

## Sample

```
> zoa mea HAIRE V244 NIKOL
Maximum MEA: 15,300 ft

  V244 LIN -> MERPH      MEA 15,300 ft
                         Cross MERPH eastbound at or above 9,800 (MCA)
  V244 MERPH -> CFVGJ    MEA 15,300 ft
  V244 CFVGJ -> NIKOL    MEA 15,300 ft
  V244 HAIRE -> ORANG    MEA 3,000 ft   MOCA 2,100
  V244 ORANG -> LIN      MEA 3,000 ft   MOCA 2,100
                         Cross LIN eastbound at or above 3,300 (MCA)

> zoa mea ORRCA Q120 ZORUN
Maximum MEA: 18,000 ft (GNSS)

  Q120 ORRCA -> BETBE    MEA 18,000 ft (GNSS)   24,000 (DME/DME/IRU)
  Q120 BETBE -> ZORUN    MEA 18,000 ft (GNSS)   24,000 (DME/DME/IRU)
```
