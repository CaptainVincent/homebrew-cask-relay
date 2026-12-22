# Maintenance

## Local checks

Run from the repository root with Python 3.11 or newer and Ruff 0.17.5.
Ruby is needed to write a recipe; native version bumps also need Homebrew.

```sh
ruff check cask_relay tests
ruff format --check cask_relay tests
python3 -m unittest discover -s tests
python3 -m cask_relay sync --dry-run   # fetches recipe metadata, not installers
python3 -m cask_relay sync             # refreshes Casks/ and source-lock.json
python3 -m cask_relay policy           # classifies changes; does not publish
```

Add supported casks to `casks.txt` and commit the list and generated files together.
The sync refuses to remove unlisted files automatically: move any installed users
first, then remove the recipe and its lock entry. Do not hand-edit generated
files without updating the lock. A publisher change, an unknown disable reason or
a missing upstream recipe stops the sync. Check Git status after an interrupted run.

## Updates

The sync fetches Homebrew recipes by commit and verifies their source hashes. It
removes only the matching `fails_gatekeeper_check` disable line, not quarantine
metadata. If the publisher has a newer release, Homebrew `livecheck` and
`bump-cask-pr --write-only` can update the local recipe. `--bump` downloads archives
but does not install apps. Run it from the registered checkout with
`python3 -m cask_relay sync --tap YOUR_GITHUB_OWNER/cask-relay --bump`.

Pushes to `main` and pull requests run the read-only checks. The maintenance
workflow runs on the default branch. Start it manually in Actions, or set
`CASK_RELAY_ENABLED` to `true` to schedule it daily. Hosted maintenance handles
one allowlisted cask at a time. A failed download, livecheck or native audit
rolls back that cask and leaves the other candidates eligible. A separate
report job marks the run red and lists failures even if a partial update merges.
See the prepare log for details. Local `sync --bump` remains all-or-nothing.

For routine candidates, including unchanged releases, CI fetches the runner's
archive through Homebrew and verifies its SHA-256 against the recipe. It checks
quarantined temporary app copies with `gktool scan` and verifies notarization
with `codesign` for each app and binary. It never starts the downloaded apps.
An expected rejection does not block Relay. A scan error rolls back that cask.
This is not a test of other architectures or proof of installation safety.

The separate `issues: write` job requests review once per open issue title if
all artifacts pass or verified Homebrew metadata is active again. In the latter
case hosted sync pauses that token before evaluating it with Homebrew. Verify
versions, publisher and platform support, then migrate users before removing
any allowlist entry, recipe or lock record. No automatic deletion occurs.

After tests and policy validation, the job opens or refreshes the same bot PR
from the default branch's freshly verified tree. Prior proposals are not carried
forward if they fail verification this time. No force push is used. A draft,
multiple bot PRs or non-bot commits require manual intervention. With no diff,
no PR is created or changed. Repository settings must allow Actions to create
PRs and allow squash merges.

Only the dispatch job needs `actions: write`. It waits for the read-only Checks
run for the exact published SHA. A separate job squash-merges only routine
strictly newer version/checksum updates after success, checking the base and
pinning the PR head. A changed base requires a rerun. Official recipe code or
provenance-only changes require owner review of the whole PR. Unexpected native
code changes are rejected and rolled back, not published. The macOS preparation
job uses a read-only GitHub token for Homebrew API calls. A separate publication
runner applies only the recipe and lock patch, then checks policy and tests again.

Leave `CASK_RELAY_ENABLED` unset until a manual maintenance run succeeds. Verify an install, a tap
migration, an upgrade, and a maintenance run in a test repository before
advertising them as supported. The local tests use fixtures for Homebrew's
networked operations.

Homebrew 7.0.21 normally checks Min and XLD against their app versions unless
`HOMEBREW_NO_UPGRADE_AUTO_UPDATES_CASKS` is set. To explicitly include them
in plain `brew upgrade`, add their names to
`HOMEBREW_UPGRADE_GREEDY_CASKS` in Homebrew's `brew.env`, keeping any existing
names. With the default config path `~/.homebrew/brew.env`, the line is
`HOMEBREW_UPGRADE_GREEDY_CASKS=min xld` (no quotes or `export`).

Upstream base: `ylluminate/homebrew-attic` at
`622231edffc2fec22c0305d9f05362396945e6c0`. Keep the BSD attribution and
publish to your own remote, never to the upstream repository.
