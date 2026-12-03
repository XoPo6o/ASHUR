"""Read-only SillyDev signed-URL downloader for isolated B8 SQLite stores.

The SillyDev API key is sent only to the panel API. It is never forwarded to
the short-lived node download URL. Downloads are restricted to the isolated
ASHUR B8 directory and validated before an atomic local publish.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from prospective_remote_backup import (
    DATABASE_NAMES,
    _validate_database_bytes,
    _validate_database_identity,
)

API_ROOT = "https://sillydev.co.uk/panel/api/client"
SERVER_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,36}$")
REMOTE_PREFIX = ("/", ".local", "share", "ashur-b8")
MAX_DATABASE_BYTES = 1_900 * 1024 * 1024
MAX_TOTAL_BYTES = 6 * 1024 * 1024 * 1024


class SillyDevDownloadError(RuntimeError):
    pass


def validate_remote_database_paths(remote_paths: dict[str, str]) -> dict[str, str]:
    if not isinstance(remote_paths, dict) or set(remote_paths) != DATABASE_NAMES:
        raise ValueError("remote path map must contain exactly the four B8 database names")
    validated = {}
    seen = set()
    for name, value in remote_paths.items():
        if not isinstance(value, str) or value != value.strip():
            raise ValueError(f"remote path for {name} is missing or malformed")
        path = PurePosixPath(value)
        if (not path.is_absolute() or path.parts[:4] != REMOTE_PREFIX or ".." in path.parts
                or path.parent != PurePosixPath("/.local/share/ashur-b8")):
            raise ValueError(f"remote path for {name} must be an immediate file inside /.local/share/ashur-b8")
        if path.suffix != ".sqlite3" or path.name in ("", ".", ".."):
            raise ValueError(f"remote path for {name} must point to a SQLite database")
        if value in seen:
            raise ValueError("remote database paths must be unique")
        seen.add(value)
        validated[name] = value
    return validated



def _list_b8_files(server_id: str, api_key: str, remote_paths: dict[str, str], *, opener=urlopen) -> dict:
    query = urlencode({"directory": "/.local/share/ashur-b8"})
    url = f"{API_ROOT}/servers/{quote(server_id, safe='')}/files/list?{query}"
    request = Request(
        url,
        headers={
            "Authorization": "Bearer " + api_key,
            "Accept": "application/json",
            "User-Agent": "ASHUR-B8-offhost-backup/1.0",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=30) as response:
            payload = response.read(1024 * 1024 + 1)
    except HTTPError as exc:
        raise SillyDevDownloadError(
            f"B8 directory preflight failed with HTTP {exc.code}; refusing to download"
        ) from exc
    except URLError as exc:
        raise SillyDevDownloadError("B8 directory preflight could not reach SillyDev") from exc
    if len(payload) > 1024 * 1024:
        raise SillyDevDownloadError("B8 directory listing exceeded 1 MiB")
    try:
        entries = json.loads(payload.decode("utf-8")).get("data", [])
    except Exception as exc:
        raise SillyDevDownloadError("B8 directory listing is invalid") from exc
    if not isinstance(entries, list):
        raise SillyDevDownloadError("B8 directory listing has an unexpected shape")
    indexed = {}
    for item in entries:
        attrs = item.get("attributes", {}) if isinstance(item, dict) else {}
        name = attrs.get("name")
        if isinstance(name, str):
            indexed[name] = attrs
    result = {}
    for database, remote_path in remote_paths.items():
        name = PurePosixPath(remote_path).name
        attrs = indexed.get(name)
        if not isinstance(attrs, dict):
            raise SillyDevDownloadError(f"required B8 database is not listed: {database}")
        if attrs.get("is_file") is not True or attrs.get("is_symlink") is not False:
            raise SillyDevDownloadError(
                f"refusing B8 database that is not a regular non-symlink file: {database}"
            )
        size = attrs.get("size")
        if not isinstance(size, int) or size <= 0 or size > MAX_DATABASE_BYTES:
            raise SillyDevDownloadError(f"B8 database size is missing or outside limits: {database}")
        result[database] = size
    return result


def _panel_signed_url(server_id: str, remote_path: str, api_key: str, *, opener=urlopen) -> str:
    query = urlencode({"file": remote_path})
    url = f"{API_ROOT}/servers/{quote(server_id, safe='')}/files/download?{query}"
    request = Request(
        url,
        headers={
            "Authorization": "Bearer " + api_key,
            "Accept": "application/json",
            "User-Agent": "ASHUR-B8-offhost-backup/1.0",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=30) as response:
            payload = response.read(1024 * 1024 + 1)
    except HTTPError as exc:
        raise SillyDevDownloadError(f"SillyDev signed-download request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise SillyDevDownloadError("SillyDev panel API connection failed") from exc
    if len(payload) > 1024 * 1024:
        raise SillyDevDownloadError("SillyDev signed-download response exceeded 1 MiB")
    try:
        data = json.loads(payload.decode("utf-8"))
        attrs = data.get("attributes", {})
        signed_url = attrs.get("url")
    except Exception as exc:
        raise SillyDevDownloadError("SillyDev returned an invalid signed-download response") from exc
    if not isinstance(signed_url, str):
        raise SillyDevDownloadError("SillyDev response omitted the signed download URL")
    parsed = urlsplit(signed_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment):
        raise SillyDevDownloadError("SillyDev returned an unsafe signed download URL")
    return signed_url


def _download_signed_url(signed_url: str, destination: Path, *, opener=urlopen,
                         max_bytes: int = MAX_DATABASE_BYTES, expected_size: int | None = None) -> dict:
    # Deliberately no Authorization header: the signed URL is its own short-lived credential.
    request = Request(
        signed_url,
        headers={"Accept": "application/octet-stream", "User-Agent": "ASHUR-B8-offhost-backup/1.0"},
        method="GET",
    )
    digest = hashlib.sha256()
    size = 0
    try:
        with opener(request, timeout=90) as response, destination.open("xb") as output:
            length = response.headers.get("Content-Length") if getattr(response, "headers", None) else None
            if length and int(length) > max_bytes:
                raise SillyDevDownloadError("B8 database exceeds the per-file download limit")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise SillyDevDownloadError("B8 database exceeds the per-file download limit")
                output.write(chunk)
                digest.update(chunk)
            output.flush()
            os.fsync(output.fileno())
    except HTTPError as exc:
        raise SillyDevDownloadError(f"node signed-download failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise SillyDevDownloadError("node signed-download connection failed") from exc
    if size == 0:
        raise SillyDevDownloadError("SillyDev returned an empty database file")
    if expected_size is not None and size != expected_size:
        raise SillyDevDownloadError("downloaded B8 database size differs from the SillyDev directory listing")
    return {"size_bytes": size, "sha256": digest.hexdigest()}


def download_b8_databases(*, server_id: str, api_key: str, remote_paths: dict[str, str],
                          destination_dir: str | Path, opener=urlopen) -> dict:
    """Download exactly four B8 stores without writing anything back to SillyDev."""
    if not SERVER_ID_RE.fullmatch(server_id or ""):
        raise ValueError("invalid SillyDev server identifier")
    if not api_key or api_key.strip() != api_key:
        raise ValueError("SILLYDEV_API_KEY is missing or malformed")
    paths = validate_remote_database_paths(remote_paths)
    raw_destination = Path(destination_dir).expanduser()
    if raw_destination.is_symlink():
        raise FileExistsError("download destination must not be a symlink")
    for parent in (raw_destination, *raw_destination.parents):
        if parent.exists() and parent.is_symlink():
            raise ValueError("download destination path must not contain symlink components")
    destination = raw_destination.resolve()
    if destination.exists():
        raise FileExistsError("download destination must not already exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}.sillydev-download-", dir=destination.parent))
    results = {}
    total = 0
    try:
        listed_sizes = _list_b8_files(server_id, api_key, paths, opener=opener)
        for name in sorted(DATABASE_NAMES):
            signed_url = _panel_signed_url(server_id, paths[name], api_key, opener=opener)
            output = staging / f"{name}.sqlite3"
            details = _download_signed_url(
                signed_url, output, opener=opener, expected_size=listed_sizes[name]
            )
            total += details["size_bytes"]
            if total > MAX_TOTAL_BYTES:
                raise SillyDevDownloadError("B8 database set exceeds the total download limit")
            payload = output.read_bytes()
            _validate_database_bytes(payload)
            _validate_database_identity(name, payload)
            results[name] = {
                "file": output.name,
                "size_bytes": details["size_bytes"],
                "sha256": details["sha256"],
                "sqlite_integrity": "ok",
            }
        os.replace(staging, destination)
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        descriptor = os.open(destination.parent, flags)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {
        "valid": True,
        "server_id": server_id,
        "database_count": len(results),
        "total_size_bytes": total,
        "files": results,
        "destination": str(destination),
        "safety": {
            "panel_methods": ["GET"],
            "signed_download_auth_header": False,
            "remote_files_written": False,
            "remote_files_deleted": False,
            "server_restarted": False,
            "worker_or_ledger_accessed": False,
        },
    }
