#!/usr/bin/env python3
"""Read-only-in-scope host preflight for an isolated ASHUR B8 data directory.

The only writes are disposable probe files created below --data-dir and removed
before exit. No existing SQLite database, worker file, environment variable, or
network endpoint is read or modified.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _has_symlink_component(data_dir: Path, project_root: Path) -> bool:
    try:
        relative = data_dir.relative_to(project_root)
    except ValueError:
        return False
    current = project_root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _allowed_ignored_b8_path(data_dir: Path, project_root: Path) -> bool:
    """Allow only the dedicated ignored .local/share/ashur-b8 subtree inside SillyDev's checkout."""
    try:
        relative = data_dir.relative_to(project_root)
    except ValueError:
        return True
    if relative.parts[:3] != (".local", "share", "ashur-b8"):
        return False
    ignore_file = project_root / ".gitignore"
    if not ignore_file.is_file():
        return False
    patterns = {
        line.strip() for line in ignore_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if ".local/" not in patterns:
        return False
    current = project_root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return False
    return True


def run(data_dir_arg: str, project_root_arg: str, require_free_mib: int = 0) -> dict:
    data_dir_input = Path(data_dir_arg).expanduser()
    project_root_input = Path(project_root_arg).expanduser()
    result = {
        "status": "FAIL",
        "data_dir": str(data_dir_input),
        "project_root": str(project_root_input),
        "checks": {},
        "limitations": [
            "A single process cannot prove survival across host restart or redeploy.",
            "This probe does not inspect or modify existing databases or the live Paper worker.",
            "A successful local SQLite round-trip is not an independent off-host backup."
        ],
    }

    if not data_dir_input.is_absolute() or not project_root_input.is_absolute():
        result["error"] = "--data-dir and --project-root must both be absolute paths"
        return result

    if _has_symlink_component(data_dir_input, project_root_input):
        result["error"] = "data directory path contains a symlink component"
        return result

    data_dir = data_dir_input.resolve()
    project_root = project_root_input.resolve()
    result["data_dir"] = str(data_dir)
    result["project_root"] = str(project_root)

    if not project_root.is_dir():
        result["error"] = "project root does not exist or is not a directory"
        return result
    if not data_dir.is_dir():
        result["error"] = "data directory must already exist; refusing to create an unverified path"
        return result
    if data_dir == project_root or (
        _inside(data_dir, project_root) and not _allowed_ignored_b8_path(data_dir, project_root)
    ):
        result["error"] = (
            "data directory must be outside the checkout or inside the explicitly git-ignored "
            ".local/share/ashur-b8 directory"
        )
        return result
    if not os.access(data_dir, os.R_OK | os.W_OK | os.X_OK):
        result["error"] = "data directory lacks read/write/search permission for this process"
        return result

    usage = shutil.disk_usage(data_dir)
    result["disk"] = {
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "free_mib": round(usage.free / (1024 * 1024), 2),
        "required_free_mib": require_free_mib,
    }
    if usage.free < require_free_mib * 1024 * 1024:
        result["error"] = "free disk space is below --require-free-mib"
        return result

    result["checks"]["not_tracked_by_git"] = True
    result["checks"]["directory_permissions"] = True
    result["checks"]["disk_threshold"] = True

    try:
        with tempfile.TemporaryDirectory(prefix=".ashur-b8-preflight-", dir=data_dir) as probe:
            probe_dir = Path(probe)
            source = probe_dir / "source.sqlite3"
            backup = probe_dir / "backup.sqlite3"
            restored = probe_dir / "restored.sqlite3"

            with closing(sqlite3.connect(source)) as db:
                with db:
                    db.execute("CREATE TABLE probe (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
                    db.execute("INSERT INTO probe(value) VALUES (?)", ("b8-preflight-ok",))
                integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
                with closing(sqlite3.connect(backup)) as backup_db:
                    db.backup(backup_db)

            if integrity != "ok":
                raise RuntimeError("source SQLite integrity_check failed")
            with closing(sqlite3.connect(backup)) as backup_db:
                backup_integrity = backup_db.execute("PRAGMA integrity_check").fetchone()[0]
                backup_value = backup_db.execute("SELECT value FROM probe WHERE id=1").fetchone()
                if backup_integrity != "ok" or backup_value != ("b8-preflight-ok",):
                    raise RuntimeError("SQLite online-backup verification failed")
                with closing(sqlite3.connect(restored)) as restored_db:
                    backup_db.backup(restored_db)

            with closing(sqlite3.connect(restored)) as restored_db:
                restored_integrity = restored_db.execute("PRAGMA integrity_check").fetchone()[0]
                restored_value = restored_db.execute("SELECT value FROM probe WHERE id=1").fetchone()
                if restored_integrity != "ok" or restored_value != ("b8-preflight-ok",):
                    raise RuntimeError("SQLite restore round-trip verification failed")

            temp_rename = probe_dir / "rename-source.tmp"
            renamed = probe_dir / "rename-target.tmp"
            temp_rename.write_bytes(b"atomic-rename-probe")
            os.replace(temp_rename, renamed)
            if renamed.read_bytes() != b"atomic-rename-probe" or temp_rename.exists():
                raise RuntimeError("same-directory atomic rename probe failed")

        result["checks"]["sqlite_create_integrity_backup_restore"] = True
        result["checks"]["same_directory_atomic_rename"] = True
        result["checks"]["temporary_probe_cleanup"] = not Path(probe).exists()
        result["status"] = "PASS"
    except Exception as exc:  # report diagnostic failure without hiding it
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, help="existing absolute dedicated B8 data directory")
    parser.add_argument("--project-root", required=True, help="absolute ASHUR checkout root")
    parser.add_argument("--require-free-mib", type=int, default=0,
                        help="optional minimum free space gate; default reports space without enforcing a threshold")
    args = parser.parse_args()
    if args.require_free_mib < 0:
        parser.error("--require-free-mib cannot be negative")
    report = run(args.data_dir, args.project_root, args.require_free_mib)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
