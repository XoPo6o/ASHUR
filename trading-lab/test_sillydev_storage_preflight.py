import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("sillydev_storage_preflight.py")


class StoragePreflightTests(unittest.TestCase):
    def _run(self, data_dir, project_root, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--data-dir", str(data_dir),
             "--project-root", str(project_root), *extra],
            capture_output=True, text=True, check=False,
        )

    def test_valid_external_directory_passes_and_cleans_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "checkout"
            data = root / "ashur-data"
            project.mkdir()
            data.mkdir()
            result = self._run(data, project)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(report["checks"]["sqlite_create_integrity_backup_restore"])
            self.assertTrue(report["checks"]["same_directory_atomic_rename"])
            self.assertEqual(list(data.iterdir()), [])

    def test_data_inside_checkout_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "checkout"
            data = project / "research-data"
            data.mkdir(parents=True)
            result = self._run(data, project)
            self.assertEqual(result.returncode, 2)
            self.assertIn("outside the tracked project checkout", json.loads(result.stdout)["error"])

    def test_missing_directory_is_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "checkout"
            project.mkdir()
            data = root / "not-created"
            result = self._run(data, project)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(data.exists())

    def test_free_space_threshold_is_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "checkout"
            data = root / "ashur-data"
            project.mkdir()
            data.mkdir()
            result = self._run(data, project, "--require-free-mib", "999999999")
            self.assertEqual(result.returncode, 2)
            self.assertIn("below --require-free-mib", json.loads(result.stdout)["error"])


if __name__ == "__main__":
    unittest.main()
