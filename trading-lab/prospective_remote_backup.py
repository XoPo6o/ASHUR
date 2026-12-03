"""Encrypted, append-only S3-compatible backup and restore utility for B8. The transport is dormant until an already-approved no-cost destination exists.

No network action occurs on import. Upload/restore only runs through explicit CLI
invocation after credentials are supplied. Backups are client-side AES-256-GCM encrypted.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"ASHUR-S3-BACKUP-V1\x00"
REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"
DATABASE_NAMES = {"market-capture", "prospective-shadow", "prospective-trades", "paper-observer"}


def load_encryption_key(value: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except Exception as exc:
        raise ValueError("backup encryption key must be base64") from exc
    if len(key) != 32:
        raise ValueError("backup encryption key must decode to exactly 32 bytes")
    return key


def manifest_authentication_key(encryption_key: bytes) -> bytes:
    if len(encryption_key) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes")
    # Domain-separate the manifest MAC key from the AES-GCM encryption key.
    return hmac.new(
        encryption_key, b"ASHUR-B8-MANIFEST-HMAC-SHA256-V1", hashlib.sha256
    ).digest()


def encrypt_backup(plaintext: bytes, key: bytes, *, object_key: str, nonce: bytes | None = None) -> bytes:
    if len(key) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes")
    nonce = nonce or os.urandom(12)
    if len(nonce) != 12:
        raise ValueError("AES-GCM nonce must be 12 bytes")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, object_key.encode("utf-8"))
    return MAGIC + nonce + ciphertext


def decrypt_backup(payload: bytes, key: bytes, *, object_key: str) -> bytes:
    if not payload.startswith(MAGIC) or len(payload) < len(MAGIC) + 12 + 16:
        raise ValueError("invalid encrypted backup envelope")
    nonce_start = len(MAGIC)
    nonce = payload[nonce_start:nonce_start + 12]
    ciphertext = payload[nonce_start + 12:]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, object_key.encode("utf-8"))
    except Exception as exc:
        raise ValueError("backup authentication failed (wrong key, object key, or damaged file)") from exc


def snapshot_sqlite(source_path: str | Path) -> bytes:
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError(source)
    with tempfile.TemporaryDirectory(prefix="ashur-sqlite-backup-") as temp:
        target = Path(temp) / "snapshot.sqlite3"
        src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
            integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"SQLite backup integrity check failed: {integrity}")
        finally:
            dst.close()
            src.close()
        return target.read_bytes()


def _validate_database_bytes(payload: bytes) -> None:
    if not payload.startswith(b"SQLite format 3\x00"):
        raise ValueError("restored object is not a SQLite database")
    with tempfile.NamedTemporaryFile(prefix="ashur-restore-check-", suffix=".sqlite3") as handle:
        handle.write(payload)
        handle.flush()
        with sqlite3.connect(f"file:{handle.name}?mode=ro", uri=True) as db:
            result = db.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"restored SQLite integrity check failed: {result}")


def _validate_database_identity(name: str, payload: bytes) -> None:
    """Reject a valid SQLite file that is not the expected B8 store."""
    expected_tables = {
        "market-capture": {"metadata", "candles"},
        "prospective-shadow": {"store_metadata", "daily_records"},
        "prospective-trades": {"metadata", "trades"},
        "paper-observer": {"metadata", "account_snapshots", "paper_trades"},
    }
    metadata_table = "store_metadata" if name == "prospective-shadow" else "metadata"
    expected_metadata = {
        "registry_id": REGISTRY_ID,
        "baseline_id": BASELINE_ID,
    }
    if name == "prospective-shadow":
        expected_metadata.update({"schema_version": "1", "cohort": "B8-PROSPECTIVE-48-RESEARCH-ONLY"})
    if name not in expected_tables:
        raise ValueError(f"unknown B8 database name: {name}")
    with tempfile.NamedTemporaryFile(prefix="ashur-identity-check-", suffix=".sqlite3") as handle:
        handle.write(payload)
        handle.flush()
        with sqlite3.connect(f"file:{handle.name}?mode=ro", uri=True) as db:
            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            if not expected_tables[name].issubset(tables):
                raise ValueError(f"{name} database is missing required B8 tables")
            try:
                metadata = dict(db.execute(f"SELECT key,value FROM {metadata_table}"))
            except sqlite3.Error as exc:
                raise ValueError(f"{name} database metadata is unreadable") from exc
    if name == "prospective-shadow":
        observation_start = metadata.get("observation_start_utc")
        source_commit = metadata.get("source_commit")
        try:
            parsed_start = datetime.fromisoformat(str(observation_start).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("prospective-shadow observation start is invalid") from exc
        if (parsed_start.tzinfo is None or parsed_start.utcoffset() != timezone.utc.utcoffset(parsed_start)
                or parsed_start.hour or parsed_start.minute or parsed_start.second or parsed_start.microsecond):
            raise ValueError("prospective-shadow observation start must be UTC midnight")
        if (not isinstance(source_commit, str) or len(source_commit) != 40
                or any(char not in "0123456789abcdef" for char in source_commit)):
            raise ValueError("prospective-shadow source commit is invalid")
        expected_metadata["observation_start_utc"] = parsed_start.isoformat().replace("+00:00", "Z")
        expected_metadata["source_commit"] = source_commit
    if metadata != expected_metadata:
        raise ValueError(f"{name} database identity mismatch")


def _read_shadow_experiment_identity(payload: bytes) -> dict:
    with tempfile.NamedTemporaryFile(prefix="ashur-experiment-identity-", suffix=".sqlite3") as handle:
        handle.write(payload)
        handle.flush()
        with sqlite3.connect(f"file:{handle.name}?mode=ro", uri=True) as db:
            metadata = dict(db.execute("SELECT key,value FROM store_metadata"))
    return {
        "observation_start_utc": metadata.get("observation_start_utc"),
        "source_commit": metadata.get("source_commit"),
    }


def validate_backup_endpoint_url(value: str) -> str:
    """Require a well-formed HTTPS endpoint before credentials reach an SDK."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("backup endpoint URL must be a non-empty HTTPS URL without surrounding whitespace")
    try:
        parsed = urlsplit(value)
        # Accessing .port also validates malformed and out-of-range port values.
        port = parsed.port
    except ValueError as exc:
        raise ValueError("backup endpoint URL is malformed") from exc
    if parsed.hostname and parsed.hostname.lower().endswith(".r2.cloudflarestorage.com"):
        raise ValueError("Cloudflare R2 is explicitly disallowed for ASHUR backups")
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("backup endpoint URL must use HTTPS and contain no credentials, query, or fragment")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("backup endpoint URL has an invalid port")
    return value


def create_s3_client():
    required = ("ASHUR_BACKUP_ENDPOINT_URL", "ASHUR_BACKUP_ACCESS_KEY_ID", "ASHUR_BACKUP_SECRET_ACCESS_KEY")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise ValueError("missing backup transport environment variables: " + ", ".join(missing))
    endpoint_url = validate_backup_endpoint_url(os.environ["ASHUR_BACKUP_ENDPOINT_URL"])
    import boto3
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=os.environ["ASHUR_BACKUP_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["ASHUR_BACKUP_SECRET_ACCESS_KEY"],
        region_name="auto",
    )


def create_backup(s3, *, bucket: str, databases: dict[str, str | Path],
                  encryption_key: bytes, now: datetime | None = None) -> dict:
    if not bucket:
        raise ValueError("backup bucket name is required")
    if set(databases) != DATABASE_NAMES:
        raise ValueError(f"backup must include all four databases: {sorted(DATABASE_NAMES)}")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(now):
        raise ValueError("backup timestamp must be timezone-aware UTC")
    backup_id = now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    prefix = f"ashur-b8/{backup_id}"
    objects = []
    experiment_identity = None
    for name, source_path in sorted(databases.items()):
        plaintext = snapshot_sqlite(source_path)
        _validate_database_identity(name, plaintext)
        if name == "prospective-shadow":
            experiment_identity = _read_shadow_experiment_identity(plaintext)
        digest = hashlib.sha256(plaintext).hexdigest()
        object_key = f"{prefix}/{name}.sqlite3.aesgcm"
        encrypted = encrypt_backup(plaintext, encryption_key, object_key=object_key)
        s3.put_object(
            Bucket=bucket, Key=object_key, Body=encrypted,
            ContentType="application/octet-stream",
            Metadata={
                "sha256": digest,
                "database": name,
                "encryption": "AES-256-GCM",
                "registry-id": REGISTRY_ID,
                "baseline-id": BASELINE_ID,
            },
        )
        # A successful PUT is not proof of durable storage: read the exact remote
        # ciphertext back, authenticate it, and verify the restored SQLite identity.
        try:
            remote_response = s3.get_object(Bucket=bucket, Key=object_key)
            remote_body = remote_response["Body"]
            remote_encrypted = remote_body.read() if hasattr(remote_body, "read") else bytes(remote_body)
            remote_plaintext = decrypt_backup(remote_encrypted, encryption_key, object_key=object_key)
            if hashlib.sha256(remote_plaintext).hexdigest() != digest:
                raise ValueError("remote plaintext digest mismatch")
            if len(remote_plaintext) != len(plaintext):
                raise ValueError("remote plaintext size mismatch")
            _validate_database_bytes(remote_plaintext)
            _validate_database_identity(name, remote_plaintext)
        except Exception as exc:
            raise RuntimeError(f"remote read-back verification failed for {name}") from exc
        objects.append({
            "database": name, "key": object_key,
            "sha256": digest, "size_bytes": len(plaintext),
        })
    manifest = {
        "format": "ASHUR-B8-S3-MANIFEST-V1",
        "registry_id": REGISTRY_ID,
        "baseline_id": BASELINE_ID,
        **(experiment_identity or {}),
        "backup_id": backup_id,
        "created_at_utc": now.isoformat(),
        "encryption": "AES-256-GCM",
        "objects": objects,
    }
    manifest_key = f"{prefix}/manifest.json"
    manifest_canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest["hmac_sha256"] = hmac.new(
        manifest_authentication_key(encryption_key), manifest_canonical, hashlib.sha256
    ).hexdigest()
    manifest_payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    s3.put_object(
        Bucket=bucket, Key=manifest_key, Body=manifest_payload,
        ContentType="application/json",
        Metadata={"registry-id": REGISTRY_ID, "baseline-id": BASELINE_ID},
    )
    try:
        remote_manifest_response = s3.get_object(Bucket=bucket, Key=manifest_key)
        remote_manifest_body = remote_manifest_response["Body"]
        remote_manifest = remote_manifest_body.read() if hasattr(remote_manifest_body, "read") else bytes(remote_manifest_body)
        if remote_manifest != manifest_payload:
            raise ValueError("remote manifest differs from uploaded manifest")
    except Exception as exc:
        raise RuntimeError("remote manifest read-back verification failed") from exc
    return {"backup_id": backup_id, "manifest_key": manifest_key, "objects": objects,
            "remote_readback_verified": True}


def _fsync_directory(path: str | Path) -> None:
    """Persist directory-entry updates on POSIX filesystems."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def restore_backup(s3, *, bucket: str, manifest_key: str,
                   encryption_key: bytes, destination: str | Path) -> dict:
    manifest_response = s3.get_object(Bucket=bucket, Key=manifest_key)
    manifest = json.loads(manifest_response["Body"].read().decode("utf-8"))
    supplied_hmac = manifest.pop("hmac_sha256", None)
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    expected_hmac = hmac.new(
        manifest_authentication_key(encryption_key), canonical, hashlib.sha256
    ).hexdigest()
    if not isinstance(supplied_hmac, str) or not hmac.compare_digest(supplied_hmac, expected_hmac):
        raise ValueError("backup manifest authentication failed")
    if manifest.get("format") != "ASHUR-B8-S3-MANIFEST-V1":
        raise ValueError("unsupported backup manifest format")
    if manifest.get("registry_id") != REGISTRY_ID or manifest.get("baseline_id") != BASELINE_ID:
        raise ValueError("backup manifest identity mismatch")
    backup_id = manifest.get("backup_id")
    if not isinstance(backup_id, str) or not backup_id or "/" in backup_id or "\\\\" in backup_id:
        raise ValueError("invalid backup ID")
    expected_prefix = f"ashur-b8/{backup_id}/"
    if manifest_key != expected_prefix + "manifest.json":
        raise ValueError("manifest key does not match backup ID")
    items = manifest.get("objects")
    if not isinstance(items, list) or len(items) != len(DATABASE_NAMES):
        raise ValueError("backup manifest must contain exactly four database objects")
    names = [item.get("database") if isinstance(item, dict) else None for item in items]
    if set(names) != DATABASE_NAMES or len(set(names)) != len(names):
        raise ValueError("backup manifest database set is incomplete or duplicated")

    # Validate and decrypt every object before creating or writing the destination.
    verified = []
    restored_experiment_identity = None
    for item in items:
        name = item["database"]
        expected_key = f"{expected_prefix}{name}.sqlite3.aesgcm"
        object_key = item.get("key")
        if object_key != expected_key:
            raise ValueError(f"unexpected object key for {name}")
        expected_digest = item.get("sha256")
        if not isinstance(expected_digest, str) or len(expected_digest) != 64 or any(
            char not in "0123456789abcdef" for char in expected_digest
        ):
            raise ValueError(f"invalid SHA-256 metadata for {name}")
        expected_size = item.get("size_bytes")
        if not isinstance(expected_size, int) or expected_size < 0:
            raise ValueError(f"invalid size metadata for {name}")
        response = s3.get_object(Bucket=bucket, Key=object_key)
        encrypted = response["Body"].read()
        plaintext = decrypt_backup(encrypted, encryption_key, object_key=object_key)
        digest = hashlib.sha256(plaintext).hexdigest()
        if digest != expected_digest or len(plaintext) != expected_size:
            raise ValueError(f"backup integrity metadata mismatch for {name}")
        _validate_database_bytes(plaintext)
        _validate_database_identity(name, plaintext)
        if name == "prospective-shadow":
            restored_experiment_identity = _read_shadow_experiment_identity(plaintext)
        verified.append((name, plaintext, digest))

    if not isinstance(restored_experiment_identity, dict):
        raise ValueError("backup is missing the prospective-shadow experiment identity")
    if (manifest.get("observation_start_utc") != restored_experiment_identity.get("observation_start_utc")
            or manifest.get("source_commit") != restored_experiment_identity.get("source_commit")):
        raise ValueError("backup manifest experiment identity does not match prospective-shadow database")

    target_dir = Path(destination)
    # Publish the restore as one directory rename. A crash or disk error while
    # staging cannot leave a seemingly complete destination with only some DBs.
    if target_dir.exists() or target_dir.is_symlink():
        raise ValueError("restore destination must not already exist")
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(
        prefix=f".{target_dir.name}.ashur-restore-", dir=target_dir.parent
    ))
    try:
        restored = []
        for name, plaintext, digest in verified:
            output = staging_dir / f"{name}.sqlite3"
            with output.open("xb") as handle:
                handle.write(plaintext)
                handle.flush()
                os.fsync(handle.fileno())
            restored.append({
                "database": name,
                "path": str(target_dir / output.name),
                "sha256": digest,
            })
        # Persist the staged filenames before publishing the directory.
        _fsync_directory(staging_dir)
        os.replace(staging_dir, target_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    # The rename is visible now; persist its parent entry as a separate step.
    # If this fails, report the durability uncertainty without deleting the
    # already-published, fully verified restore.
    _fsync_directory(target_dir.parent)
    return {"backup_id": backup_id, "restored": restored, "valid": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    upload = sub.add_parser("backup")
    upload.add_argument("--db", action="append", required=True, help="NAME=PATH; repeat for each database")
    restore = sub.add_parser("restore")
    restore.add_argument("--manifest-key", required=True)
    restore.add_argument("--destination", required=True)
    args = parser.parse_args()
    bucket = os.environ.get("ASHUR_BACKUP_BUCKET", "")
    key = load_encryption_key(os.environ.get("ASHUR_BACKUP_ENCRYPTION_KEY", ""))
    s3 = create_s3_client()
    if args.command == "backup":
        databases = {}
        for entry in args.db:
            if "=" not in entry:
                raise SystemExit("--db must use NAME=PATH")
            name, path = entry.split("=", 1)
            if name in databases:
                raise SystemExit(f"duplicate database name: {name}")
            databases[name] = path
        result = create_backup(s3, bucket=bucket, databases=databases, encryption_key=key)
    else:
        result = restore_backup(
            s3, bucket=bucket, manifest_key=args.manifest_key,
            encryption_key=key, destination=args.destination,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
