import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cask_relay import gatekeeper as gk


class GatekeeperTests(unittest.TestCase):
    def test_app_requires_scan_and_notarization(self):
        ok = Mock(returncode=0, stdout="", stderr="")
        rejected = Mock(
            returncode=70, stdout="failed Gatekeeper requirements", stderr=""
        )
        with patch.object(gk, "run", side_effect=[ok, rejected, ok]) as run:
            self.assertFalse(gk.assess_path(Path("Test.app")))
        self.assertEqual(
            [c.args[0] for c in run.call_args_list], ["xattr", "gktool", "codesign"]
        )
        self.assertEqual(
            run.call_args_list[0].args[1:3], ("-w", "com.apple.quarantine")
        )
        with patch.object(gk, "run", return_value=ok):
            self.assertTrue(gk.assess_path(Path("Test.app")))

    def test_tool_failure_is_not_a_rejection(self):
        with (
            patch.object(
                gk, "run", return_value=Mock(returncode=1, stderr="disk error")
            ),
            self.assertRaisesRegex(RuntimeError, "disk error"),
        ):
            gk.assess_path(Path("rar"))

    def test_mismatched_download_is_not_extracted(self):
        checksum = "a" * 64
        recipe = f'  version "1.0"\n  sha256 "{checksum}"\n'
        info = json.dumps(
            {
                "casks": [
                    {
                        "full_token": "owner/tools/rar",
                        "version": "1.0",
                        "sha256": checksum,
                        "url": "https://example.org/rar.tar.gz",
                        "artifacts": [{"binary": ["rar/rar"]}],
                    }
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "rar.tar.gz"
            archive.write_bytes(b"invalid")
            with (
                patch.object(gk, "checked", side_effect=[info, "", str(archive)]),
                patch.object(gk, "extract") as extract,
                self.assertRaisesRegex(ValueError, "checksum mismatch"),
            ):
                gk.assess("owner/tools/rar", recipe, "example.org")
            extract.assert_not_called()
