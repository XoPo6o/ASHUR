"""Unit tests for encrypted, draft-first GitHub Releases backup transport."""
from __future__ import annotations

import json
import re
import unittest
from urllib.parse import urlsplit, parse_qs

from prospective_github_release_backup import (
    GitHubReleaseObjectStore, GitHubReleaseError, SAFE_TAG,
    backup_and_verify_release,
)
from prospective_remote_backup import DATABASE_NAMES
from test_prospective_remote_backup import create_valid_store


class Response:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return self.payload


class FakeGitHub:
    def __init__(self):
        self.release = None
        self.assets = {}
        self.next_id = 10
        self.published = False
        self.seen_uploads = []

    def __call__(self, request, timeout=30):
        url = request.full_url
        method = request.get_method()
        if url.endswith("/repos/acme/ashur/releases") and method == "POST":
            body = json.loads(request.data)
            assert body["draft"] is True
            self.release = {
                "id": 7, "draft": True,
                "upload_url": "https://uploads.github.com/repos/acme/ashur/releases/7/assets{?name,label}",
                "html_url": "https://github.com/acme/ashur/releases/tag/test",
            }
            return Response(self.release)
        if "uploads.github.com" in url and method == "POST":
            name = parse_qs(urlsplit(url).query)["name"][0]
            self.next_id += 1
            self.assets[self.next_id] = {"name": name, "id": self.next_id, "data": request.data}
            self.seen_uploads.append(request.data)
            return Response({"name": name, "id": self.next_id})
        if url.endswith("/releases/7/assets?per_page=100") and method == "GET":
            return Response([{"name": a["name"], "id": a["id"]} for a in self.assets.values()])
        match = re.search(r"/releases/assets/(\d+)$", url)
        if match and method == "GET":
            return Response(self.assets[int(match.group(1))]["data"])
        if url.endswith("/releases/7") and method == "PATCH":
            self.published = True
            self.release["draft"] = False
            self.release["prerelease"] = False
            return Response(self.release)
        raise AssertionError(f"unexpected GitHub request: {method} {url}")


class GitHubReleaseTransportTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))
        self.api = FakeGitHub()

    def test_assets_are_encrypted_and_read_back_decrypts(self):
        store = GitHubReleaseObjectStore.create_draft(
            repository="acme/ashur", token="test-token", encryption_key=self.key,
            tag_name="ashur-b8-backup-20261203T120000Z-a1b2c3d4", opener=self.api,
        )
        plaintext = b'{"secret":"do-not-publish"}'
        store.put_object(Bucket="unused", Key="ashur-b8/test/manifest.json", Body=plaintext)
        self.assertNotIn(plaintext, self.api.seen_uploads[0])
        result = store.get_object(Bucket="unused", Key="ashur-b8/test/manifest.json")
        self.assertEqual(result["Body"].read(), plaintext)

    def test_release_is_draft_until_explicit_publish(self):
        store = GitHubReleaseObjectStore.create_draft(
            repository="acme/ashur", token="test-token", encryption_key=self.key,
            tag_name="ashur-b8-backup-20261203T120000Z-a1b2c3d4", opener=self.api,
        )
        self.assertFalse(self.api.published)
        with self.assertRaisesRegex(GitHubReleaseError, "restore drill"):
            store.publish_after_restore()
        store._restore_verified = True
        result = store.publish_after_restore()
        self.assertTrue(result["published"])
        self.assertTrue(self.api.published)

    def test_asset_overwrite_is_rejected(self):
        store = GitHubReleaseObjectStore.create_draft(
            repository="acme/ashur", token="test-token", encryption_key=self.key,
            tag_name="ashur-b8-backup-20261203T120000Z-a1b2c3d4", opener=self.api,
        )
        store.put_object(Bucket="unused", Key="ashur-b8/test/manifest.json", Body=b"one")
        with self.assertRaises(FileExistsError):
            store.put_object(Bucket="unused", Key="ashur-b8/test/manifest.json", Body=b"two")

    def test_end_to_end_backup_restore_then_publish(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp:
            databases = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name, sample_value=name)
                databases[name] = path
            result = backup_and_verify_release(
                repository="acme/ashur", token="test-token",
                encryption_key=self.key, databases=databases,
                tag_name="ashur-b8-backup-20261203T120000Z-a1b2c3d4",
                opener=self.api,
            )
        self.assertTrue(result["remote_readback_verified"])
        self.assertTrue(result["restore_verified"])
        self.assertEqual(result["restored_database_count"], 4)
        self.assertTrue(result["published"])
        self.assertTrue(self.api.published)
        self.assertEqual(len(self.api.assets), 5)

    def test_rejects_non_draft_release(self):
        release = {
            "id": 7, "draft": False,
            "upload_url": "https://uploads.github.com/repos/acme/ashur/releases/7/assets",
        }
        with self.assertRaisesRegex(ValueError, "draft"):
            GitHubReleaseObjectStore(
                repository="acme/ashur", token="token", encryption_key=self.key,
                release=release, opener=self.api,
            )

    def test_rejects_invalid_tag(self):
        self.assertFalse(SAFE_TAG.fullmatch("ashur-backup-latest"))
        with self.assertRaisesRegex(ValueError, "tag"):
            GitHubReleaseObjectStore.create_draft(
                repository="acme/ashur", token="token", encryption_key=self.key,
                tag_name="latest", opener=self.api,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
