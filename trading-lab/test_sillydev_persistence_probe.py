import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("sillydev_persistence_probe.py")


class PersistenceProbeTests(unittest.TestCase):
    def _run(self, command, data_dir, project_root, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), command, "--data-dir", str(data_dir),
             "--project-root", str(project_root), "--server-id", "fa52962a", *extra],
            capture_output=True, text=True, check=False,
        )

    def _paths(self, root):
        project = root / "checkout"
        data = root / "ashur-b8-data"
        project.mkdir()
        data.mkdir()
        return project, data

    def test_arm_then_verify_passes_and_marker_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, data = self._paths(Path(tmp))
            armed = self._run("arm", data, project)
            self.assertEqual(armed.returncode, 0, armed.stdout + armed.stderr)
            arm_report = json.loads(armed.stdout)
            marker_sha = arm_report["marker_sha256"]
            verified = self._run("verify", data, project, "--expected-marker-sha256", marker_sha)
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
            report = json.loads(verified.stdout)
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(report["checks"]["marker_survived"])

    def test_arm_refuses_to_overwrite_existing_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, data = self._paths(Path(tmp))
            first = self._run("arm", data, project)
            self.assertEqual(first.returncode, 0)
            marker = data / ".ashur-b8-persistence.json"
            original = marker.read_bytes()
            second = self._run("arm", data, project)
            self.assertEqual(second.returncode, 2)
            self.assertEqual(marker.read_bytes(), original)

    def test_missing_marker_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, data = self._paths(Path(tmp))
            result = self._run("verify", data, project)
            self.assertEqual(result.returncode, 2)
            self.assertIn("marker is missing", json.loads(result.stdout)["error"])

    def test_marker_sha_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, data = self._paths(Path(tmp))
            self.assertEqual(self._run("arm", data, project).returncode, 0)
            result = self._run("verify", data, project, "--expected-marker-sha256", "0" * 64)
            self.assertEqual(result.returncode, 2)
            self.assertIn("SHA-256 differs", json.loads(result.stdout)["error"])

    def test_different_server_id_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, data = self._paths(Path(tmp))
            self.assertEqual(self._run("arm", data, project).returncode, 0)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "verify", "--data-dir", str(data),
                 "--project-root", str(project), "--server-id", "other-server"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("different SillyDev server", json.loads(result.stdout)["error"])

    def test_data_inside_checkout_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "checkout"
            data = project / "research"
            data.mkdir(parents=True)
            result = self._run("arm", data, project)
            self.assertEqual(result.returncode, 2)
            self.assertIn("outside the tracked project", json.loads(result.stdout)["error"])


if __name__ == "__main__":
    unittest.main()
