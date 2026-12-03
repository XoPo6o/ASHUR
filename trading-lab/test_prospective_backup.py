import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from prospective_backup import (
    REQUIRED_DATABASES, create_backup_bundle, upload_bundle_to_s3_compatible,
    verify_and_restore_bundle, validate_backup_endpoint_url,
)


def make_db(path: Path, label: str):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sample(value TEXT NOT NULL)")
        db.execute("INSERT INTO sample VALUES(?)", (label,))


class BackupTests(unittest.TestCase):
    def test_backup_endpoint_accepts_https_with_port_and_path(self):
        endpoint = "https://storage.example.test:9443/s3"
        self.assertEqual(validate_backup_endpoint_url(endpoint), endpoint)

    def test_backup_endpoint_rejects_http_and_non_urls(self):
        for endpoint in ("http://storage.example.test", "", "https://", " https://storage.example.test"):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    validate_backup_endpoint_url(endpoint)

    def test_backup_endpoint_rejects_embedded_credentials_query_and_fragment(self):
        invalid = (
            "https://user:secret@storage.example.test",
            "https://storage.example.test?token=secret",
            "https://storage.example.test#fragment",
        )
        for endpoint in invalid:
            with self.subTest(endpoint=endpoint):
                with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                    validate_backup_endpoint_url(endpoint)

    def test_backup_endpoint_rejects_explicitly_disallowed_cloudflare_r2(self):
        with self.assertRaisesRegex(ValueError, "Cloudflare R2 is explicitly disallowed"):
            validate_backup_endpoint_url("https://account.r2.cloudflarestorage.com")


    def test_backup_endpoint_rejects_invalid_port(self):
        with self.assertRaises(ValueError):
            validate_backup_endpoint_url("https://storage.example.test:99999")

    def test_backup_restore_round_trip_and_source_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            backups = root / "backups"
            restored = root / "restored"
            source.mkdir()
            before = {}
            for name in REQUIRED_DATABASES:
                path = source / name
                make_db(path, name)
                before[name] = hashlib.sha256(path.read_bytes()).hexdigest()

            bundle = create_backup_bundle(
                source_dir=source, backup_dir=backups,
                created_at_utc="2026-12-02T13:00:00Z",
            )
            self.assertTrue(bundle.is_file())
            result = verify_and_restore_bundle(bundle_path=bundle, restore_dir=restored)
            self.assertTrue(result["valid"])
            self.assertEqual(result["restored_count"], 4)
            for name in REQUIRED_DATABASES:
                self.assertEqual(hashlib.sha256((source/name).read_bytes()).hexdigest(), before[name])
                with sqlite3.connect(restored/name) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(db.execute("SELECT value FROM sample").fetchone()[0], name)

    def test_missing_database_blocks_complete_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            for name in REQUIRED_DATABASES[:-1]:
                make_db(source/name, name)
            with self.assertRaisesRegex(FileNotFoundError, "required B8 databases"):
                create_backup_bundle(source_dir=source, backup_dir=root/"backups")

    def test_corrupt_archive_payload_fails_hash_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            for name in REQUIRED_DATABASES:
                make_db(source/name, name)
            bundle = create_backup_bundle(source_dir=source, backup_dir=root/"backups")
            corrupt = root / "corrupt.zip"
            with ZipFile(bundle, "r") as original, ZipFile(corrupt, "w", ZIP_DEFLATED) as changed:
                for name in original.namelist():
                    data = original.read(name)
                    if name == "db/" + REQUIRED_DATABASES[-1]:
                        data = data[:-1] + bytes([data[-1] ^ 0xFF])
                    changed.writestr(name, data)
            restore_dir = root / "restore"
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_and_restore_bundle(bundle_path=corrupt, restore_dir=restore_dir)
            self.assertEqual(list(restore_dir.iterdir()), [])

    def test_s3_compatible_upload_uses_injected_client_and_hash_metadata(self):
        class FakeClient:
            def __init__(self):
                self.args = None
            def upload_file(self, filename, bucket, key, ExtraArgs):
                self.args = (filename, bucket, key, ExtraArgs)
                self.metadata = ExtraArgs["Metadata"]
                self.size = Path(filename).stat().st_size
            def head_object(self, Bucket, Key):
                return {"Metadata": self.metadata, "ContentLength": self.size}

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backup.zip"
            path.write_bytes(b"sample backup")
            client = FakeClient()
            result = upload_bundle_to_s3_compatible(
                bundle_path=path, bucket="ashur", key="b8/backup.zip",
                endpoint_url="https://example.invalid", access_key_id="access",
                secret_access_key="secret", client=client,
            )
            self.assertTrue(result["uploaded"])
            self.assertTrue(result["remote_verified"])
            self.assertEqual(client.args[1:3], ("ashur", "b8/backup.zip"))
            self.assertEqual(client.args[3]["Metadata"]["sha256"], hashlib.sha256(b"sample backup").hexdigest())


if __name__ == "__main__":
    unittest.main(verbosity=2)
