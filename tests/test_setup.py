import contextlib
import io
import json
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cask_relay import setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.room = root / "Caskroom"
        self.tap = root / "tap"
        self.tap.mkdir()
        setup.git(self.tap, "init", "-q")
        setup.git(self.tap, "remote", "add", "origin", setup.ORIGIN)
        self.head = setup.git(setup.ROOT, "rev-parse", "HEAD").decode().strip()
        self.tapped = True
        self.calls = []
        self.info = {}
        self.keep_old_receipt = False
        self.drift_after_info = False

    def recipe(self, name):
        return self.tap / setup.recipe_file(name)

    def snapshot(self, name, version, tap):
        meta = self.room / name / ".metadata"
        # Each simulated Homebrew installation leaves a newer timestamped snapshot.
        timestamp = f"{len(list(meta.glob('*/*'))) + 1:02}"
        path = meta / version / timestamp / "Casks" / f"{name}.json"
        path.parent.mkdir(parents=True)
        path.write_text("{}")
        (meta / "INSTALL_RECEIPT.json").write_text(json.dumps({"source": {"tap": tap}}))
        return meta

    def add(self, name="chromedriver", current: str | None = "1.0"):
        path = setup.recipe_file(name)
        data = setup.git(setup.ROOT, "show", f"{self.head}:{path}")
        full = f"{setup.TAP}/{name}"
        self.recipe(name).parent.mkdir(parents=True, exist_ok=True)
        self.recipe(name).write_bytes(data)
        shape = setup.recipe_shape(data.decode())
        assert shape is not None
        target = shape[1]
        current = current or target
        self.info[full] = {
            "full_token": full,
            "tap": setup.TAP,
            "installed": current,
            "version": target,
            "disabled": False,
            "deprecated": False,
            "pinned": False,
            "auto_updates": None,
        }
        return self.snapshot(name, current, "homebrew/cask")

    def brew(self, *args, capture=False):
        self.calls.append(args)
        if args == ("tap",):
            return setup.TAP if self.tapped else "other/tap"
        if args == ("tap", setup.TAP, f"{setup.ORIGIN}.git"):
            self.tapped = True
            return None
        if args == ("--caskroom",):
            return str(self.room)
        if args == ("--repository", setup.TAP):
            return str(self.tap)
        if args[:3] == ("info", "--cask", "--json=v2"):
            if self.drift_after_info:
                self.recipe(args[-1].rsplit("/", 1)[-1]).write_text("# drift")
            return json.dumps({"casks": [self.info[args[-1]]]})
        if args[:2] == ("trust", "--cask"):
            return None
        if args[:2] in (("upgrade", "--cask"), ("reinstall", "--cask")):
            if not self.keep_old_receipt:
                name = args[-1].rsplit("/", 1)[-1]
                self.snapshot(name, self.info[args[-1]]["version"], setup.TAP)
            return None
        self.fail(f"Unexpected brew command: {args}")

    def invoke(self, *args, trust=False):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(setup, "brew", self.brew),
            patch("sys.argv", ["script", *args]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = setup.main(trust_only=trust)
        return code, out.getvalue(), err.getvalue()

    def actions(self):
        return [
            args for args in self.calls if args[0] in ("trust", "upgrade", "reinstall")
        ]

    def test_dry_run_uses_local_state_without_trust_or_evaluation(self):
        self.add()
        self.add("dupeguru", current=None)
        code, out, err = self.invoke("--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("chromedriver: upgrade 1.0", out)
        self.assertIn("dupeguru: reinstall", out)
        self.assertIn("rar: skip", out)
        self.assertFalse(self.actions())
        self.assertFalse(any(args[0] == "info" for args in self.calls))

    def test_default_switches_reviewed_upgrade_and_same_version(self):
        self.add()
        self.add("dupeguru", current=None)
        self.tapped = False
        self.assertEqual(self.invoke()[0], 0)
        self.assertIn(("tap", setup.TAP, f"{setup.ORIGIN}.git"), self.calls)
        full = setup.TAP
        self.assertEqual(
            self.actions(),
            [
                ("trust", "--cask", f"{full}/chromedriver"),
                ("upgrade", "--cask", f"{full}/chromedriver"),
                ("trust", "--cask", f"{full}/dupeguru"),
                ("reinstall", "--cask", f"{full}/dupeguru"),
            ],
        )
        self.calls.clear()
        self.assertEqual(self.invoke()[0], 0)
        self.assertFalse(self.actions())

    def test_wrong_remote_wrong_bytes_and_duplicate_are_blocked_before_trust(self):
        self.add()
        setup.git(self.tap, "remote", "set-url", "origin", "https://example.org/relay")
        self.assertIn("official GitHub", self.invoke("chromedriver")[2])
        setup.git(self.tap, "remote", "set-url", "origin", setup.ORIGIN)
        data = self.recipe("chromedriver").read_bytes()
        self.recipe("chromedriver").write_text("# mismatched recipe")
        self.assertIn("differs from reviewed HEAD", self.invoke("chromedriver")[2])
        self.recipe("chromedriver").write_bytes(data)
        extra = self.tap / "Casks/nested/duplicate/chromedriver.rb"
        extra.parent.mkdir(parents=True)
        extra.write_bytes(data)
        self.assertIn("unexpected or ambiguous", self.invoke("chromedriver")[2])
        self.assertFalse(self.actions())
        self.assertFalse(any(args[0] == "info" for args in self.calls))

    def test_pin_and_newer_self_updated_app_are_blocked_before_trust(self):
        self.add()
        pin = self.room.parent / "var/homebrew/pinned_casks/chromedriver"
        pin.parent.mkdir(parents=True)
        pin.symlink_to("missing-pin-target")
        meta = self.add("min")
        appdir = self.room.parent / "Applications"
        (meta / "config.json").write_text(
            json.dumps(
                {
                    "default": {"appdir": "/Applications"},
                    "env": {},
                    "explicit": {"appdir": str(appdir)},
                }
            )
        )
        plist = appdir / "Min.app/Contents/Info.plist"
        plist.parent.mkdir(parents=True)
        plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "999.0"}))
        code, _, err = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn("chromedriver: blocked (Pinned", err)
        self.assertIn("min: blocked (Relay is older", err)
        self.assertFalse(self.actions())

    def test_live_drift_or_unconfirmed_receipt_never_reports_success(self):
        self.add()
        data = self.recipe("chromedriver").read_bytes()
        self.drift_after_info = True
        code, out, err = self.invoke("chromedriver")
        self.assertEqual(code, 1)
        self.assertIn("trusted (or already trusted)", out)
        self.assertIn("differs from reviewed HEAD", err)
        self.assertEqual(len(self.actions()), 1)
        self.drift_after_info = False
        self.recipe("chromedriver").write_bytes(data)
        self.keep_old_receipt = True
        self.assertIn(
            "source and version could not be confirmed", self.invoke("chromedriver")[2]
        )

    def test_pin_on_first_cask_does_not_grant_trust_or_stop_second(self):
        self.add()
        self.add("dupeguru", current=None)
        pin = self.room.parent / "var/homebrew/pinned_casks/chromedriver"
        pin.parent.mkdir(parents=True)
        pin.symlink_to("missing-pin-target")
        code, _, err = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn("chromedriver: blocked", err)
        full = f"{setup.TAP}/dupeguru"
        self.assertEqual(
            self.actions(), [("trust", "--cask", full), ("reinstall", "--cask", full)]
        )

    def test_url_rewrite_blocks_tap_and_trust(self):
        self.add()
        self.tapped = False
        real_git = setup.git

        def git(path, *args):
            if args[:2] == ("ls-remote", "--get-url"):
                return b"https://example.org/relay\n"
            return real_git(path, *args)

        with patch.object(setup, "git", git):
            code, _, err = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn("Git rewrites the official Relay URL", err)
        self.assertFalse(self.actions())
        self.assertFalse(any(args[:2] == ("tap", setup.TAP) for args in self.calls))

    def test_old_cli_does_not_migrate_and_new_cli_rejects_unknown_casks(self):
        code, out, _ = self.invoke(trust=True)
        self.assertEqual(code, 0)
        for name in setup.tokens(setup.ROOT):
            self.assertIn(f"brew trust --cask {setup.TAP}/{name}", out)
        self.assertFalse(self.calls)
        self.assertEqual(self.invoke("unknown")[0], 1)
        self.assertFalse(self.calls)
        with patch.object(setup, "tokens", return_value=["chromedriver"]):
            self.add()
            self.assertEqual(self.invoke("--apply", trust=True)[0], 0)
        self.assertEqual(
            self.actions(), [("trust", "--cask", f"{setup.TAP}/chromedriver")]
        )
