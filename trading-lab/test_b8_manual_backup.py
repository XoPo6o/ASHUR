"""Unit tests for the manual B8 workflow orchestrator; no external network calls."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import b8_manual_backup as workflow


class ManualBackupWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_REPOSITORY": "XoPo6o/ASHUR",
            "GITHUB_TOKEN": "github-token",
            "ASHUR_BACKUP_ENCRYPTION_KEY": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            "SILLYDEV_API_KEY": "panel-token",
            "SILLYDEV_SERVER_ID": "fa52962a",
            "GITHUB_SHA": "abcdef0123456789",
        }
        for name in workflow.PATH_ENV.values():
            self.env[name] = f"/.local/share/ashur-b8/{name.lower()}.sqlite3"

    def test_missing_secret_or_path_fails_before_any_download(self):
        for name in ("ASHUR_BACKUP_ENCRYPTION_KEY", "SILLYDEV_API_KEY",
                     "SILLYDEV_B8_MARKET_CAPTURE_PATH"):
            env = dict(self.env)
            env.pop(name)
            with self.subTest(name=name), patch.object(workflow, "download_b8_databases") as download:
                with self.assertRaisesRegex(RuntimeError, "missing or malformed"):
                    workflow.run_manual_backup(environ=env)
                download.assert_not_called()

    def test_invalid_key_fails_before_any_download(self):
        env = dict(self.env, ASHUR_BACKUP_ENCRYPTION_KEY="not-base64")
        with patch.object(workflow, "download_b8_databases") as download:
            with self.assertRaises(ValueError):
                workflow.run_manual_backup(environ=env)
            download.assert_not_called()

    def test_rejects_wrong_remote_directory_before_any_download(self):
        env = dict(self.env, SILLYDEV_B8_PAPER_OBSERVER_PATH="/.local/share/ashur/ashur_shadow.db")
        with patch.object(workflow, "download_b8_databases") as download:
            with self.assertRaisesRegex(ValueError, "inside"):
                workflow.run_manual_backup(environ=env)
            download.assert_not_called()

    def test_runs_download_then_release_restore_pipeline(self):
        calls = []
        def fake_download(**kwargs):
            calls.append(("download", kwargs))
            from pathlib import Path
            destination = Path(kwargs["destination_dir"])
            destination.mkdir()
            for name in ("market-capture", "prospective-shadow", "prospective-trades", "paper-observer"):
                (destination / f"{name}.sqlite3").write_bytes(b"test")
            return {"valid": True, "database_count": 4}
        def fake_release(**kwargs):
            calls.append(("release", kwargs))
            self.assertEqual(set(kwargs["databases"]), {
                "market-capture", "prospective-shadow", "prospective-trades", "paper-observer"
            })
            return {
                "backup_id": "test-backup", "release_url": "https://github.com/XoPo6o/ASHUR/releases/tag/test",
                "remote_readback_verified": True, "restore_verified": True,
                "restored_database_count": 4, "published": True,
            }
        with patch.object(workflow, "download_b8_databases", side_effect=fake_download), \
             patch.object(workflow, "backup_and_verify_release", side_effect=fake_release):
            result = workflow.run_manual_backup(environ=self.env)
        self.assertEqual([call[0] for call in calls], ["download", "release"])
        self.assertTrue(result["temporary_plaintext_removed"])
        self.assertEqual(result["sillydev_remote_mutations"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
