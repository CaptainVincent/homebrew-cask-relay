"""Switch installed casks listed in casks.txt to Relay."""

import argparse
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

from .recipe import recipe_shape, version_key
from .sync import digest, parse_json, tokens, validate_recipe

TAP = "captainvincent/cask-relay"
ORIGIN = "https://github.com/CaptainVincent/homebrew-cask-relay"
ROOT = Path(__file__).resolve().parent.parent
SETUP_ERRORS = (
    OSError,
    KeyError,
    TypeError,
    ValueError,
    subprocess.CalledProcessError,
    plistlib.InvalidFileException,
)


def brew(*args, capture=False):
    return subprocess.run(
        ["brew", *args],
        check=True,
        stdout=subprocess.PIPE if capture else None,
        text=True,
        env={
            **os.environ,
            "HOMEBREW_NO_AUTO_UPDATE": "1",
            "HOMEBREW_NO_ANALYTICS": "1",
            "HOMEBREW_NO_INSTALL_CLEANUP": "1",
        },
    ).stdout


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args])


def recipe_file(name):
    return Path("Casks", name[0], f"{name}.rb")


def reference(name, lock, head):
    path = recipe_file(name)
    data = git(ROOT, "show", f"{head}:{path}")
    if digest(data) != lock[name]["recipe_sha256"]:
        raise ValueError(f"Reviewed lock does not match {path}")
    text = data.decode()
    validate_recipe(name, text)
    shape = recipe_shape(text)
    if not shape or re.search(r"(?m)^\s*deprecate!", text):
        raise ValueError("Recipe needs manual review")
    app = None
    # shortcut: reviewed recipes use one literal app stanza; review new layouts.
    auto = re.findall(r"(?m)^\s*auto_updates\s+(\S+)", text)
    if auto == ["true"]:
        apps = re.findall(r'^  app "([A-Za-z0-9 ._-]+\.app)"$', text, re.MULTILINE)
        if len(apps) != 1:
            raise ValueError("Cannot determine the self-updating app bundle")
        app = apps[0]
    elif auto not in ([], ["false"]):
        raise ValueError("Unknown auto_updates setting")
    return data, shape[1], app


def absolute_path(value):
    path = Path(value.strip())
    if not path.is_absolute():
        raise ValueError("Homebrew did not report an absolute path")
    return path


def verify_tap(name, data):
    checkout = absolute_path(brew("--repository", TAP, capture=True)).resolve()
    root = Path(
        os.fsdecode(git(checkout, "rev-parse", "--show-toplevel").rstrip())
    ).resolve()
    remotes = (
        git(checkout, "remote", "get-url", "--all", "origin").decode().splitlines()
    )
    if (
        root != checkout
        or len(remotes) != 1
        or remotes[0].lower()
        not in (
            ORIGIN.lower(),
            f"{ORIGIN.lower()}.git",
        )
    ):
        raise ValueError("Relay tap does not point to the official GitHub repository")
    expected = checkout / recipe_file(name)
    matches = []
    # Homebrew can load a deeper file with the same token instead of this path.
    for directory, dirs, files in os.walk(checkout / "Casks", onerror=raise_os_error):
        if any((Path(directory) / item).is_symlink() for item in dirs):
            raise ValueError("Relay cask directory contains a symlink")
        if f"{name}.rb" in files:
            matches.append(Path(directory) / f"{name}.rb")
    if (
        matches != [expected]
        or expected.resolve() != expected
        or not expected.is_file()
    ):
        raise ValueError("Relay recipe path is unexpected or ambiguous")
    if expected.read_bytes() != data:
        raise ValueError(
            "Relay recipe differs from reviewed HEAD; align the two checkouts"
        )


def raise_os_error(error):
    raise error


def recorded_tap(metadata):
    receipt = metadata / "INSTALL_RECEIPT.json"
    try:
        return parse_json(receipt.read_bytes(), receipt)["source"]["tap"]
    except FileNotFoundError:
        return None


def installed_version(metadata, name):
    # shortcut: match Homebrew's latest timestamped snapshot for these exact tokens.
    latest = max(metadata.glob("*/*"), key=lambda item: item.name, default=None)
    if (
        latest is None
        or latest.resolve() != latest
        or not any(
            path.is_file() and not path.is_symlink()
            for ext in ("json", "internal.json", "rb")
            if (path := latest / "Casks" / f"{name}.{ext}").resolve() == path
        )
    ):
        raise ValueError("Cannot identify the installed Homebrew cask snapshot")
    return latest.parent.name


def bundle_version(metadata, app):
    path = metadata / "config.json"
    config = parse_json(path.read_bytes(), path)
    appdir = next(
        (
            config[key]["appdir"]
            for key in ("explicit", "env", "default")
            if config[key].get("appdir")
        ),
        "",
    )
    directory = Path(appdir)
    if not directory.is_absolute():
        raise ValueError("Cannot locate the installed self-updating app")
    with (directory / app / "Contents/Info.plist").open("rb") as stream:
        return plistlib.load(stream)["CFBundleShortVersionString"]


def plan(caskroom, name, target, app):
    metadata = caskroom / name / ".metadata"
    if not metadata.exists():
        return "skip", "not installed through Homebrew"
    if not metadata.is_dir() or metadata.resolve() != metadata:
        raise ValueError("Unexpected cask metadata path")
    current = installed_version(metadata, name)
    if recorded_tap(metadata) == TAP:
        return "skip", "already installed from Relay"
    pin = caskroom.parent / "var/homebrew/pinned_casks" / name
    if pin.exists() or pin.is_symlink():
        raise ValueError("Pinned in Homebrew")
    installed = version_key(current)
    if app:
        installed = max(installed, version_key(bundle_version(metadata, app)))
    if version_key(target) < installed:
        raise ValueError("Relay is older than the installed version")
    return ("reinstall" if current == target else "upgrade"), current


def migrate(caskroom, name, data, target, app, action, current):
    full = f"{TAP}/{name}"
    verify_tap(name, data)
    if plan(caskroom, name, target, app) != (action, current):
        raise ValueError("Installed state changed since planning")
    brew("trust", "--cask", full)
    print(f"{name}: trusted (or already trusted)", flush=True)
    verify_tap(name, data)
    info = parse_json(
        brew("info", "--cask", "--json=v2", full, capture=True), f"brew info ({full})"
    )["casks"]
    if (
        len(info) != 1
        or any(
            info[0].get(key) != value
            for key, value in {
                "full_token": full,
                "tap": TAP,
                "version": target,
                "installed": current,
            }.items()
        )
        or info[0].get("auto_updates") not in ((True,) if app else (False, None))
        or any(
            info[0].get(key) is not False
            for key in ("disabled", "deprecated", "pinned")
        )
    ):
        raise ValueError(
            "Homebrew's live cask state did not match the plan; trust may remain"
        )
    if app and version_key(info[0]["bundle_short_version"]) > version_key(target):
        raise ValueError("The app now reports a newer version; trust may remain")
    verify_tap(name, data)
    if plan(caskroom, name, target, app) != (action, current):
        raise ValueError("Installed state changed since planning; trust may remain")
    brew(action, "--cask", full)
    metadata = caskroom / name / ".metadata"
    if recorded_tap(metadata) != TAP or installed_version(metadata, name) != target:
        raise ValueError(
            "Homebrew finished, but the source and version could not be confirmed"
        )
    print(f"{name}: now on Relay at {target}")


def main(trust_only=False):
    parser = argparse.ArgumentParser(
        prog="trust-casks" if trust_only else "setup-casks"
    )
    if trust_only:
        parser.add_argument(
            "--apply", action="store_true", help="Grant cask trust only"
        )
    else:
        parser.add_argument(
            "--dry-run", action="store_true", help="Plan without changing Homebrew"
        )
        parser.add_argument("cask", nargs="?", help="Switch only this installed cask")
    args = parser.parse_args()
    try:
        return run(args, trust_only)
    except SETUP_ERRORS as error:
        print(f"Setup stopped: {error}", file=sys.stderr)
        return 1


def run(args, trust_only):
    names = tokens(ROOT)
    if trust_only and not args.apply:
        for name in names:
            print(f"brew trust --cask {TAP}/{name}")
        return 0
    if not trust_only and args.cask:
        if args.cask not in names:
            raise ValueError(f"Not in casks.txt: {args.cask}")
        names = [args.cask]
    tapped = TAP in brew("tap", capture=True).splitlines()
    head = git(ROOT, "rev-parse", "HEAD").decode().strip()
    lock = parse_json(
        git(ROOT, "show", f"{head}:source-lock.json"), "reviewed source-lock.json"
    )
    if trust_only:
        if not tapped:
            raise ValueError(f"Add the tap first: brew tap {TAP}")
        for name in names:
            data, _, _ = reference(name, lock, head)
            verify_tap(name, data)
            brew("trust", "--cask", f"{TAP}/{name}")
        return 0
    caskroom = absolute_path(brew("--caskroom", capture=True))
    if caskroom.name != "Caskroom" or caskroom.resolve() != caskroom:
        raise ValueError("Unexpected Homebrew Caskroom layout")
    pending = []
    failed = False
    for name in names:
        try:
            data, target, app = reference(name, lock, head)
            action, current = plan(caskroom, name, target, app)
            if action == "skip":
                print(f"{name}: skip ({current})")
                continue
            if tapped:
                verify_tap(name, data)
            print(f"{name}: {action} {current} -> {target}", flush=True)
            pending.append((name, data, target, app, action, current))
        except SETUP_ERRORS as error:
            print(f"{name}: blocked ({error})", file=sys.stderr)
            failed = True
    if pending and not tapped:
        print(f"Add {TAP} from {ORIGIN} before switching", flush=True)
        url = f"{ORIGIN}.git"
        if git(ROOT, "ls-remote", "--get-url", url).decode().strip() != url:
            raise ValueError("Git rewrites the official Relay URL; not tapping")
        if not args.dry_run:
            brew("tap", TAP, url)
    if not args.dry_run:
        for item in pending:
            try:
                migrate(caskroom, *item)
            except SETUP_ERRORS as error:
                print(f"{item[0]}: switch not confirmed ({error})", file=sys.stderr)
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    trust_only = sys.argv[1:2] == ["trust-only"]
    if trust_only:
        del sys.argv[1]
    sys.exit(main(trust_only))
