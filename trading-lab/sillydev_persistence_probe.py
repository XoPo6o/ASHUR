#!/usr/bin/env python3
"""Two-phase persistence probe for the isolated ASHUR B8 data directory.

Run `arm` once, then restart/redeploy the SillyDev server through its panel,
then run `verify`. A successful verify proves the marker survived that specific
restart/redeploy. It does not prove provider-managed backups or off-host recovery.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import platform
import secrets
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

MARKER_NAME = ".ashur-b8-persistence.json"
MARKER_VERSION = 1


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _resolve_paths(data_dir_arg: str, project_root_arg: str) -> tuple[Path, Path]:
    data_dir_input = Path(data_dir_arg).expanduser()
    project_root_input = Path(project_root_arg).expanduser()
    if not data_dir_input.is_absolute() or not project_root_input.is_absolute():
        raise ValueError("data directory and project root must be absolute paths")
    data_dir = data_dir_input.resolve()
    project_root = project_root_input.resolve()
    if not project_root.is_dir():
        raise ValueError("project root does not exist or is not a directory")
    if not data_dir.is_dir():
        raise ValueError("data directory must already exist; refusing to create it")
    if data_dir == project_root or _inside(data_dir, project_root):
        raise ValueError("data directory must be outside the tracked project checkout")
    if not os.access(data_dir, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError("data directory lacks read/write/search permission")
    return data_dir, project_root


def _fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def arm(data_dir_arg: str, project_root_arg: str, server_id: str) -> dict:
    if not server_id or len(server_id) > 128:
        raise ValueError("a valid SillyDev server identifier is required")
    data_dir, project_root = _resolve_paths(data_dir_arg, project_root_arg)
    marker = data_dir / MARKER_NAME
    if marker.exists():
        raise FileExistsError("persistence marker already exists; refusing to overwrite it")
    record = {
        "schema_version": MARKER_VERSION,
        "server_id": server_id,
        "nonce": secrets.token_hex(24),
        "armed_at_utc": _utc_now(),
        "hostname_at_arm": platform.node(),
        "filesystem_device_at_arm": data_dir.stat().st_dev,
        "data_dir": str(data_dir),
        "project_root": str(project_root),
        "purpose": "B8 persistence verification only; no Paper DB or worker access",
    }
    payload = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".ashur-b8-marker-", suffix=".tmp", dir=data_dir, delete=False
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, marker)
        _fsync_directory(data_dir)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()
    return {
        "status": "ARMED",
        "marker_path": str(marker),
        "marker_sha256": hashlib.sha256(payload).hexdigest(),
        "server_id": server_id,
        "armed_at_utc": record["armed_at_utc"],
        "instruction": "Restart or redeploy this SillyDev server, then run the verify command against the same data directory.",
    }


def verify(
    data_dir_arg: str,
    project_root_arg: str,
    server_id: str,
    expected_marker_sha256: str | None = None,
    require_free_mib: int = 0,
) -> dict:
    data_dir, project_root = _resolve_paths(data_dir_arg, project_root_arg)
    marker = data_dir / MARKER_NAME
    if not marker.is_file():
        raise FileNotFoundError("persistence marker is missing; it did not survive or was never armed")
    payload = marker.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if expected_marker_sha256 and digest != expected_marker_sha256:
        raise ValueError("persistence marker SHA-256 differs from the armed value")
    try:
        record = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("persistence marker is unreadable or corrupted") from exc
    if record.get("schema_version") != MARKER_VERSION:
        raise ValueError("unsupported persistence marker schema")
    if record.get("server_id") != server_id:
        raise ValueError("persistence marker belongs to a different SillyDev server")
    if record.get("data_dir") != str(data_dir) or record.get("project_root") != str(project_root):
        raise ValueError("persistence marker path identity mismatch")
    if not isinstance(record.get("nonce"), str) or len(record["nonce"]) != 48:
        raise ValueError("persistence marker nonce is invalid")
    usage = shutil.disk_usage(data_dir)
    free_mib = round(usage.free / (1024 * 1024), 2)
    if usage.free < require_free_mib * 1024 * 1024:
        raise OSError("free disk space is below the required threshold")
    return {
        "status": "PASS",
        "marker_path": str(marker),
        "marker_sha256": digest,
        "server_id": server_id,
        "armed_at_utc": record["armed_at_utc"],
        "verified_at_utc": _utc_now(),
        "hostname_at_arm": record.get("hostname_at_arm"),
        "hostname_now": platform.node(),
        "hostname_changed": record.get("hostname_at_arm") != platform.node(),
        "filesystem_device_at_arm": record.get("filesystem_device_at_arm"),
        "filesystem_device_now": data_dir.stat().st_dev,
        "free_disk_mib": free_mib,
        "checks": {
            "marker_survived": True,
            "marker_sha256": not expected_marker_sha256 or digest == expected_marker_sha256,
            "server_identity": True,
            "path_identity": True,
            "free_space_threshold": True,
        },
        "limitations": [
            "This verifies only the restart/redeploy performed between arm and verify.",
            "It does not prove independent off-host backup or a restore drill.",
            "It does not inspect, open, or modify the Paper worker or any trading database.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("arm", "verify"):
        command = sub.add_parser(name)
        command.add_argument("--data-dir", required=True)
        command.add_argument("--project-root", required=True)
        command.add_argument("--server-id", required=True)
    verify_parser = sub.choices["verify"]
    verify_parser.add_argument("--expected-marker-sha256")
    verify_parser.add_argument("--require-free-mib", type=int, default=0)
    args = parser.parse_args()
    try:
        if args.command == "arm":
            result = arm(args.data_dir, args.project_root, args.server_id)
        else:
            if args.require_free_mib < 0:
                parser.error("--require-free-mib cannot be negative")
            result = verify(
                args.data_dir, args.project_root, args.server_id,
                args.expected_marker_sha256, args.require_free_mib,
            )
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}, indent=2))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
