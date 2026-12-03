import unittest
import json
from unittest.mock import Mock

from sillydev_storage_audit import run_audit, SillyDevAPIError


class StorageAuditTests(unittest.TestCase):
    def _getter(self, responses):
        calls = []
        def get(path, key):
            calls.append(path)
            value = responses.get(path)
            if isinstance(value, Exception):
                raise value
            if value is None:
                raise AssertionError("unexpected endpoint " + path)
            return value
        return get, calls

    def _base(self):
        return {
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1": {
                "attributes": {
                    "identifier": "fa52962a",
                    "uuid": "fa52962a-6b4e-4b44-bb26-847c56f5afc1",
                    "name": "ASHUR-PAPER-TRADING",
                    "node": "test-node",
                    "is_paid": False,
                    "status": None,
                    "limits": {"disk": 512, "memory": 256, "cpu": 25},
                    "feature_limits": {"backups": 2},
                }
            },
            "/resources?servers=fa52962a-6b4e-4b44-bb26-847c56f5afc1": {
                "data": {
                    "fa52962a-6b4e-4b44-bb26-847c56f5afc1": {
                        "attributes": {
                            "current_state": "running",
                            "resources": {"disk_bytes": 1234, "memory_bytes": 456, "uptime": 789},
                        }
                    }
                }
            },
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/files/list?directory=%2F": {"data": []},
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/files/list?directory=%2F.local%2Fshare": {"data": []},
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/files/list?directory=%2F.local%2Fshare%2Fashur": {"data": []},
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/files/list?directory=%2F.local%2Fshare%2Fashur-b8": {"data": []},
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/git": {"repository": {"repository": "XoPo6o/ASHUR", "branch": "ashur-live-shadow", "directory": "/", "auto_deploy": True, "restart_on_deploy": True}},
            "/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/schedules": {"data": []},
            "/databases": {
                "attributes": {
                    "limit": 2,
                    "owned": 1,
                    "can_create": True,
                    "quota_bytes": 52428800,
                    "versions": [
                        {"id": 3, "engine": "postgres", "name": "Postgres 17", "status": "active", "label": "recommended"}
                    ],
                    "databases": [
                        {"attributes": {
                            "id": 9, "label": "Existing", "engine": "postgres",
                            "status": "ready", "size_bytes": 1024,
                            "quota_bytes": 52428800, "suspended": False,
                            "subscription": None, "password": "DO_NOT_LEAK_ME",
                            "username": "secret-user"
                        }}
                    ]
                }
            },
        }

    def test_audit_is_read_only_and_reports_unverified_gates(self):
        getter, calls = self._getter(self._base())
        result = run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)
        self.assertEqual(result["audit"], "READ_ONLY")
        self.assertTrue(result["gates"]["server_identity_confirmed"])
        self.assertTrue(result["gates"]["free_server_confirmed"])
        self.assertEqual(result["server"]["disk_limit_mib"], 512)
        self.assertEqual(result["gates"]["restore_drill"], "NOT_RUN")
        self.assertEqual(result["git_deploy"]["deploy_directory"], "/")
        self.assertTrue(result["git_deploy"]["auto_deploy"])
        self.assertEqual(result["safety"]["http_methods_used"], ["GET"])
        self.assertEqual(len(calls), 9)
        self.assertEqual(result["account_databases"]["free_database_limit"], 2)
        self.assertEqual(result["account_databases"]["databases"][0]["size_bytes"], 1024)
        self.assertNotIn("DO_NOT_LEAK_ME", json.dumps(result))
        self.assertNotIn("secret-user", json.dumps(result))

    def test_wrong_server_identity_fails_closed(self):
        data = self._base()
        data["/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1"]["attributes"]["identifier"] = "wrong-id"
        data["/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1"]["attributes"]["uuid"] = "wrong-uuid"
        getter, _ = self._getter(data)
        with self.assertRaisesRegex(ValueError, "different server"):
            run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)

    def test_paid_server_is_reported_not_mislabeled_free(self):
        data = self._base()
        data["/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1"]["attributes"]["is_paid"] = True
        getter, _ = self._getter(data)
        result = run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)
        self.assertFalse(result["gates"]["free_server_confirmed"])

    def test_missing_schedule_permission_is_reported_as_unavailable(self):
        data = self._base()
        data["/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/schedules"] = SillyDevAPIError(403, "permission denied")
        getter, _ = self._getter(data)
        result = run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)
        self.assertEqual(result["schedules"]["status"], "UNAVAILABLE")
        self.assertEqual(result["schedules"]["http_status"], 403)

    def test_missing_directory_is_not_claimed_to_be_empty(self):
        data = self._base()
        data["/servers/fa52962a-6b4e-4b44-bb26-847c56f5afc1/files/list?directory=%2F.local%2Fshare%2Fashur-b8"] = SillyDevAPIError(404, "not found")
        getter, _ = self._getter(data)
        result = run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)
        self.assertEqual(result["directories"][3]["status"], "UNAVAILABLE")
        self.assertEqual(result["directories"][3]["http_status"], 404)

    def test_database_scope_denial_is_reported_without_secrets(self):
        data = self._base()
        data["/databases"] = SillyDevAPIError(403, "permission denied")
        getter, _ = self._getter(data)
        result = run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "sdevc_test", getter=getter)
        self.assertEqual(result["account_databases"]["status"], "UNAVAILABLE")
        self.assertEqual(result["account_databases"]["http_status"], 403)
        self.assertFalse(result["account_databases"]["credentials_logged"])

    def test_invalid_server_id_and_missing_token_rejected(self):
        with self.assertRaisesRegex(ValueError, "identifier"):
            run_audit("bad", "sdevc_test", getter=lambda *_: {})
        with self.assertRaisesRegex(ValueError, "API_KEY"):
            run_audit("fa52962a-6b4e-4b44-bb26-847c56f5afc1", "", getter=lambda *_: {})


if __name__ == "__main__":
    unittest.main()
