"""Encrypted GitHub Releases transport for isolated ASHUR B8 backups.

Every release asset is client-side AES-256-GCM encrypted, including the manifest.
A release is created as a draft and is published only after remote read-back,
authenticated restore, and SQLite identity checks all pass. This module never
accesses the live Paper Worker or starts a backup automatically.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from prospective_remote_backup import (
    DATABASE_NAMES,
    create_backup,
    decrypt_backup,
    encrypt_backup,
    load_encryption_key,
    restore_backup,
)

API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
ASSET_PREFIX = "ashur-b8-"
SAFE_TAG = re.compile(r"^ashur-b8-backup-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}$")


class GitHubReleaseError(RuntimeError):
    pass


def _json_response(response) -> dict:
    try:
        payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise GitHubReleaseError("GitHub API returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise GitHubReleaseError("GitHub API returned an unexpected response")
    return payload


class GitHubReleaseObjectStore:
    """Small S3-shaped adapter over GitHub Release assets.

    The object-key-to-asset mapping is deterministic. The object key is also
    AES-GCM associated data, preventing ciphertext from being swapped between
    logical backup objects. The repository token is used only by this client.
    """

    def __init__(self, *, repository: str, token: str, encryption_key: bytes,
                 release: dict, opener=urlopen):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("repository must use owner/name form")
        if not token or not isinstance(token, str):
            raise ValueError("GitHub token is required")
        if len(encryption_key) != 32:
            raise ValueError("backup encryption key must be exactly 32 bytes")
        if not isinstance(release, dict) or not isinstance(release.get("id"), int) or release.get("draft") is not True:
            raise ValueError("a valid draft GitHub Release is required")
        upload_url = release.get("upload_url", "").split("{", 1)[0]
        parsed = urlsplit(upload_url)
        if parsed.scheme != "https" or parsed.hostname != "uploads.github.com":
            raise ValueError("GitHub returned an unexpected release upload URL")
        self.repository = repository
        self.token = token
        self.encryption_key = encryption_key
        self.release = release
        self.release_id = release["id"]
        self.upload_url = upload_url
        self._restore_verified = False
        self.opener = opener

    @classmethod
    def create_draft(cls, *, repository: str, token: str, encryption_key: bytes,
                     tag_name: str, opener=urlopen):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("repository must use owner/name form")
        if not token:
            raise ValueError("GitHub token is required")
        if not SAFE_TAG.fullmatch(tag_name):
            raise ValueError("backup release tag has an invalid format")
        url = f"{API_ROOT}/repos/{repository}/releases"
        request = Request(
            url,
            data=json.dumps({
                "tag_name": tag_name,
                "name": tag_name,
                "body": "Encrypted ASHUR B8 research backup. Assets contain ciphertext only.",
                "draft": True,
                "prerelease": True,
            }).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with opener(request, timeout=30) as response:
            release = _json_response(response)
        if release.get("draft") is not True:
            raise GitHubReleaseError("GitHub did not create the backup release as a draft")
        return cls(
            repository=repository, token=token, encryption_key=encryption_key,
            release=release, opener=opener,
        )

    def _request(self, url: str, *, method="GET", data=None, accept="application/vnd.github+json"):
        request = Request(
            url, data=data, method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": accept,
                "X-GitHub-Api-Version": API_VERSION,
                **({"Content-Type": "application/octet-stream"} if data is not None else {}),
            },
        )
        return self.opener(request, timeout=60)

    def _asset_name(self, key: str) -> str:
        if not isinstance(key, str) or not key.startswith("ashur-b8/") or ".." in key.split("/"):
            raise ValueError("backup object key is invalid")
        return ASSET_PREFIX + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24] + ".aesgcm"

    def _assets(self) -> list[dict]:
        url = f"{API_ROOT}/repos/{self.repository}/releases/{self.release_id}/assets?per_page=100"
        with self._request(url) as response:
            assets = json.loads(response.read().decode("utf-8"))
        if not isinstance(assets, list):
            raise GitHubReleaseError("GitHub returned an invalid release asset list")
        return assets

    def put_object(self, *, Bucket: str, Key: str, Body, **kwargs):
        del Bucket, kwargs
        asset_name = self._asset_name(Key)
        if any(asset.get("name") == asset_name for asset in self._assets()):
            raise FileExistsError("backup release assets are append-only; refusing overwrite")
        plaintext = Body.read() if hasattr(Body, "read") else bytes(Body)
        ciphertext = encrypt_backup(plaintext, self.encryption_key, object_key=Key)
        url = self.upload_url + "?name=" + quote(asset_name, safe="")
        with self._request(url, method="POST", data=ciphertext,
                           accept="application/vnd.github+json") as response:
            asset = _json_response(response)
        if asset.get("name") != asset_name or not isinstance(asset.get("id"), int):
            raise GitHubReleaseError("GitHub did not confirm the uploaded backup asset")
        return {"asset_id": asset["id"], "name": asset_name}

    def get_object(self, *, Bucket: str, Key: str):
        del Bucket
        asset_name = self._asset_name(Key)
        matches = [asset for asset in self._assets() if asset.get("name") == asset_name]
        if len(matches) != 1:
            raise FileNotFoundError("backup release asset is missing or ambiguous")
        asset_id = matches[0].get("id")
        if not isinstance(asset_id, int):
            raise GitHubReleaseError("GitHub release asset has no valid ID")
        url = f"{API_ROOT}/repos/{self.repository}/releases/assets/{asset_id}"
        with self._request(url, accept="application/octet-stream") as response:
            encrypted = response.read()
        plaintext = decrypt_backup(encrypted, self.encryption_key, object_key=Key)
        from io import BytesIO
        return {"Body": BytesIO(plaintext)}

    def publish_after_restore(self) -> dict:
        """Publish only after the integrated restore drill has succeeded."""
        if self._restore_verified is not True:
            raise GitHubReleaseError("refusing to publish before a verified restore drill")
        if self.release.get("draft") is not True:
            raise GitHubReleaseError("refusing to publish a release that is not a draft")
        url = f"{API_ROOT}/repos/{self.repository}/releases/{self.release_id}"
        request = Request(
            url, data=b'{"draft":false,"prerelease":false}', method="PATCH",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "Content-Type": "application/json",
            },
        )
        with self.opener(request, timeout=30) as response:
            published = _json_response(response)
        if published.get("draft") is not False:
            raise GitHubReleaseError("GitHub did not confirm release publication")
        self.release = published
        return {"published": True, "release_url": published.get("html_url")}


def backup_and_verify_release(*, repository: str, token: str, encryption_key: bytes,
                              databases: dict[str, str | Path], tag_name: str,
                              opener=urlopen) -> dict:
    """Create draft, upload+read-back, restore to temp, then publish."""
    if set(databases) != DATABASE_NAMES:
        raise ValueError("backup must include all four isolated B8 databases")
    store = GitHubReleaseObjectStore.create_draft(
        repository=repository, token=token, encryption_key=encryption_key,
        tag_name=tag_name, opener=opener,
    )
    backup = create_backup(
        store, bucket="github-release", databases=databases,
        encryption_key=encryption_key,
    )
    with tempfile.TemporaryDirectory(prefix="ashur-b8-release-restore-") as temp:
        destination = Path(temp) / "verified-restore"
        restored = restore_backup(
            store, bucket="github-release", manifest_key=backup["manifest_key"],
            encryption_key=encryption_key, destination=destination,
        )
        if restored.get("valid") is not True or len(restored.get("restored", [])) != 4:
            raise GitHubReleaseError("isolated restore drill did not verify all four databases")
    store._restore_verified = True
    publication = store.publish_after_restore()
    return {
        "backup_id": backup["backup_id"],
        "remote_readback_verified": backup["remote_readback_verified"],
        "restore_verified": True,
        "restored_database_count": 4,
        **publication,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", action="append", required=True, help="NAME=PATH; repeat for all four B8 stores")
    parser.add_argument("--tag", required=True)
    args = parser.parse_args(argv)
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    key_text = os.environ.get("ASHUR_BACKUP_ENCRYPTION_KEY", "")
    if not repository or not token or not key_text:
        raise SystemExit("GITHUB_REPOSITORY, GITHUB_TOKEN and ASHUR_BACKUP_ENCRYPTION_KEY are required")
    databases = {}
    for entry in args.db:
        if "=" not in entry:
            raise SystemExit("--db must use NAME=PATH")
        name, path = entry.split("=", 1)
        if name in databases:
            raise SystemExit(f"duplicate database name: {name}")
        databases[name] = path
    result = backup_and_verify_release(
        repository=repository, token=token,
        encryption_key=load_encryption_key(key_text),
        databases=databases, tag_name=args.tag,
    )
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
