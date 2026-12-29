# Auto-update: how a running copy can be replaced

Status: resolved. Measured on Windows 11 (26200), uv 0.12.18, PyInstaller 6.22.3, Python 3.13.15 (frozen) and 3.14.7 (uv tool). The rig was a detached worktree at 17832b3, since removed. "Not measured" marks everything else.

## Recommendation

Use H, hand over, for both installs: download the release zip, check its SHA-256, unpack it to `~/.zoa-ref/versions/<commit>/`, and let the installed program start it as a child and wait, before the heavy imports. It adds about 70 ms to a start, passed every console, pipe and exit-code test, needs no helper and never touches a running copy, while S can crash an open session and `uv tool upgrade` exits 1 under a running copy and installs `main`, not the tested release.

Let the uv install hand over to the same downloaded standalone build: that needs neither uv nor git, and `zoa --help` took 350 ms that way against 384 ms for the uv install itself.

## Measurements

| # | What | Result |
|---|---|---|
| 1 | `--help`, unpatched frozen build, median of 7 warm runs | 310 ms (291 to 350) |
| 1 | Second frozen copy started directly | 335 ms |
| 1 | Hand-over before `zoa_ref.cli` is imported | 407 ms; second run 348 ms against 278 ms direct, so +70 ms |
| 1 | Hand-over after the imports | 646 ms, so +311 ms over the second copy |
| 1 | Waiting launcher's memory | 13 MB private, 22 MB working set |
| 2 | Exit code 7 / crash 0xC0000005 | both pass through unchanged |
| 2 | Ctrl+C in a command | child prints `Aborted!`, exit 1, as direct; needs SIGINT ignored in the launcher, else its own traceback prints too |
| 2 | 300,000 bytes piped in and out, stderr apart | same SHA-256 as direct |
| 2 | Title, console modes, prompt_toolkit (typing, Up, Ctrl+C) | same as direct, in ConPTY and in a classic console window |
| 2 | Full interactive session with its browser, left by `quit` and by Ctrl+C | same as direct, in a classic console window only |
| 2 | Console window closed | both processes end within 1.5 s |
| 2 | First process killed by Task Manager | the child keeps running |
| 2 | Started with no console (DETACHED_PROCESS) and pipes | hangs 3 of 3 with a plain `Popen`; works 3 of 3 with `stdin=`, `stdout=`, `stderr=` passed |
| 2 | `os.execv` instead of spawn and wait | broken: returns at once with exit 0, and the shell and the new copy share the console |
| 2 | `update`: child exits 75, launcher starts the newest | works in the same console, still two processes deep |
| 3 | Rename the folder, `_internal`, the exe or a loaded DLL while a copy runs | all succeed |
| 3 | Same, when the copy's working directory is the folder | folder rename fails, WinError 32 |
| 3 | Delete or overwrite the running exe or a loaded DLL | fails, access denied |
| 3 | Swap the folder under an open interactive session, then `uses FMG` | session crashes: `LookupError: unknown encoding: latin-1` |
| 4 | `direct_url.json` | holds `vcs_info.commit_id`, the full SHA |
| 4 | `uv tool upgrade`, README install, `main` moved | moves to the newest `main`; an install pinned to a commit says `Nothing to upgrade` |
| 4 | Times | install 8.0 s with an empty cache, 1.4 s warm; upgrade 0.5 to 0.7 s with nothing new, 0.7 to 0.9 s with a new commit and dependencies cached, 7.1 s when they were not |
| 4 | Upgrade with a copy running | exit 1: `zoa.exe` can't be copied (os error 32), though the packages were already replaced under the session; `zoa` still starts, on the new commit |
| 4 | Upgrade that rebuilds the environment (`--python 3.13`), copy running | exit 1 and a broken install: `ModuleNotFoundError: No module named 'zoa_ref'`, until the upgrade is run again after the copy ends |
| 4 | uv not on PATH | `shutil.which` gives None, `subprocess` raises FileNotFoundError; `zoa` itself still runs |
| 4 | H with uv: install the release's commit into its own `UV_TOOL_DIR` | 4.7 s cold, 0.4 s warm, 123 MB; hand-over 469 ms against 384 ms direct |
| 4 | Rename a finished uv install | breaks it: `uv trampoline failed to canonicalize script path` |
| 5 | Release API call, median of 5 | 95 ms, 8.6 KB |
| 5 | Release missing | HTTP 404, `"message": "Not Found"` |
| 5 | Gap with no release while publishing | about 18 s in one run (06:53:24 to 06:53:42 UTC) |
| 5 | Top folder in the archives | always the asset's name without its extension, in all three |
| 6 | SHA-256 of the 54 MB zip / unpack / rename into place | 31 ms / 0.6 to 0.7 s / 1 ms |
| 6 | First start of a freshly unpacked folder | 382 to 412 ms, then 307 to 330 ms |
| 6 | Broken new version (exe missing, empty or cut; DLL missing or cut; `base_library.zip` missing) | the installed version ran the command and exited 0 in 320 to 420 ms; the bad one was marked and skipped next time |

The API call is `GET https://api.github.com/repos/leftos/zoa-reference-cli/releases/tags/latest`. Read `target_commitish` (full SHA), `assets[].name`, `.size`, `.digest` (`sha256:...`) and `.browser_download_url`.

`releases/latest` returns 404, because the release is a prerelease. The unauthenticated limit is 60 requests an hour per IP address.

`GET .../compare/<installed>...<release>` answers `ahead`, `behind` or `identical` in 0.4 to 2.2 s. It is needed because "a different commit" is not "newer": a uv install can sit on a `main` commit that has no release yet, which was the case during this run.

## Telling complete from broken, and recovering

1. Download to a temporary file and compare its SHA-256 with the asset's digest. A half file fails this, and also fails to open (`BadZipFile`). A 404 or a mismatch means the release was replaced meanwhile: stop quietly and try later.
2. Unpack to a uniquely named temporary folder beside the target, then rename it to `versions/<commit>`. The rename is the completion mark for the frozen build.
3. Run the new exe once, then write `versions/current`.
4. The new version writes a `started` file once its imports are done. If it exits non-zero without that file, or can't be started, the launcher marks it bad, says so in one line and carries on as the installed version.

The start check does not see every damaged file: with `_asyncio.pyd` or Playwright's `node.exe` removed, the new version still started. Only the checksum covers those.

## What each breaks

**H**
- The old process can't end on `update`. It must stay as the waiting parent, or the shell takes the console back.
- Two processes per session, and killing only the first leaves the second. A kill-on-close job object would fix that but could also close a browser the app opened (not measured).
- The installed copy never changes, so a bug in the hand-over code itself can only be fixed by a manual reinstall. Keep that module small and free of app imports.
- Each version takes about 141 MB unpacked. A folder rename succeeds while a copy runs, so cleanup must delete the exe first and stop if that fails.
- A new Playwright version needs a new Chromium: about 1 GB on disk per revision. Fetch it in the download step, not at the next start.
- A reinstall by hand must win over an older downloaded version.

**S**
- Windows does not stop the swap: the rename succeeds under a running copy, which then crashes at its next late import. The helper must find every running copy itself.
- With a session open for hours the update waits for hours, and a copy started during the swap finds no program.
- It needs write access to wherever the user unzipped the app, and a second program to do the work.

**`uv tool upgrade`** has S's faults, and takes `main` whether or not its tests passed, against the ruling.

## macOS and Linux (from documentation, not measured)

- On Unix `os.execv` replaces the process under the same process ID, so no waiting parent is needed: https://docs.python.org/3/library/os.html#os.execv
- macOS quarantines files an app creates only if the app asks for it; the default is off: https://developer.apple.com/library/archive/documentation/General/Reference/InfoPlistKeyReference/Articles/LaunchServicesKeys.html. So a download by `zoa` itself should not need the `xattr` step.
- Apple silicon runs only signed code, and an ad-hoc signature is enough: https://developer.apple.com/documentation/macos-release-notes/macos-big-sur-11_0_1-universal-apps-release-notes. PyInstaller ad-hoc signs by default: https://pyinstaller.org/en/stable/feature-notes.html
- Apple warns that overwriting signed code in place can crash it later, and says to write new files instead, which H does: https://developer.apple.com/documentation/security/updating-mac-software
- On Linux a deleted file stays usable by a process that has it open: https://man7.org/linux/man-pages/man2/unlink.2.html. Files the app opens later are gone, so S is unsafe there too.

## OPEN DECISIONS

1. **What a uv install hands over to.** (a) The downloaded standalone build, recommended: one mechanism, no uv or git, always the tested release. (b) A second uv install of the release's commit: about 20 MB smaller, but needs uv and git, and takes unlocked dependency versions. Platforms with no standalone build (Intel Mac, ARM Linux) need (b) or a plain message.
2. **When the installed copy is itself newer.** (a) `versions/current` records which installed commit it was downloaded for, and is ignored when that differs, recommended: works offline. (b) Compare build dates, which a uv install doesn't record.
3. **How many versions to keep.** (a) Current and previous, recommended. (b) Current only. (c) All.
4. **The 18-second release gap.** (a) Treat 404 as "no update", as already ruled. (b) Also stop `cancel-in-progress` from cancelling a publish between its delete and create, which from reading the workflow would leave no release until the next run ends.
5. **An orphaned child when the first process is killed.** (a) Accept it, recommended. (b) A job object, after measuring its effect on opened browsers.

## Code sites a build would touch

- `src/zoa_ref/handover.py` (new, standard library only): find `versions/current`, start, wait, recover. Pass the three standard handles, ignore SIGINT while waiting, call `SetDllDirectoryW(None)` and set `PYINSTALLER_RESET_ENVIRONMENT=1`; PyInstaller documents that children inherit its DLL folder.
- `src/zoa_ref/update.py` (new): release check, download, checksum, unpack, cleanup.
- `build_exe.py`, `main`: the generated `_zoa_entry.py` calls the hand-over before importing `zoa_ref.cli`; the build records its commit.
- `pyproject.toml`, `[project.scripts]`: `zoa` points at the hand-over module's entry.
- `src/zoa_ref/cli.py`: `update` and `setupdate` commands, the notice after a one-shot command, the opt-in question.
- `src/zoa_ref/interactive.py`, `interactive_mode` and `INTERACTIVE_COMMANDS`: `update`, the background download, and leaving through the existing cleanup so the hotkey and browser are released first.
- `src/zoa_ref/commands.py`, `cli_utils.py` (help text) and `config.py` (the versions folder and the setting's file).
- `src/zoa_ref/playwright_bootstrap.py`: callable from the download step, plus the fault below.
- `.github/workflows/release.yml`: tests first, the commit passed to the build.
- `install.py` / `run.py`: a checkout install must be recognised and never hand over.
- README "Upgrading", `docs/ARCHITECTURE.md`, `docs/GLOSSARY.md`, and tests for the hand-over and the updater.

## A fault found on the way

`_chromium_already_installed` in `playwright_bootstrap.py` checks only that the browser folder exists. A Chromium download cut off halfway left a truncated `chrome-headless-shell.exe`, and interactive mode then crashed at every start (`spawn EFTYPE`) without downloading again.

Playwright writes `INSTALLATION_COMPLETE` in a finished folder; the check should look for that file. Proposed test, not run: in `tests/test_playwright_bootstrap.py`, make both required folders without the file, point `PLAYWRIGHT_BROWSERS_DIR` at them and assert `_chromium_already_installed()` is False.

## Not measured

- `update` typed in a session where the installed copy itself is the running version. The loop was tested only from a handed-over child.
- Two copies downloading at once, antivirus other than this PC's, SmartScreen, and anything on macOS or Linux.
- The hand-over was tested with two builds of the same source, never with one real release handing over to the next.
