# Auto-update

Design for updating the app by itself, for users who opt in. `branch: feat/auto-update`.

## Decisions

- **Opt-in, asked once (owner).** The question comes after the first command run in a terminal or when interactive mode first opens, whichever is first. It is never asked when output is piped or there is no keyboard. People who already have the app are asked once too. A setting turns it on or off later.
- **One-shot commands only tell (owner).** When a new version exists, a command such as `zoa atis SFO` prints its answer and then says so, naming `zoa update`. It downloads nothing.
- **Interactive mode downloads quietly (owner).** It says when the download is done. The new version then runs at the next start, or at once when the user types `update`, a new command.
- **Every push, once tests pass (owner).** Auto-update follows the rolling `latest` release. The release workflow runs the test suite first, so a commit that fails is never published.
- **Standalone and uv installs (owner).** The standalone download and `uv tool install` from GitHub update themselves. A checkout install only says that it updates with `git pull` and `python run.py`.
- **Built on a feature branch (owner).** It merges once an update from one real build to the next has been proven on Windows.
- **`zoa update` works whether or not the user opted in.** Typing it is consent for that one update.
- **The setting follows the existing pattern.** `setbrowser` and `sethotkey` exist, so the setting is `setupdate on|off`, kept in `~/.zoa-ref/`.

## Facts

- Each push to `main` that isn't docs-only deletes the `latest` release and creates it again, so for a moment there is none. A missing release means "no update", not an error.
- GitHub gives each release asset's SHA-256 and the release's commit. The standalone archives are 54 to 67 MB.
- A build doesn't record its own commit. `pyproject.toml`'s version never changes, so versions are compared by commit.
- `uv tool install git+https` records its commit in the package's `direct_url.json`.

## Open

- How a running version is replaced, given that Windows locks a running program's files. Being measured: starting the newest downloaded version from the installed one, against swapping folders after exit.
