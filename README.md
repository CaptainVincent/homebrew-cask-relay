# Homebrew Cask Relay

A Homebrew tap for ChromeDriver, dupeGuru, Min, RAR, and XLD. Homebrew's
main tap disabled these casks after they failed its Gatekeeper check.
Downloads still come from the original publishers. This tap does not change
Gatekeeper settings or remove quarantine. macOS may still block an app.

Preview: recipes and local checks are verified, but installs, upgrades, and
GitHub Actions have not been tested end to end.

## Install

Use a Homebrew version with `brew trust --cask` (the command is present in
Homebrew 7.0.15). Replace `YOUR_GITHUB_OWNER` with the repository owner:

```sh
tap=YOUR_GITHUB_OWNER/cask-relay
brew tap "$tap"
brew trust --cask "$tap/dupeguru"
brew install --cask "$tap/dupeguru"
```

From this Git checkout, switch the installed casks in `casks.txt` to Relay:

```sh
./scripts/setup-casks --dry-run  # inspect this Mac; make no Homebrew changes
./scripts/setup-casks            # trust and switch the list
```

To switch one cask, pass its name, for example `./scripts/setup-casks chromedriver`.
The script adds the official Relay tap if needed, but will not trust an existing
checkout with a different remote or a recipe that differs from this checkout's
committed recipe and lock. If the checkouts disagree, review and align them
before trying again. A dry run with no tap installed plans from this checkout;
it cannot verify the tap until it is added.

The script uses `brew upgrade` for an update and `brew reinstall` for the same
version. It skips absent casks and those already on Relay, blocks downgrades,
and checks the recorded source and version after each switch. Check the output
for failures: changes to other casks and newly granted trust are not rolled back.

`./scripts/trust-casks` still previews trust only. Pass `--apply` to grant
individual trust without switching any casks.

Once switched, use `brew upgrade` as usual. For self-updating casks such as Min
and XLD, use `brew upgrade --cask --greedy` with the full cask name.

See the [cask list](casks.txt) and [maintenance notes](docs/maintenance.md).
Based on [homebrew-attic](https://github.com/ylluminate/homebrew-attic).
[BSD-2-Clause](LICENSE.md).
