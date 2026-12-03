"""One-shot manual B8 backup: SillyDev GET-only download, encrypted GitHub Release, read-back and restore."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from prospective_github_release_backup import backup_and_verify_release, load_encryption_key
from prospective_remote_backup import DATABASE_NAMES
from sillydev_signed_backup_download import download_b8_databases, validate_remote_database_paths

PATH_ENV = {
    "market-capture": "SILLYDEV_B8_MARKET_CAPTURE_PATH",
    "prospective-shadow": "SILLYDEV_B8_PROSPECTIVE_SHADOW_PATH",
    "prospective-trades": "SILLYDEV_B8_PROSPECTIVE_TRADES_PATH",
    "paper-observer": "SILLYDEV_B8_PAPER_OBSERVER_PATH",
}


def _required_env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value or value != value.strip():
        raise RuntimeError(f"required GitHub Actions secret/variable is missing or malformed: {name}")
    return value


def run_manual_backup(*, environ=None) -> dict:
    env = os.environ if environ is None else environ
    required = (
        "GITHUB_REPOSITORY", "GITHUB_TOKEN", "ASHUR_BACKUP_ENCRYPTION_KEY",
        "SILLYDEV_API_KEY", "SILLYDEV_SERVER_ID", "GITHUB_SHA",
        *PATH_ENV.values(),
    )
    values = {}
    for name in required:
        value = env.get(name, "")
        if not value or value != value.strip():
            raise RuntimeError(f"required GitHub Actions secret/variable is missing or malformed: {name}")
        values[name] = value

    remote_paths = {database: values[env_name] for database, env_name in PATH_ENV.items()}
    remote_paths = validate_remote_database_paths(remote_paths)
    key = load_encryption_key(values["ASHUR_BACKUP_ENCRYPTION_KEY"])
    if not __import__("re").fullmatch(r"[A-Za-z0-9-]{8,36}", values["SILLYDEV_SERVER_ID"]):
        raise RuntimeError("SILLYDEV_SERVER_ID has an invalid format")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    sha8 = values["GITHUB_SHA"][:8].lower()
    if not __import__("re").fullmatch(r"[a-f0-9]{8}", sha8):
        raise RuntimeError("GITHUB_SHA is missing or malformed")
    tag = f"ashur-b8-backup-{stamp}-{sha8}"

    with tempfile.TemporaryDirectory(prefix="ashur-b8-manual-") as temp:
        destination = Path(temp) / "downloaded-b8"
        downloaded = download_b8_databases(
            server_id=values["SILLYDEV_SERVER_ID"],
            api_key=values["SILLYDEV_API_KEY"],
            remote_paths=remote_paths,
            destination_dir=destination,
        )
        if downloaded.get("valid") is not True or downloaded.get("database_count") != len(DATABASE_NAMES):
            raise RuntimeError("SillyDev download did not validate exactly four B8 databases")
        databases = {
            name: destination / f"{name}.sqlite3"
            for name in DATABASE_NAMES
        }
        result = backup_and_verify_release(
            repository=values["GITHUB_REPOSITORY"],
            token=values["GITHUB_TOKEN"],
            encryption_key=key,
            databases=databases,
            tag_name=tag,
        )
        if (result.get("remote_readback_verified") is not True
                or result.get("restore_verified") is not True
                or result.get("restored_database_count") != 4
                or result.get("published") is not True):
            raise RuntimeError("GitHub backup read-back/restore/publish gates did not all pass")
    return {
        "status": "success",
        "backup_id": result["backup_id"],
        "release_url": result["release_url"],
        "database_count": 4,
        "remote_readback_verified": True,
        "restore_verified": True,
        "published": True,
        "temporary_plaintext_removed": True,
        "sillydev_remote_mutations": 0,
    }


if __name__ == "__main__":
    print(json.dumps(run_manual_backup(), sort_keys=True, indent=2))
