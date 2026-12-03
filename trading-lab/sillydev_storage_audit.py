#!/usr/bin/env python3
"""Read-only SillyDev B8 storage audit. Uses GET requests only; never edits or restarts a server."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://sillydev.co.uk/panel/api/client"
SERVER_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,36}$")


class SillyDevAPIError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def api_get(path: str, api_key: str, *, opener=urlopen):
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("API path must be absolute and host-relative")
    request = Request(
        API_ROOT + path,
        headers={
            "Authorization": "Bearer " + api_key,
            "Accept": "application/json",
            "User-Agent": "ASHUR-B8-read-only-storage-audit/1.0",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=20) as response:
            payload = response.read()
            if len(payload) > 2 * 1024 * 1024:
                raise ValueError("SillyDev API response exceeded 2 MiB audit limit")
            return json.loads(payload.decode("utf-8"))
    except HTTPError as exc:
        detail = "SillyDev API returned HTTP " + str(exc.code)
        try:
            body = exc.read(4096).decode("utf-8", "replace")
            data = json.loads(body)
            errors = data.get("errors", [])
            if errors and isinstance(errors[0], dict):
                detail += ": " + str(errors[0].get("detail", errors[0].get("code", "API error")))
        except Exception:
            pass
        raise SillyDevAPIError(exc.code, detail) from exc
    except URLError as exc:
        raise RuntimeError("SillyDev API connection failed: " + str(exc.reason)) from exc


def _list_directory(server_id: str, directory: str, api_key: str, *, getter=api_get) -> dict:
    query = urlencode({"directory": directory})
    try:
        result = getter(
            f"/servers/{quote(server_id, safe='')}/files/list?{query}", api_key
        )
        entries = []
        for item in result.get("data", []):
            attrs = item.get("attributes", {})
            entries.append({
                "name": attrs.get("name"),
                "is_file": attrs.get("is_file"),
                "is_symlink": attrs.get("is_symlink"),
                "size_bytes": attrs.get("size"),
                "modified_at": attrs.get("modified_at"),
            })
        return {"status": "READ", "directory": directory, "entries": entries}
    except SillyDevAPIError as exc:
        return {
            "status": "UNAVAILABLE",
            "directory": directory,
            "http_status": exc.status,
            "detail": str(exc),
        }


def _audit_account_databases(api_key: str, *, getter=api_get) -> dict:
    """Read account database capacity without ever emitting connection credentials."""
    try:
        payload = getter("/databases", api_key)
        attrs = payload.get("attributes", {})
        databases = []
        for item in attrs.get("databases", []):
            db = item.get("attributes", {})
            databases.append({
                "id": db.get("id"),
                "label": db.get("label"),
                "engine": db.get("engine"),
                "status": db.get("status"),
                "size_bytes": db.get("size_bytes"),
                "quota_bytes": db.get("quota_bytes"),
                "suspended": db.get("suspended"),
                "subscription": "paid" if db.get("subscription") else "free",
            })
        versions = [
            {
                "id": v.get("id"),
                "engine": v.get("engine"),
                "name": v.get("name"),
                "status": v.get("status"),
                "label": v.get("label"),
            }
            for v in attrs.get("versions", [])
        ]
        return {
            "status": "READ",
            "free_database_limit": attrs.get("limit"),
            "free_databases_owned": attrs.get("owned"),
            "can_create_free_database": attrs.get("can_create"),
            "free_quota_bytes_each": attrs.get("quota_bytes"),
            "databases": databases,
            "available_versions": versions,
            "credentials_exposed_by_upstream_but_redacted": True,
        }
    except SillyDevAPIError as exc:
        return {
            "status": "UNAVAILABLE",
            "http_status": exc.status,
            "detail": str(exc),
            "credentials_logged": False,
        }


def run_audit(server_id: str, api_key: str, *, getter=api_get) -> dict:
    if not SERVER_ID_RE.fullmatch(server_id):
        raise ValueError("invalid SillyDev server identifier")
    if not api_key or api_key.strip() != api_key:
        raise ValueError("SILLYDEV_API_KEY is missing or malformed")
    server_data = getter(f"/servers/{quote(server_id, safe='')}", api_key)
    attrs = server_data.get("attributes", {})
    uuid = attrs.get("uuid")
    if attrs.get("identifier") != server_id and uuid != server_id:
        raise ValueError("SillyDev returned a different server identifier")
    if not isinstance(uuid, str) or not uuid:
        raise ValueError("SillyDev server response omitted UUID")
    limits = attrs.get("limits", {})
    features = attrs.get("feature_limits", {})
    resources = {}
    resource_status = "UNAVAILABLE"
    try:
        resource_data = getter("/resources?" + urlencode({"servers": uuid}), api_key)
        stats = resource_data.get("data", {}).get(uuid, {}).get("attributes", {})
        usage = stats.get("resources", {})
        resources = {
            "current_state": stats.get("current_state"),
            "disk_used_bytes": usage.get("disk_bytes"),
            "memory_used_bytes": usage.get("memory_bytes"),
            "uptime_ms": usage.get("uptime"),
        }
        resource_status = "READ"
    except SillyDevAPIError as exc:
        resources = {"http_status": exc.status, "detail": str(exc)}
    account_databases = _audit_account_databases(api_key, getter=getter)
    directories = [
        _list_directory(server_id, "/", api_key, getter=getter),
        _list_directory(server_id, "/.local/share", api_key, getter=getter),
        _list_directory(server_id, "/.local/share/ashur", api_key, getter=getter),
        _list_directory(server_id, "/.local/share/ashur-b8", api_key, getter=getter),
    ]
    git_deploy = {"status": "UNAVAILABLE"}
    try:
        git_data = getter(f"/servers/{quote(server_id, safe='')}/git", api_key)
        linked = git_data.get("repository")
        git_deploy = {
            "status": "READ",
            "linked": bool(linked),
            "repository": linked.get("repository") if isinstance(linked, dict) else None,
            "branch": linked.get("branch") if isinstance(linked, dict) else None,
            "deploy_directory": linked.get("directory") if isinstance(linked, dict) else None,
            "auto_deploy": linked.get("auto_deploy") if isinstance(linked, dict) else None,
            "restart_on_deploy": linked.get("restart_on_deploy") if isinstance(linked, dict) else None,
            "last_deployed_at": linked.get("last_deployed_at") if isinstance(linked, dict) else None,
        }
    except SillyDevAPIError as exc:
        git_deploy = {"status": "UNAVAILABLE", "http_status": exc.status, "detail": str(exc)}
    schedules = {"status": "UNAVAILABLE"}
    try:
        schedule_data = getter(f"/servers/{quote(server_id, safe='')}/schedules", api_key)
        schedules = {
            "status": "READ",
            "items": [
                {
                    "id": item.get("attributes", {}).get("id"),
                    "name": item.get("attributes", {}).get("name"),
                    "is_active": item.get("attributes", {}).get("is_active"),
                    "cron": item.get("attributes", {}).get("cron"),
                    "last_run_at": item.get("attributes", {}).get("last_run_at"),
                    "next_run_at": item.get("attributes", {}).get("next_run_at"),
                }
                for item in schedule_data.get("data", [])
            ],
            "timezone_note": "SillyDev evaluates cron in the panel timezone; this audit does not change schedules.",
        }
    except SillyDevAPIError as exc:
        schedules = {"status": "UNAVAILABLE", "http_status": exc.status, "detail": str(exc)}
    return {
        "audit": "READ_ONLY",
        "server": {
            "identifier": attrs.get("identifier"),
            "uuid": uuid,
            "name": attrs.get("name"),
            "node": attrs.get("node"),
            "is_paid": attrs.get("is_paid"),
            "status": attrs.get("status"),
            "disk_limit_mib": limits.get("disk"),
            "memory_limit_mib": limits.get("memory"),
            "cpu_percent": limits.get("cpu"),
            "backup_slots": features.get("backups"),
        },
        "resources_status": resource_status,
        "resources": resources,
        "directories": directories,
        "account_databases": account_databases,
        "git_deploy": git_deploy,
        "schedules": schedules,
        "gates": {
            "server_identity_confirmed": True,
            "free_server_confirmed": attrs.get("is_paid") is False,
            "disk_limit_reported": isinstance(limits.get("disk"), int),
            "persistent_volume_survival": "NOT_VERIFIED_BY_READ_ONLY_API",
            "independent_off_host_backup": "NOT_CONFIGURED",
            "remote_read_back": "NOT_RUN",
            "restore_drill": "NOT_RUN",
            "scheduler_activation": "NOT_AUTHORIZED",
        },
        "safety": {
            "http_methods_used": ["GET"],
            "server_restarted": False,
            "files_written": False,
            "files_deleted": False,
            "worker_or_ledger_opened": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-id", default=os.environ.get("SILLYDEV_SERVER_ID"))
    args = parser.parse_args()
    try:
        result = run_audit(args.server_id or "", os.environ.get("SILLYDEV_API_KEY", ""))
    except Exception as exc:
        print(json.dumps({"audit": "FAILED", "error": f"{type(exc).__name__}: {exc}"}, indent=2))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
