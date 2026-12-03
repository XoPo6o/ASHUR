"""Tests for read-only SillyDev signed downloads and isolated SQLite validation."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from sillydev_signed_backup_download import (
    SillyDevDownloadError, download_b8_databases, validate_remote_database_paths,
)
from prospective_remote_backup import DATABASE_NAMES
from test_prospective_remote_backup import create_valid_store


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.offset = 0
        self.headers = {"Content-Length": str(len(payload))}
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self.payload) - self.offset
        chunk = self.payload[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk


class FakeSillyDev:
    def __init__(self, payloads):
        self.payloads = payloads
        self.api_calls = []
        self.signed_calls = []
        self.symlink_name = None
    def __call__(self, request, timeout=30):
        url = request.full_url
        if "sillydev.co.uk/panel/api/client/" in url:
            self.api_calls.append(request)
            self.assert_auth = request.get_header("Authorization")
            if "/files/list?" in url:
                entries = []
                for name, payload in self.payloads.items():
                    filename = f"{name}.sqlite3"
                    entries.append({"attributes": {
                        "name": filename, "is_file": True,
                        "is_symlink": filename == self.symlink_name,
                        "size": len(payload),
                    }})
                return FakeResponse(json.dumps({"data": entries}).encode())
            remote_path = parse_qs(urlsplit(url).query)["file"][0]
            name = Path(remote_path).stem
            return FakeResponse(json.dumps({
                "attributes": {"url": f"https://signed.example.test/{name}?sig=ephemeral"}
            }).encode())
        self.signed_calls.append(request)
        if request.get_header("Authorization") is not None:
            raise AssertionError("panel API key must never be forwarded to the signed URL")
        name = Path(urlsplit(url).path).stem
        return FakeResponse(self.payloads[name])


class SillyDevSignedDownloadTests(unittest.TestCase):
    def test_rejects_paths_outside_isolated_b8_directory(self):
        paths = {name: f"/.local/share/ashur-b8/{name}.sqlite3" for name in DATABASE_NAMES}
        paths["paper-observer"] = "/.local/share/ashur/ashur_shadow.db"
        with self.assertRaisesRegex(ValueError, "inside"):
            validate_remote_database_paths(paths)

    def test_rejects_duplicate_remote_paths(self):
        paths = {name: f"/.local/share/ashur-b8/{name}.sqlite3" for name in DATABASE_NAMES}
        paths["paper-observer"] = paths["market-capture"]
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_remote_database_paths(paths)

    def test_downloads_four_stores_without_forwarding_api_key(self):
        with tempfile.TemporaryDirectory() as temp:
            payloads = {}
            remote_paths = {}
            for name in DATABASE_NAMES:
                source = Path(temp) / f"{name}.sqlite3"
                create_valid_store(source, name, sample_value=name)
                payloads[name] = source.read_bytes()
                remote_paths[name] = f"/.local/share/ashur-b8/{name}.sqlite3"
            fake = FakeSillyDev(payloads)
            destination = Path(temp) / "downloaded"
            result = download_b8_databases(
                server_id="fa52962a", api_key="secret-panel-key",
                remote_paths=remote_paths, destination_dir=destination, opener=fake,
            )
            self.assertTrue(result["valid"])
            self.assertEqual(result["database_count"], 4)
            self.assertEqual(len(fake.api_calls), 5)
            self.assertEqual(len(fake.signed_calls), 4)
            self.assertTrue(all(call.get_header("Authorization") is None for call in fake.signed_calls))
            self.assertEqual(set(p.name for p in destination.glob("*.sqlite3")),
                             {f"{name}.sqlite3" for name in DATABASE_NAMES})

    def test_refuses_symlinked_remote_database_before_download(self):
        with tempfile.TemporaryDirectory() as temp:
            payloads = {}
            paths = {}
            for name in DATABASE_NAMES:
                source = Path(temp) / f"{name}.sqlite3"
                create_valid_store(source, name)
                payloads[name] = source.read_bytes()
                paths[name] = f"/.local/share/ashur-b8/{name}.sqlite3"
            fake = FakeSillyDev(payloads)
            fake.symlink_name = "market-capture.sqlite3"
            with self.assertRaisesRegex(SillyDevDownloadError, "non-symlink"):
                download_b8_databases(
                    server_id="fa52962a", api_key="panel-key",
                    remote_paths=paths, destination_dir=Path(temp) / "downloaded",
                    opener=fake,
                )
            self.assertEqual(fake.signed_calls, [])

    def test_refuses_existing_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "already-there"
            destination.mkdir()
            paths = {name: f"/.local/share/ashur-b8/{name}.sqlite3" for name in DATABASE_NAMES}
            with self.assertRaisesRegex(FileExistsError, "must not already exist"):
                download_b8_databases(
                    server_id="fa52962a", api_key="panel-key",
                    remote_paths=paths, destination_dir=destination, opener=FakeSillyDev({}),
                )

    def test_rejects_invalid_sqlite_payload_and_cleans_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            payloads = {name: b"not-a-database" for name in DATABASE_NAMES}
            paths = {name: f"/.local/share/ashur-b8/{name}.sqlite3" for name in DATABASE_NAMES}
            destination = Path(temp) / "downloaded"
            with self.assertRaisesRegex(ValueError, "not a SQLite database"):
                download_b8_databases(
                    server_id="fa52962a", api_key="panel-key",
                    remote_paths=paths, destination_dir=destination,
                    opener=FakeSillyDev(payloads),
                )
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temp).glob(".downloaded.sillydev-download-*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
