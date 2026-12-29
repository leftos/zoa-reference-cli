# Auto-update

Design for updating the app by itself, for users who opt in. `branch: feat/auto-update`.

## Decisions

- **Opt-in, asked once (owner).** The question comes after the first command run in a terminal or when interactive mode first opens, whichever is first. It is never asked when output is piped or there is no keyboard. People who already have the app are asked once too. A setting turns it on or off later.
- **One-shot commands only tell (owner).** When a new version exists, a command such as `zoa atis SFO` prints its answer and then says so, naming `zoa update`. It downloads nothing.
- **Interactive mode downloads quietly (owner).** It says when the download is done. The new version then runs at the next start, or at once when the user types `update`, a new command.
- **Every push, once tests pass (owner).** Auto-update follows the rolling `latest` release. The release workflow runs the test suite first, so a commit that fails is never published.
- **Standalone and uv installs (owner).** The standalone download and `uv tool install` from GitHub both update. A checkout install only says that it updates with `git pull` and `python run.py`.
- **Built on a feature branch (owner).** It merges once an update from one real build to the next has been proven on Windows.
- **`zoa update` works whether or not the user opted in.** Typing it is consent for that one update.
- **The setting follows the existing pattern.** `setbrowser` and `sethotkey` exist, so the setting is `setupdate on|off`, kept in `~/.zoa-ref/`.

## Facts

- Each push to `main` that isn't docs-only deletes the `latest` release and creates it again, so for a moment there is none. A missing release means "no update", not an error.
- GitHub gives each release asset's SHA-256 and the release's commit. The standalone archives are 54 to 67 MB.
- A build doesn't record its own commit. `pyproject.toml`'s version never changes, so versions are compared by commit.
- `uv tool install git+https` records its commit in the package's `direct_url.json`.

## Mechanism

Measured on Windows; commands and figures are in [auto-update-measurements.md](./auto-update-measurements.md). macOS and Linux are from documentation only. The rules the code must keep, and the owner's rulings on trust, fallback and bad versions, are in [auto-update-invariants.md](./auto-update-invariants.md).

- **Hand over, never replace.** An update is unpacked to `~/.zoa-ref/versions/<commit>/`. The installed program reads one pointer file at start, before its heavy imports, and runs the version it names as a child, passing arguments, console, standard handles and exit code through. That adds about 70 ms to a start.

  Swapping the installed folder is out: it crashed an open session. `uv tool upgrade` is out: it fails under a running copy, can leave a broken install, and installs `main` rather than the tested release.
- **One download for both installs.** A uv install hands over to the same standalone build. Platforms without one (Intel Macs, ARM Linux) are only told that a new version exists.
- **Complete or not.** The archive's SHA-256 is checked against the release before unpacking, and only the pointer, written after a test start, makes a version runnable. If the new version can't start, the one before it runs the command, or else the installed one, and the bad one is skipped from then on.
- **The parent starts a child and waits, on every platform.** `os.execv` returns at once on Windows while the new copy still holds the console, and on macOS and Linux it would leave nobody to fall back. The parent records Ctrl+C, which the child handles.
- **An installed copy newer than the download wins.** Each download records which installed commit it was made for.
- **Two versions are kept**, the current and the one before; each takes about 141 MB.
- **A release can be missing for about 18 seconds** while one is published. The app treats that as "no update", and the workflow stops a newer push from interrupting a publish halfway.

The last three are the orchestrator's choices, open to the owner.

## Steps

1. Release workflow: run the test suite first, record the commit in the build, and never interrupt a publish.
2. Invariant pass by a read-only `oracle` over the hand-over. Done: [auto-update-invariants.md](./auto-update-invariants.md).
3. Hand-over at start, with the fallback, proven with two frozen builds.
4. Check and download: the release query, the checksum, the unpack, and clearing old versions. Create `versions/` with mode 0755, or the hand-over refuses it under umask 002. Install Chromium with `--no-remove` (Playwright 1.63 and later): without it an install deletes the browsers other Playwright versions use, so a new version would take the installed copy's.
5. The front ends: the opt-in question, `setupdate on|off`, `zoa update`, `update` in interactive mode, and the line one-shot commands print.
6. One real release updating to the next on Windows, for a standalone and a uv install. Then the merge.

Not measured yet: `update` typed while the installed copy itself is running, two copies downloading at once, and SmartScreen.
