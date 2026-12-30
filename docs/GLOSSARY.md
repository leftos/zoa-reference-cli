# Glossary

Terms the docs and plans use in a project-specific or uncommon sense.

- **Bad mark**: the empty file `~/.zoa-ref/versions/bad/<commit>` that records that a downloaded version does not start, so later launches skip it.
- **Combine chain**: the sectors a position falls back to when it isn't staffed, from the SOP's "combines to" column, such as Licke to Toga to Morgan.
- **CX**: complex, a named group of airports from NCT SOP §1-4. "San Jose CX" includes SJC, NUQ, PAO, RHV and E16.
- **Entry route / exit route**: a row in an NCT SOP sector table giving how an aircraft enters or leaves that sector: the neighbouring sector, destination or route, aircraft class, altitude and heading or other instructions.
- **FDIO**: in an NCT exit route, an altitude appropriate for direction of flight that keeps the aircraft in the receiving sector's airspace (SOP §1-13).
- **Flow**: the active runway configuration that selects which tables apply, such as SFOW, SFOE, OAKE, SJCE, SMFS, SMFN, RNOS or RNON (SOP §1-6).
- **Hand-over**: the installed program running a downloaded version as a child process in its place and passing its exit code on.
- **LOA**: Letter of Agreement, the document that sets procedures between two facilities, such as NCT and ZOA.
- **MAA**: maximum authorized altitude, the highest altitude usable on an airway segment.
- **MCA**: minimum crossing altitude, the lowest altitude for crossing a fix in the direction of a higher MEA.
- **MEA**: minimum en route altitude, the lowest altitude on an airway segment that clears terrain and keeps navigation signals.
- **MOCA**: minimum obstruction clearance altitude, which clears terrain but keeps signals only near the navaid.
- **MRA**: minimum reception altitude, the lowest altitude at which a fix can be identified.
- **NCT**: Northern California TRACON.
- **P-ACP**: Pre-Arranged Coordination Procedure, which lets one controller's aircraft enter another's airspace without coordinating each one (SOP §1-18).
- **Pointer**: `~/.zoa-ref/versions/pointer.json`, which names the downloaded versions to try, in order, and the installed commit they were downloaded for.
- **Reciprocal check**: comparing a sector's exit row with the neighbouring sector's matching entry row to find where the two tables disagree.
- **RV**: in an NCT exit route, the aircraft can be direct or on a vector (SOP §1-13).
- **Start marker**: the file made for one launch under `~/.zoa-ref/versions/run/`, which a downloaded version deletes just before its command runs.
- **ZOA**: Oakland ARTCC, also called Oakland Center.
