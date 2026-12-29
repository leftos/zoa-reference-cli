# Altitudes in `zoa mea`

Design for showing every altitude the FAA gives for an airway, in `zoa mea`.

## Decisions

- **Everything, always (owner).** Each altitude prints beside its segment wherever the FAA gives one. There is no switch to turn them on.
- **What prints.** An altitude prints only where the data has one:
  - the MEA, conventional where there is one, otherwise GNSS and marked so;
  - the GNSS MEA beside a conventional one, and the DME/DME/IRU MEA;
  - the MOCA;
  - the minimum crossing altitude (MCA), naming the fix, only for the direction flown;
  - the minimum reception altitude (MRA) of a fix;
  - the maximum authorized altitude (MAA), only when it isn't the usual 17,500 or 45,000;
  - a line saying that the MEA has a gap in navigation signal coverage.
- **A whole airway shows both directions**, crossing altitudes included.
- **Only the MEA decides SAFE.** A crossing altitude above the altitude asked about gets its own warning line, since it applies at one fix and not along the segment.

## Where the data is

FAA layout: `https://nfdc.faa.gov/webContent/28DaySub/<cycle date>/Layout_Data/awy_rf.txt`. Positions below are 0-based slices of the `AWY1` line, except the MRA, which is on `AWY2`.

| Altitude | Value | Direction | Opposite value | Opposite direction |
|---|---|---|---|---|
| MEA | 74:79 | 79:85 | 85:90 | 90:96 |
| MAA | 96:101 | | | |
| MOCA | 101:106 | | | |
| MCA | 110:115 | 115:122 | 122:127 | 127:134 |
| GNSS MEA | 217:222 | 222:228 | 228:233 | 233:239 |
| DME/DME/IRU MEA | 279:284 | 284:290 | 290:295 | 295:301 |
| MRA (AWY2) | 111:116 | | | |

The MCA's fix is named in 239:279, as `V244 *LIN*D`: the fix is between the asterisks. It is usually the segment's end, and at an airway's first point it can be the start. Column 134 is `Y` for a signal coverage gap, and 106 is `X` where the airway is discontinued.

## Sample

```
> zoa mea HAIRE V244 NIKOL
Maximum MEA: 15,300 ft

  V244 LIN -> MERPH      MEA 15,300 ft
                         Cross MERPH eastbound at or above 9,800 (MCA)
  V244 MERPH -> NIKOL    MEA 15,300 ft
  V244 HAIRE -> LIN      MEA 3,000 ft   MOCA 2,100
                         Cross LIN eastbound at or above 3,300 (MCA)

> zoa mea ORRCA Q120 ZORUN
Maximum MEA: 18,000 ft (GNSS)

  Q120 ORRCA -> BETBE    MEA 18,000 ft (GNSS)   24,000 (DME/DME/IRU)
  Q120 BETBE -> ZORUN    MEA 18,000 ft (GNSS)   24,000 (DME/DME/IRU)
```
