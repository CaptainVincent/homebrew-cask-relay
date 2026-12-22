"""Assess the current Mac's verified Homebrew download without installing it."""

import hashlib
import json
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from .recipe import recipe_shape


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=300)


def checked(*args):
    result = run(*args)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed: {result.stderr[-500:]}")
    return result.stdout.strip()


def assess_path(path):
    # Only mark disposable copies, never touch installed apps or the brew cache.
    rejected = False
    if path.suffix == ".app":
        marker = f"0081;{int(time.time()):x};Homebrew;{uuid.uuid4()}"
        checked("xattr", "-w", "com.apple.quarantine", marker, path)
        scan = run("gktool", "scan", path)
        if scan.returncode:
            if "Gatekeeper requirements" not in scan.stderr + scan.stdout:
                raise RuntimeError(f"Gatekeeper scan failed: {scan.stderr[-300:]}")
            rejected = True
    result = run("codesign", "--verify", "-R=notarized", "--check-notarization", path)
    if result.returncode:
        if not any(
            reason in result.stderr
            for reason in (
                "code failed to satisfy specified code requirement",
                "code object is not signed at all",
            )
        ):
            raise RuntimeError(f"Notarization check failed: {result.stderr[-300:]}")
        rejected = True
    return not rejected


def extract(archive, root, paths):
    if archive.suffix == ".dmg":
        # Keep the mount outside the extraction tree; never recursively delete it.
        mount = Path(tempfile.mkdtemp()).resolve()
        try:
            checked(
                "hdiutil",
                "attach",
                "-readonly",
                "-noautoopen",
                "-nobrowse",
                "-mountpoint",
                mount,
                archive,
            )
            try:
                for path in paths:
                    if (mount / path).resolve() != mount / path:
                        raise ValueError("Unexpected app link in disk image")
                    checked("ditto", mount / path, root / path)
            finally:
                checked("hdiutil", "detach", mount)
        finally:
            if mount.exists() and not mount.is_mount():
                mount.rmdir()
    elif archive.suffix == ".zip":
        checked("ditto", "-xk", archive, root)
    elif archive.name.endswith(".tar.gz"):
        checked("tar", "-xzf", archive, "-C", root, *paths)
    else:
        raise ValueError("Unsupported Gatekeeper archive")


def assess(full, recipe, host):
    info = json.loads(checked("brew", "info", "--cask", "--json=v2", full))["casks"]
    shape = recipe_shape(recipe)
    if len(info) != 1 or shape is None:
        raise ValueError("Cannot verify Gatekeeper input")
    cask = info[0]
    url = urlparse(cask["url"])
    if (
        cask["full_token"] != full
        or cask["version"] != shape[1]
        or cask["sha256"] not in shape[2]
        or url.scheme != "https"
        or url.hostname != host
    ):
        raise ValueError("Gatekeeper input differs from verified recipe")
    paths = [
        Path(item[kind][0])
        for item in cask["artifacts"]
        for kind in ("app", "binary")
        if kind in item
    ]
    if not paths or any(
        p.is_absolute() or ".." in p.parts or not p.parts or str(p).startswith("-")
        for p in paths
    ):
        raise ValueError("Invalid Gatekeeper artifact paths")
    checked("brew", "fetch", "--cask", full)
    archive = Path(checked("brew", "--cache", "--cask", full))
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != cask["sha256"]:
            raise ValueError("Gatekeeper download checksum mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        extract(archive, root, paths)
        results = []
        for path in paths:
            target = root / path
            if target.resolve() != target or not target.exists():
                raise ValueError(f"Missing or linked artifact: {path}")
            results.append(assess_path(target))
    passed = all(results)
    print(
        f"{full} {shape[1]} Gatekeeper/notarization: {'passed' if passed else 'rejected'}"
    )
    return passed
