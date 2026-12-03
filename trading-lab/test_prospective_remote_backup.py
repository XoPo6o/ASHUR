import io
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from prospective_remote_backup import (
    DATABASE_NAMES, create_backup, decrypt_backup, encrypt_backup,
    restore_backup, snapshot_sqlite, manifest_authentication_key,
    REGISTRY_ID, BASELINE_ID, create_s3_client, validate_backup_endpoint_url,
)


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = bytes(Body)

    def get_object(self, *, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


def create_valid_store(path, name, sample_value=None):
    metadata_table = "store_metadata" if name == "prospective-shadow" else "metadata"
    tables = {
        "market-capture": ("candles",),
        "prospective-shadow": ("daily_records",),
        "prospective-trades": ("trades",),
        "paper-observer": ("account_snapshots", "paper_trades"),
    }
    values = {"registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID}
    if name == "prospective-shadow":
        values.update({"schema_version": "1", "cohort": "B8-PROSPECTIVE-48-RESEARCH-ONLY",
                       "observation_start_utc": "2026-12-03T00:00:00Z", "source_commit": "a" * 40})
    with sqlite3.connect(path) as db:
        db.execute(f"CREATE TABLE {metadata_table}(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        db.executemany(f"INSERT INTO {metadata_table} VALUES (?,?)", sorted(values.items()))
        for table in tables[name]:
            db.execute(f"CREATE TABLE {table}(placeholder TEXT)")
        if sample_value is not None:
            db.execute("CREATE TABLE sample(value TEXT)")
            db.execute("INSERT INTO sample VALUES(?)", (sample_value,))


class ProspectiveBackupTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))

    def test_backup_endpoint_accepts_https_and_preserves_path_and_port(self):
        endpoint = "https://storage.example.test:9443/s3"
        self.assertEqual(validate_backup_endpoint_url(endpoint), endpoint)

    def test_backup_endpoint_rejects_explicitly_disallowed_cloudflare_r2(self):
        with self.assertRaisesRegex(ValueError, "Cloudflare R2 is explicitly disallowed"):
            validate_backup_endpoint_url("https://account.r2.cloudflarestorage.com")

    def test_backup_endpoint_rejects_plain_http(self):
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            validate_backup_endpoint_url("http://storage.example.test")

    def test_backup_endpoint_rejects_credentials_query_and_fragment(self):
        invalid = (
            "https://user:secret@storage.example.test",
            "https://storage.example.test?token=secret",
            "https://storage.example.test#fragment",
        )
        for endpoint in invalid:
            with self.subTest(endpoint=endpoint):
                with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                    validate_backup_endpoint_url(endpoint)

    def test_backup_endpoint_rejects_malformed_urls_and_whitespace(self):
        invalid = ("", " https://storage.example.test", "https://", "https://storage.example.test:99999")
        for endpoint in invalid:
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    validate_backup_endpoint_url(endpoint)

    def test_s3_client_rejects_http_before_importing_sdk_or_using_credentials(self):
        env = {
            "ASHUR_BACKUP_ENDPOINT_URL": "http://storage.example.test",
            "ASHUR_BACKUP_ACCESS_KEY_ID": "test-access",
            "ASHUR_BACKUP_SECRET_ACCESS_KEY": "test-secret",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch.dict("sys.modules", {"boto3": None}):
                with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                    create_s3_client()

    def test_encryption_authenticates_ciphertext_and_object_key(self):
        encrypted = encrypt_backup(b"private-data", self.key, object_key="backup/a")
        self.assertEqual(decrypt_backup(encrypted, self.key, object_key="backup/a"), b"private-data")
        with self.assertRaisesRegex(ValueError, "authentication failed"):
            decrypt_backup(encrypted, self.key, object_key="backup/b")
        damaged = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "authentication failed"):
            decrypt_backup(damaged, self.key, object_key="backup/a")

    def test_snapshot_sqlite_uses_consistent_sqlite_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source.sqlite3"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE sample(value INTEGER)")
                db.execute("INSERT INTO sample VALUES(42)")
            payload = snapshot_sqlite(path)
            self.assertTrue(payload.startswith(b"SQLite format 3\x00"))

    def test_full_backup_and_restore_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name, sample_value=name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            self.assertEqual(len(backup["objects"]), 4)
            self.assertTrue(backup["remote_readback_verified"])
            self.assertTrue(backup["manifest_key"].endswith("manifest.json"))
            restored = restore_backup(
                s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                encryption_key=self.key, destination=Path(temp) / "restored",
            )
            self.assertTrue(restored["valid"])
            self.assertEqual(len(restored["restored"]), 4)
            for item in restored["restored"]:
                with sqlite3.connect(item["path"]) as db:
                    value = db.execute("SELECT value FROM sample").fetchone()[0]
                self.assertEqual(value, item["database"])

    def test_manifest_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            object_id = ("ashur-private", backup["manifest_key"])
            import json
            manifest = json.loads(s3.objects[object_id])
            manifest["baseline_id"] = "tampered"
            s3.objects[object_id] = json.dumps(manifest).encode()
            with self.assertRaisesRegex(ValueError, "manifest authentication failed"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=Path(temp) / "restore",
                )


    def test_restore_rejects_valid_sqlite_with_wrong_store_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            manifest_id = ("ashur-private", backup["manifest_key"])
            manifest = json.loads(s3.objects[manifest_id])
            shadow_item = next(x for x in manifest["objects"] if x["database"] == "prospective-shadow")
            wrong_payload = snapshot_sqlite(sources["market-capture"])
            shadow_item["sha256"] = hashlib.sha256(wrong_payload).hexdigest()
            shadow_item["size_bytes"] = len(wrong_payload)
            s3.objects[("ashur-private", shadow_item["key"])] = encrypt_backup(
                wrong_payload, self.key, object_key=shadow_item["key"]
            )
            manifest.pop("hmac_sha256", None)
            canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            manifest["hmac_sha256"] = hmac.new(
                manifest_authentication_key(self.key), canonical, hashlib.sha256
            ).hexdigest()
            s3.objects[manifest_id] = json.dumps(
                manifest, sort_keys=True, separators=(",", ":")
            ).encode()
            destination = Path(temp) / "restore"
            with self.assertRaisesRegex(ValueError, "missing required B8 tables"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=destination,
                )
            self.assertFalse(destination.exists())

    def test_restore_rejects_incomplete_or_duplicate_manifest_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            manifest_id = ("ashur-private", backup["manifest_key"])
            manifest = json.loads(s3.objects[manifest_id])
            manifest["objects"].pop()
            manifest.pop("hmac_sha256", None)
            canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            manifest["hmac_sha256"] = hmac.new(
                manifest_authentication_key(self.key), canonical, hashlib.sha256
            ).hexdigest()
            s3.objects[manifest_id] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            destination = Path(temp) / "restore"
            with self.assertRaisesRegex(ValueError, "exactly four"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=destination,
                )
            self.assertFalse(destination.exists())

    def test_restore_refuses_nonempty_destination_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            destination = Path(temp) / "restore"
            destination.mkdir()
            sentinel = destination / "keep.txt"
            sentinel.write_text("do not overwrite")
            with self.assertRaisesRegex(ValueError, "must not already exist"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=destination,
                )
            self.assertEqual(sentinel.read_text(), "do not overwrite")



    def test_restore_fsyncs_database_files_and_directory_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            destination = Path(temp) / "durable-restore"
            with patch("prospective_remote_backup.os.fsync", wraps=os.fsync) as sync:
                result = restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=destination,
                )
            self.assertTrue(result["valid"])
            # Four database files, the staging directory, and its parent
            # directory after the atomic rename.
            self.assertEqual(sync.call_count, len(DATABASE_NAMES) + 2)

    def test_restore_publishes_all_databases_atomically(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            destination = Path(temp) / "atomic-restore"
            with patch("prospective_remote_backup.os.replace", side_effect=OSError("simulated publish failure")):
                with self.assertRaisesRegex(OSError, "simulated publish failure"):
                    restore_backup(
                        s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                        encryption_key=self.key, destination=destination,
                    )
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temp).glob(".atomic-restore.ashur-restore-*")), [])

    def test_restore_refuses_existing_empty_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key,
                now=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
            destination = Path(temp) / "restore"
            destination.mkdir()
            with self.assertRaisesRegex(ValueError, "must not already exist"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=destination,
                )
            self.assertEqual(list(destination.iterdir()), [])

    def test_backup_ids_are_unique_for_same_timestamp(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            fixed = datetime(2026, 12, 1, tzinfo=timezone.utc)
            first = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key, now=fixed,
            )
            second = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key, now=fixed,
            )
            self.assertNotEqual(first["backup_id"], second["backup_id"])


    def test_manifest_authentication_key_is_domain_separated(self):
        derived = manifest_authentication_key(self.key)
        self.assertEqual(len(derived), 32)
        self.assertNotEqual(derived, self.key)
        self.assertEqual(derived, manifest_authentication_key(self.key))

    def test_backup_refuses_partial_database_set(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "one.sqlite3"
            with sqlite3.connect(path):
                pass
            with self.assertRaisesRegex(ValueError, "all four databases"):
                create_backup(
                    FakeS3(), bucket="ashur-private",
                    databases={"market-capture": path}, encryption_key=self.key,
                )


    def test_backup_rejects_database_with_wrong_baseline_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            wrong_path = sources["prospective-trades"]
            with sqlite3.connect(wrong_path) as db:
                db.execute("UPDATE metadata SET value='wrong-baseline' WHERE key='baseline_id'")
            s3 = FakeS3()
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                create_backup(
                    s3, bucket="ashur-private", databases=sources,
                    encryption_key=self.key,
                    now=datetime(2026, 12, 1, tzinfo=timezone.utc),
                )
            self.assertFalse(any(key.endswith("/manifest.json") for _, key in s3.objects))


    def test_backup_rejects_wrong_shadow_cohort(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            with sqlite3.connect(sources["prospective-shadow"]) as db:
                db.execute("UPDATE store_metadata SET value='OTHER-COHORT' WHERE key='cohort'")
            s3 = FakeS3()
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                create_backup(
                    s3, bucket="ashur-private", databases=sources,
                    encryption_key=self.key,
                    now=datetime(2026, 12, 1, tzinfo=timezone.utc),
                )
            self.assertFalse(any(key.endswith("/manifest.json") for _, key in s3.objects))

    def test_partial_object_upload_fails_without_manifest(self):
        class PartialFailure(FakeS3):
            def __init__(self): super().__init__(); self.put_count = 0
            def put_object(self, *, Bucket, Key, Body, **kwargs):
                self.put_count += 1
                if self.put_count == 2:
                    raise OSError("simulated partial upload")
                return super().put_object(Bucket=Bucket, Key=Key, Body=Body, **kwargs)
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = PartialFailure()
            with self.assertRaisesRegex(OSError, "partial upload"):
                create_backup(s3, bucket="ashur-private", databases=sources, encryption_key=self.key)
            self.assertFalse(any(key.endswith("/manifest.json") for _, key in s3.objects))

    def test_remote_object_readback_mismatch_fails_closed(self):
        class CorruptReadback(FakeS3):
            def get_object(self, *, Bucket, Key):
                raw = self.objects[(Bucket, Key)]
                if not Key.endswith("/manifest.json"):
                    raw = raw[:-1] + bytes([raw[-1] ^ 1])
                return {"Body": io.BytesIO(raw)}
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = CorruptReadback()
            with self.assertRaisesRegex(RuntimeError, "remote read-back verification failed"):
                create_backup(s3, bucket="ashur-private", databases=sources, encryption_key=self.key)
            self.assertFalse(any(key.endswith("/manifest.json") for _, key in s3.objects))

    def test_manifest_upload_failure_does_not_report_backup_success(self):
        class ManifestFailure(FakeS3):
            def put_object(self, *, Bucket, Key, Body, **kwargs):
                if Key.endswith("/manifest.json"):
                    raise OSError("manifest upload failed")
                return super().put_object(Bucket=Bucket, Key=Key, Body=Body, **kwargs)
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = ManifestFailure()
            with self.assertRaisesRegex(OSError, "manifest upload failed"):
                create_backup(s3, bucket="ashur-private", databases=sources, encryption_key=self.key)
            self.assertFalse(any(key.endswith("/manifest.json") for _, key in s3.objects))

    def test_manifest_readback_mismatch_fails_closed(self):
        class CorruptManifestReadback(FakeS3):
            def get_object(self, *, Bucket, Key):
                raw = self.objects[(Bucket, Key)]
                if Key.endswith("/manifest.json"):
                    raw = raw + b" "
                return {"Body": io.BytesIO(raw)}
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = CorruptManifestReadback()
            with self.assertRaisesRegex(RuntimeError, "manifest read-back verification failed"):
                create_backup(s3, bucket="ashur-private", databases=sources, encryption_key=self.key)

    def test_manifest_binds_immutable_experiment_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = {}
            for name in sorted(DATABASE_NAMES):
                path = Path(temp) / f"{name}.sqlite3"
                create_valid_store(path, name)
                sources[name] = path
            s3 = FakeS3()
            backup = create_backup(
                s3, bucket="ashur-private", databases=sources,
                encryption_key=self.key, now=datetime(2026, 12, 3, tzinfo=timezone.utc),
            )
            manifest_id = ("ashur-private", backup["manifest_key"])
            manifest = json.loads(s3.objects[manifest_id])
            self.assertEqual(manifest["observation_start_utc"], "2026-12-03T00:00:00Z")
            self.assertEqual(manifest["source_commit"], "a" * 40)
            manifest["observation_start_utc"] = "2026-12-02T00:00:00Z"
            manifest.pop("hmac_sha256")
            canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            manifest["hmac_sha256"] = hmac.new(
                manifest_authentication_key(self.key), canonical, hashlib.sha256
            ).hexdigest()
            s3.objects[manifest_id] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            with self.assertRaisesRegex(ValueError, "experiment identity does not match"):
                restore_backup(
                    s3, bucket="ashur-private", manifest_key=backup["manifest_key"],
                    encryption_key=self.key, destination=Path(temp) / "tampered-restore",
                )
            self.assertFalse((Path(temp) / "tampered-restore").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
