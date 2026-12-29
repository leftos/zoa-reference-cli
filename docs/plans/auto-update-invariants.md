# Auto-update: what must always hold

The rules every brief for [auto-update.md](./auto-update.md) is written from. They come from a read-only invariant pass over the hand-over and the download, which are a race and a security boundary. All of them are adopted. Function names in `update.py` are proposals.

The app can't update its own installed launcher, so invariants 1, 3, 7, 8, 10, 11 and 17 have to be right in the first version that ships.

Where this differs from [auto-update-measurements.md](./auto-update-measurements.md), this file wins:

- The start marker is per launch, not per version.
- Every platform starts a child and waits; `os.execv` is not used.
- The pointer orders versions, never their age.
- Ctrl+C is recorded, not ignored.
- Chromium is fetched from the version's final folder.
- Exit code 75 needs the guards in invariant 11.
- Bad marks live outside the version's folder.

## Owner rulings

- **Trust: GitHub over HTTPS.** The file comes from this repo's release and its checksum must match. There is no signing key.
- **`setupdate off` keeps the downloaded version.** Checks and downloads stop, and it prints how to remove the downloaded version.
- **A version that won't start falls back to the download before it**, then to the installed copy.
- **After a bad version, each later release gets one try.** Two bad ones in a row stop the updates until `zoa update` is typed.

## Actors

- **One-shot command:** reads the pointer, starts a child, may write a bad mark; never downloads.
- **Interactive session:** the same, plus a background download that dies whenever the user quits.
- **Handed-over child:** runs from `versions/<commit>` for days and is the only code that can download later versions.
- **Second download:** another session, or `zoa update`, running at the same time.
- **Cleanup:** deletes old versions and leftovers.
- **`update` in a session:** asks for a restart into the newest version.
- **Manual reinstall:** `uv tool upgrade`, a fresh unzip or `install.py` changes the installed commit under an existing pointer.
- **Antivirus or indexer:** holds files open during rename, or quarantines an exe or DLL at any later time.
- **User:** deletes or edits anything under `~/.zoa-ref`, presses Ctrl+C, closes the console, kills a process.
- **Same-account process:** can write anything there; in practice the same as the user.
- **Release workflow:** deletes and recreates `latest`, and can publish an older commit when an old run is re-run.
- **Network:** proxies, rate limits, and any CA in the machine's trust store.

## Invariants

1. **The launcher fails open.** Any error in hand-over runs the installed version, with nothing on stdout. Why: a launcher bug needs a manual reinstall. Sites: `handover.main`, the generated `_zoa_entry.py` in `build_exe.py`, `[project.scripts]`. Broken if a garbage, directory or locked pointer changes a command's output.

2. **Identity is proven, otherwise it is a checkout.** Frozen with a 40-hex `BUILD_COMMIT` is standalone; `direct_url.json` with `vcs_info.commit_id` and the official URL is uv. Anything else never hands over, downloads or is asked. Sites: `handover.installed_identity`, `write_build_commit`. Broken if an `install.py` install with a planted pointer starts it.

3. **The launcher vetoes, it never chooses.** It reads one pointer holding commits, never paths, and never lists `versions/`. It requires the hex pattern, `made_for` equal to its own commit, no bad mark, and a matching `BUILD_COMMIT` inside. Why: SHAs have no order offline. Site: `handover.read_pointer`. Test: a pointer holding `..`, an absolute path or another `made_for`.

4. **Only the pointer makes a version startable.** Order: stage under a fresh `mkdir` name, rename to `versions/<commit>`, fetch Chromium and smoke-start from the final path, then write the pointer by temp file and `os.replace`. `os.rename` fails on an existing target on Windows and on a non-empty one on Unix, so it is the claim. Site: `update.install_version`. Test: kill after each step.

5. **One writer, under a kernel lock.** Every write under `versions/` except bad marks and run markers holds `msvcrt.locking` or `fcntl.flock` on `versions/.lock`, non-blocking. The OS drops it when the holder dies; a pid file does not. Only the holder creates staging, so any staging it finds is dead and deletable. A session that cannot lock skips; `zoa update` waits. Test: kill the holder mid-download.

6. **Nothing in use is deleted.** Cleanup touches only pattern-named children of `versions/`, never a pointer target. On Windows it unlinks the exe first and stops on failure. On POSIX unlink succeeds under a running copy, so the child holds a shared `flock`. A folder rename is never a deletion step. Site: `update.collect_garbage`. Test: a session that outlives two updates still runs `uses FMG`.

7. **The start signal is per launch, and losing it is safe.** The parent creates `run/<random>`. The child removes it after `from zoa_ref.cli import main` and before `main()`. It tries a few times, since another program may hold the file for a moment, and if it still cannot, it exits 76 without running.

   File present means no command code ran, so fallback is allowed unless the run was interrupted (invariant 8). File gone means the exit code passes through, always, 76 included. Exit 76 with the file still there means nothing ran and the version is not to blame, so it falls back without a mark. 76 is part of the permanent protocol, like 75.

   Sites: `handover._run_version`, `handover._run_as_child`. Tests: remove a DLL after a good first start (must fall back); a command exiting 1 must run once.

8. **An interruption is never "bad" and never rerun.** The parent records SIGINT with a handler. On macOS and Linux it also records SIGTERM and SIGHUP and forwards them to the child, since they may reach the launcher alone. SIGINT is not forwarded: a terminal already sends it to both.

   A run is interrupted when a signal was recorded, the exit is 0xC000013A, or SIGINT, SIGTERM, SIGHUP or SIGQUIT ended the child. With the start marker still there, it writes no mark and tries no other version, prints one line on stderr naming the version and how to get past it, and passes the code through.

   Any other signal before the start marker is gone, such as a segfault or macOS killing a bad signature, means the version did not start. `SIG_IGN` is wrong: on POSIX the child inherits it and Python then leaves Ctrl+C ignored. Test: Ctrl+C during the child's imports.

9. **Bad marks outlive the folder.** A mark is an empty file `versions/bad/<commit>` created with `O_EXCL`, read by the launcher and by the updater before downloading. Only an explicit `zoa update` clears it. A 404, a rate-limit 403, a missing asset, a null digest or a mismatch means "no update", never "bad".

   A version earns a mark when, with its start marker still there and no interruption, it ends with any code but 76, or when the spawn fails on the file itself (not found, bad format, access denied). Any other spawn error falls back without a mark.

   The mark is written only once something else has started: a later version removes its marker, and the mark is written while that version runs, or the installed command's import succeeds, and it is written before the command runs. If nothing starts, or a later version is interrupted before it starts, nothing is marked. A fault that stops everything, such as a full disk, is not the version's.

   Test: a broken release stays latest; N starts download once.

10. **No second hand-over.** None when the running exe is under `versions/` or `ZOA_REF_HANDOVER` is set; that variable carries the protocol version and installed commit. `freeze_support()` stays first. The child gets the user's environment minus PyInstaller's.

    That environment is copied before the installed command can change it. The child also gets the name the user typed as its first argument, so usage errors and shell completion match, the null device for a stream that is missing or closed, and no window when the launcher has no console. The launcher flushes its own output first, and waits with SIGCHLD at its default, or the exit code is lost.

11. **A restart is earned.** Exit 75 is honoured only from the installed command or from a version whose marker is gone, and only when the pointer's first version is startable, is not the commit just run (`made_for` for the installed command) and was not given up on in this launch. It is never honoured after a fault in the hand-over. The session leaves through `interactive_mode`'s `finally` first. Test: `update` with nothing new ends, with no loop.

    A version that did not start and has no mark on disk is never tried again in that launch. A version with a mark is skipped by the mark; if `update` repairs it and clears the mark, it gets one more try, and a second failure ends its tries, so no command can loop.

12. **Versions only move forward.** The pointer moves only to a commit that `compare` reports `ahead` of the running one. A rollback is a revert commit. The publish job refuses a SHA not ahead of the current release's target. Sites: `update.is_newer`, `release.yml:142`.

13. **Fixed download and honest checksum.** The asset URL is built locally from the platform's asset name, not taken from `browser_download_url`. Redirects are https-only (urllib also follows http and ftp), verification is never disabled, size is capped by `assets[].size`, and the digest is required. The digest proves the bytes are complete, are what GitHub stored, and belong to the same publication as the metadata. It does not prove authorship or that tests passed.

14. **Extraction rejects, never repairs.** Before any write, each member must be relative and under the one expected top folder. It must have no `..`, `:`, backslash, trailing dot or space, device name or case-insensitive duplicate. Zip allows no links; tar uses `filter="data"` and fails closed where unsupported. `ZipFile.extract` silently rewrites such names instead. Site: `update.validate_archive`.

15. **No hand-over with more privilege than the writer.** Skip when elevated on Windows, when euid is 0, or when `versions/` is not owned by the user. Otherwise a same-account process gains elevation.

16. **Opt-out is silent.** Off or unanswered means no GitHub request. Notices go to stderr and only to a terminal. Checks are throttled from a state file, since unauthenticated 304s still count against 60 an hour. Sites: `cli.main`, `interactive_mode`, `commands.py`.

17. **The on-disk and environment protocol is permanent.** Before publishing, CI starts the new build from the previous release's launcher. Files shared in `~/.zoa-ref` stay readable by older versions, since fallback runs them.

The publish job keeps its 20-minute limit. A normal publish takes well under a minute, so only a hang reaches it, and a hang after the delete leaves no release with or without a limit. The limit lets the next publish repair it. The check in invariant 12 is still to be added to that job.

## What the next steps must respect

The launcher can't change later, so the download and update steps fit what it does.

- `update` clears a mark last, just before it writes the pointer. A mark cleared within about 50 ms of the session's own start can be written again after it.
- A restart repeats the original arguments, so only an interactive session exits 75, never a one-shot `zoa update`.
- A restart goes only to the pointer's first version, never back to the installed copy.
- `ZOA_REF_HANDOVER` carries the installed commit, and `_run_as_child` drops it: the updater saves it first.
- The pointer allows exactly its three keys and one or two commits. Anything more needs another file.
- Closing a terminal can deliver SIGHUP to the child twice.
- Create `versions/` with mode 0755 or tighter: the launcher refuses a folder others can write, so a system with umask 002 would never hand over.

## What a kill leaves

| Killed during | Left behind | Recovery |
|---|---|---|
| Release query | nothing | next check |
| Holding the lock | nothing; the kernel drops it | next taker |
| Download or unpack | `.part` or `.stage-*`, invisible | next lock holder deletes them |
| After rename, before pointer | a complete folder nothing points to | next updater verifies and reuses it, else deletes exe-first |
| Chromium fetch | folder without `INSTALLATION_COMPLETE` | fetched again (6b4b4fa) |
| Pointer replace | old or new pointer, never half | temp file removed under lock |
| Cleanup | old version without its exe | unstartable; next cleanup finishes |
| Power cut after rename | possibly empty files | smoke start, then invariant 7; residual |
| Launcher before spawn | an empty `run/` file | swept by age; safe, absence only means "started" |
| Launcher with a pending mark, before a later version has started | no mark | next start tries the bad version once more |
| Parent only, by SIGKILL or Task Manager | child shares the console with the shell | none; accepted. SIGTERM and SIGHUP are forwarded (invariant 8) |
| Child before marker, Ctrl+C | marker present | no mark, no fallback (invariant 8); the launcher removes the marker |
| Child before marker, Task Manager (exit 1) | marker present | falls back; false bad mark once something else starts; costs one skipped commit |
| Child after marker | nothing | code passes through, 76 included |
| Parent writing a bad mark | no mark | next start fails once more, then marks once something else has started |

## Still to measure

- `update` when the installed copy is the session: hotkey release, console modes, memory of the waiting parent.
- Two downloads under the lock, and the lock after a killed holder.
- Ctrl+C in the import window; exit codes on console close and logoff.
- Cost of the identity read and elevation check against the 70 ms.
- Longest archive path plus prefix against the 260-character limit.
- Pointer replace against a concurrent reader; staged rename under Defender.
- Playwright removing a revision the installed copy still needs: `playwright install --no-remove` keeps it.
- Linux `LD_LIBRARY_PATH` reaching the child; macOS symlinks under `filter="data"`; certificate store in frozen builds off Windows.
- Smart App Control at spawn; a dialog for a missing or corrupt DLL that blocks the start.
- The hand-over between frozen builds on macOS and Linux.
- The uv trampoline passing 75 and codes above 2^31.

Sources: [zipfile](https://docs.python.org/3/library/zipfile.html), [tarfile](https://docs.python.org/3/library/tarfile.html), [urllib.request](https://docs.python.org/3/library/urllib.request.html), [subprocess](https://docs.python.org/3/library/subprocess.html), [signal](https://docs.python.org/3/library/signal.html), [os](https://docs.python.org/3/library/os.html), [LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex), [Playwright browsers](https://playwright.dev/docs/browsers), [PyInstaller pitfalls](https://www.pyinstaller.org/en/stable/common-issues-and-pitfalls.html), [GitHub REST best practices](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).
