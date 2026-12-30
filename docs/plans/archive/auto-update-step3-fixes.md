# Auto-update step 3: what the review found, and what to do

The hand-over (`src/zoa_ref/handover.py`) is built and proven with two frozen Windows builds, and waits for one fix round before it lands on `feat/auto-update`. The code is the `wip:` commit on `auto-update-step3`. The review's rerunnable scripts and the frozen-build proof are in `X:/dev/zoa-reference-cli.wt/_rigs/auto-update-step3/`.

## Decisions for the fix round

The orchestrator's, open to the owner. Numbers match the findings below.

1. A standard stream that is missing or unusable is passed as `DEVNULL`. An `OSError` from the spawn marks a version bad only when it is about the file itself: not found, bad format, access denied. Any other falls back without a mark.
2. Marks are written only once something else has started: a later version removed its marker, or the installed command's import succeeded. If nothing starts, nothing is marked.
3. Exit code 76 with the start marker still there means "nothing ran, and I am not bad": fall back without a mark. It joins the permanent protocol beside 75. The child uses it when it can't delete its marker, after a few quick tries.
4. The child gets the name the user typed as its first argument: `Popen([name, ...], executable=path)`. Shell completion for a uv install is a test.
5. The user's environment is copied at the top of `main`, before the installed command can change it, and every child starts from that copy.
6. An interrupted run whose version had not started prints one line on stderr, naming the version and how to get past it.
7. On macOS and Linux the launcher forwards SIGTERM and SIGHUP to the child. SIGINT is not forwarded: a terminal already sends it to both, and a second one would interrupt twice.
8. Stdout and stderr are flushed before a spawn.
9. SIGCHLD is set to its default around the spawn and wait, then restored.
10. A commit stays in `failed` only when its mark could not be written.
11. An internal fault prints one line on stderr and runs the installed command. This replaces the earlier ruling that it stays silent. A launcher without a console starts the child without a window.
12. The tests assert on `read_pointer`, `installed_identity` and `_restart_is_earned` directly, the no-loop test caps its runs so that it fails instead of hanging, and `raising=False` goes. Each mutation the review names must turn a test red.
13. `docs/ARCHITECTURE.md` names the new entry point, and the glossary gains hand-over, pointer, start marker and bad mark.

Before the round, run the case table again for the mark rule (1, 2, 3 and 6 together): every way a version can fail to start, crossed with whether the next one starts. After it, repeat the proof with two frozen builds, and have a read-only `oracle` review the round's diff.

## Case table for the mark rule (decisions 1, 2, 3, 6 and 10 together)

Axes: how an attempt ends, and what starts after it. **Pending** means the mark is held in memory and written only once something else has started. "Start marker" is the per-launch file the child deletes.

| How the attempt ends | Start marker | Result for this version |
|---|---|---|
| Spawn error about the file: not found, bad format, access denied | there | pending mark, fall back |
| Any other spawn error (process limit, argument list too long, bad handle) | there | no mark, fall back |
| Exit 76 | there | no mark, fall back |
| Any other exit code, 0 and 75 included, or a crash signal such as SIGSEGV or SIGKILL | there | pending mark, fall back |
| Ctrl+C recorded, exit 0xC000013A, or ended by SIGHUP, SIGINT, SIGQUIT or SIGTERM | there | no mark, no fallback, one line on stderr, exit code passes through |
| Any exit code, 76 included | gone | it started: exit code passes through |

| What happens after a pending mark | The pending marks |
|---|---|
| A later version removes its start marker | written at once, while that version runs |
| A later version is interrupted before it starts | dropped, nothing written |
| Every later version fails, then the installed command's import succeeds | all written, before the command runs |
| Every later version fails, and so does the installed import | none written |
| The hand-over itself faults, then the installed import succeeds | written |

While a mark is pending, the launcher looks for the start marker every 50 ms until it is gone, then writes the marks and waits as usual. A normal start has no pending mark and never looks. Written only at the end, a mark could land after `update` or another terminal had repaired the version, or never, when the console is always closed on the session. A launcher killed before the later version has started writes nothing, and the next start tries the bad version once more.

Restart, inside one launch:

- A version that did not start and has no mark on disk is never tried again in this launch: exit 76, another spawn error, or a mark that could not be written.
- A version whose mark was written is skipped by the mark. If `update` repairs it and clears the mark, it gets one more try. A second failure in the same launch ends its tries, so no command can loop.

## Findings

**High**

1. **Any `OSError` from `Popen` marks the version bad** (`handover.py:323-326`, `356-361`).
   - **Stale or closed stdin:** `zoa descent 100 20 <&-` in Git Bash works directly. Handed over, `Popen` fails on the bad handle, both good versions are marked, and the next normal start uses the installed copy.
   - **Process limit:** a momentary limit on Linux does the same.
   - **Long arguments:** a 32,677-character argument marks the version too, because its path is longer than `zoa.exe`.
   - **Fix:** pass `DEVNULL` on Windows for a stream that is `None`. Mark only for errors about the file itself (not found, bad format, access denied), and otherwise fall back without a mark.

2. **A fault that also stops the installed copy still marks every version** (`handover.py:122-123`).
   - `config.py` calls `tempfile.gettempdir()` at import, which fails on a full disk.
   - With a file-size limit of 0 standing in for a full disk, both versions were marked, the installed copy failed the same way, and both stayed marked once there was space.
   - **Fix:** write the marks only after something else has started: a later version, or the installed import.

3. **A locked marker marks a good version, and a child has no way to say "nothing ran, but I'm not bad"** (`handover.py:82-86`, `280-282`).
   - With another program holding the marker open without delete sharing, both versions were marked.
   - A retry in the child can ship later. The parent's reading of the exit code cannot.
   - **Fix:** reserve an exit code now that means "fall back, no mark".

4. **The child never learns the name the user typed** (`handover.py:264-265`, `274`).
   - **Tab completion:** for a uv install, `_ZOA_COMPLETE=zsh_complete` lists commands when run directly. Handed over, each Tab press starts interactive mode and launches a headless browser.
   - **Usage errors:** they say `Try 'zoa-reference-cli.exe descent --help'`, a command uv users don't have.
   - **Fix:** `Popen([name, ...], executable=path)`. I confirmed on Windows that the frozen build then says `zoa`.

**Medium**

5. **A restart from the installed session passes on that session's own environment changes** (`handover.py:295-299`).
   - `ensure_chromium_installed` sets `PLAYWRIGHT_BROWSERS_PATH`. The new version takes it for the user's override and never downloads a missing Chromium. Started fresh, the same version downloads it.
   - **Fix:** copy `os.environ` at the top of `main`.

6. **A version that hangs before its marker blocks every start** (`handover.py:322`).
   - Three starts, each ended by Ctrl+C, gave exit 130, no mark and no fallback.
   - Nothing tells the user which version hung or how to get past it.
   - **Fix:** at least print one stderr line on an interrupted, unstarted run, naming the version and the way out.

7. **On POSIX, signals sent only to the launcher miss the command** (`handover.py:317-322`).
   - After SIGTERM or SIGHUP the launcher dies and the command runs on. After SIGINT nothing stops. Run directly, all three end it.
   - The invariants accept an orphan when the parent is killed, but these signals can be caught, and `Popen.terminate()` sends SIGTERM.
   - **Fix:** forward SIGTERM and SIGHUP.

**Low**

8. **Piped output is reversed across a restart from the installed copy** (`handover.py:336`). The new version's text came before the installed copy's, because stdout isn't flushed before the spawn.

9. **The exit code is lost when the caller ignores SIGCHLD** (`handover.py:322`). A command exiting 7 came back as 0.

10. **`update` can't restart into a version it has just repaired** (`handover.py:142`). If the newest failed in this launch and `update` then fixes it and clears its mark, the session ends with 75. **Fix:** keep a commit in `failed` only when its mark couldn't be written.

11. **Two smaller differences.**
    - **Silent failure:** an internal fault says nothing (`handover.py:66-67`). With a file named `run` in the way, downloaded versions never run and nobody is told.
    - **New console:** a launcher started without a console gives the child a new one (`handover.py:336`), so a window appears where a direct run shows none.

12. **Several tests can't fail for the reason they name** (`tests/test_handover.py:223`). With `_is_commit` returning True for everything, all 81 tests that run on Windows pass, because later checks or the catch-all in `main` still pick the installed copy.
    - These changes also pass: `read_pointer` catching nothing, SIGINT not restored, either DLL-folder call removed, and `_restart_is_earned` without its startable check or its guard.
    - Removing the `failed` check in `_restart_is_earned` appears to make the no-loop test at line 777 run forever instead of failing.
    - **Fix:** assert on `read_pointer` and `installed_identity` directly, cap the runs in the loop test, and drop `raising=False` on `handover` names.

13. **The docs still describe the old entry point** (`docs/ARCHITECTURE.md:32`). It doesn't mention `handover.py`, and `docs/GLOSSARY.md` has no entry for hand-over, pointer, start marker or bad mark.

## Not checked

- Frozen builds on macOS and Linux.
- Whether a corrupt DLL raises a blocking Windows dialog.
