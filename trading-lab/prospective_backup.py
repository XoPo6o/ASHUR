"""Verified local backup/restore bundle for isolated ASHUR B8 SQLite stores.

Optional S3-compatible upload is explicit and requires caller-provided credentials.
Cloudflare R2 is explicitly disallowed; no billable overage provider is approved.
This module never deletes source databases or changes the Paper worker DB.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile
from urllib.parse import urlsplit

REQUIRED_DATABASES = (
    "market-capture.sqlite3",
    "candidate-daily.sqlite3",
    "candidate-trades.sqlite3",
    "ashur-six-paper-daily.sqlite3",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sqlite_backup(source: Path, destination: Path) -> dict:
    source_uri = source.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(source_uri, uri=True, timeout=30) as src:
        src.execute("PRAGMA query_only=ON")
        with sqlite3.connect(destination, timeout=30) as dst:
            src.backup(dst)
            integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = dst.execute("PRAGMA foreign_key_check").fetchall()
            if integrity != "ok" or foreign_key_errors:
                raise RuntimeError(
                    f"backup integrity failed for {source.name}: {integrity}; foreign_keys={foreign_key_errors}"
                )
            tables = [
                row[0] for row in dst.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            row_counts = {
                table: int(dst.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
                for table in tables
            }
    return {
        "file": source.name,
        "size_bytes": destination.stat().st_size,
        "sha256": _sha256(destination),
        "sqlite_integrity": integrity,
        "tables": row_counts,
    }


def create_backup_bundle(*, source_dir: str | Path, backup_dir: str | Path,
                         created_at_utc: str | None = None) -> Path:
    source_root = Path(source_dir).expanduser().resolve()
    destination_root = Path(backup_dir).expanduser().resolve()
    if not source_root.is_dir():
        raise FileNotFoundError(f"source data directory does not exist: {source_root}")
    missing = [name for name in REQUIRED_DATABASES if not (source_root / name).is_file()]
    if missing:
        raise FileNotFoundError(f"required B8 databases are missing: {missing}")
    destination_root.mkdir(parents=True, exist_ok=True)
    stamp = (created_at_utc or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    safe_stamp = stamp.replace(":", "").replace("-", "")
    final_path = destination_root / f"ashur-b8-backup-{safe_stamp}.zip"
    if final_path.exists():
        raise FileExistsError(f"backup bundle already exists: {final_path}")

    with tempfile.TemporaryDirectory(prefix="ashur-b8-backup-", dir=destination_root) as tmp:
        staging = Path(tmp)
        db_dir = staging / "db"
        db_dir.mkdir()
        files = []
        for name in REQUIRED_DATABASES:
            source = source_root / name
            snapshot = db_dir / name
            details = _sqlite_backup(source, snapshot)
            files.append(details)
        manifest = {
            "schema_version": 1,
            "created_at_utc": created_at_utc or datetime.now(timezone.utc).isoformat(),
            "bundle_type": "ASHUR_B8_RESEARCH_BACKUP",
            "database_count": len(files),
            "files": files,
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary_zip = destination_root / (final_path.name + ".tmp")
        with ZipFile(temporary_zip, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(staging / "manifest.json", "manifest.json")
            for item in files:
                archive.write(db_dir / item["file"], f"db/{item['file']}")
        os.replace(temporary_zip, final_path)
    return final_path


def verify_and_restore_bundle(*, bundle_path: str | Path, restore_dir: str | Path) -> dict:
    bundle = Path(bundle_path).expanduser().resolve()
    destination = Path(restore_dir).expanduser().resolve()
    if not bundle.is_file():
        raise FileNotFoundError(bundle)
    destination.mkdir(parents=True, exist_ok=True)
    with ZipFile(bundle, "r") as archive:
        names = archive.namelist()
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or name.startswith("/"):
                raise ValueError(f"unsafe path in backup archive: {name}")
        if "manifest.json" not in names:
            raise ValueError("backup manifest is missing")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        if manifest.get("bundle_type") != "ASHUR_B8_RESEARCH_BACKUP":
            raise ValueError("unexpected backup bundle type")
        expected = {item["file"]: item for item in manifest.get("files", [])}
        if set(expected) != set(REQUIRED_DATABASES):
            raise ValueError("backup does not contain the complete required database set")
        for filename in expected:
            if f"db/{filename}" not in names:
                raise ValueError(f"backup database missing: {filename}")
            target = destination / filename
            if target.exists():
                raise FileExistsError(f"restore target already exists: {target}")

        restored = []
        committed = []
        with tempfile.TemporaryDirectory(prefix=".ashur-restore-", dir=destination) as temp:
            staging = Path(temp)
            for filename, details in expected.items():
                staged_file = staging / filename
                staged_file.write_bytes(archive.read(f"db/{filename}"))
                if _sha256(staged_file) != details["sha256"]:
                    raise ValueError(f"SHA-256 mismatch for restored database: {filename}")
                with sqlite3.connect(staged_file) as db:
                    integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
                    fk_errors = db.execute("PRAGMA foreign_key_check").fetchall()
                    if integrity != "ok" or fk_errors:
                        raise RuntimeError(f"restored database failed integrity check: {filename}")
                restored.append({
                    "file": filename,
                    "sha256": details["sha256"],
                    "sqlite_integrity": integrity,
                })

            try:
                for filename in expected:
                    staged_file = staging / filename
                    target = destination / filename
                    os.replace(staged_file, target)
                    committed.append(target)
            except Exception:
                for target in committed:
                    target.unlink(missing_ok=True)
                raise

    return {"valid": True, "restored_count": len(restored), "files": restored}


def validate_backup_endpoint_url(value: str) -> str:
    """Accept only a well-formed HTTPS endpoint without embedded credentials or URL extras."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("endpoint_url must be a non-empty HTTPS URL without surrounding whitespace")
    try:
        parsed = urlsplit(value)
        port = parsed.port  # validates malformed and out-of-range ports
    except ValueError as exc:
        raise ValueError("endpoint_url is malformed") from exc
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
        raise ValueError("endpoint_url must use HTTPS and contain no credentials, query, or fragment")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("endpoint_url has an invalid port")
    return value


def upload_bundle_to_s3_compatible(*, bundle_path: str | Path, bucket: str, key: str,
                                   endpoint_url: str, access_key_id: str,
                                   secret_access_key: str, client=None) -> dict:
    """Upload to an existing S3-compatible bucket (no provider is approved by default); never creates buckets."""
    bundle = Path(bundle_path).expanduser().resolve()
    if not bundle.is_file():
        raise FileNotFoundError(bundle)
    for field, value in (
        ("bucket", bucket), ("key", key), ("endpoint_url", endpoint_url),
        ("access_key_id", access_key_id), ("secret_access_key", secret_access_key),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required")
    endpoint_url = validate_backup_endpoint_url(endpoint_url)
    if client is None:
        try:
            import boto3
        except ImportError as exc:
            raise RuntimeError("optional boto3 dependency is required only for remote upload") from exc
        client = boto3.client(
            "s3", endpoint_url=endpoint_url, region_name="auto",
            aws_access_key_id=access_key_id, aws_secret_access_key=secret_access_key,
        )
    digest = _sha256(bundle)
    client.upload_file(
        str(bundle), bucket, key,
        ExtraArgs={"Metadata": {"sha256": digest, "bundle-type": "ashur-b8-research"}},
    )
    remote = client.head_object(Bucket=bucket, Key=key)
    remote_digest = remote.get("Metadata", {}).get("sha256")
    if remote_digest != digest or int(remote.get("ContentLength", -1)) != bundle.stat().st_size:
        raise RuntimeError("remote backup object verification failed")
    return {"uploaded": True, "remote_verified": True, "bucket": bucket, "key": key, "sha256": digest}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a consistent local SQLite backup bundle")
    create.add_argument("--source-dir", required=True)
    create.add_argument("--backup-dir", required=True)
    verify = commands.add_parser("verify", help="restore a bundle to a new directory and verify it")
    verify.add_argument("--bundle", required=True)
    verify.add_argument("--restore-dir", required=True)
    upload = commands.add_parser("upload", help="upload a bundle to an existing S3-compatible bucket")
    upload.add_argument("--bundle", required=True)
    upload.add_argument("--key", required=True)
    upload.add_argument("--bucket", default=os.environ.get("ASHUR_R2_BUCKET"))
    upload.add_argument("--endpoint-url", default=os.environ.get("AWS_ENDPOINT_URL"))
    upload.add_argument("--access-key-id", default=os.environ.get("AWS_ACCESS_KEY_ID"))
    upload.add_argument("--secret-access-key", default=os.environ.get("AWS_SECRET_ACCESS_KEY"))
    args = parser.parse_args(argv)

    if args.command == "create":
        result = {"bundle": str(create_backup_bundle(
            source_dir=args.source_dir, backup_dir=args.backup_dir
        ))}
    elif args.command == "verify":
        result = verify_and_restore_bundle(bundle_path=args.bundle, restore_dir=args.restore_dir)
    else:
        result = upload_bundle_to_s3_compatible(
            bundle_path=args.bundle, bucket=args.bucket, key=args.key,
            endpoint_url=args.endpoint_url, access_key_id=args.access_key_id,
            secret_access_key=args.secret_access_key,
        )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
