"""Append-only SQLite store for isolated prospective ASHUR shadow research.

This database is separate from the live Paper ledger. It does not place orders,
modify the trading worker, or grant entry authorization.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable

from prospective_record_validator import validate_daily_record


SCHEMA_VERSION = 1


class ProspectiveShadowStore:
    def __init__(self, path: str | Path, *, registry_id: str, baseline_id: str, cohort: str,
                 observation_start_utc: str | None = None, source_commit: str | None = None):
        self.path = Path(path)
        if str(path) == ":memory:":
            raise ValueError("prospective store must use a durable file path, not :memory:")
        for key, value in (("registry_id", registry_id), ("baseline_id", baseline_id), ("cohort", cohort)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} must be a non-empty string")
        self.registry_id = registry_id
        self.baseline_id = baseline_id
        self.cohort = cohort
        if (observation_start_utc is None) != (source_commit is None):
            raise ValueError("observation_start_utc and source_commit must be supplied together")
        if observation_start_utc is not None:
            parsed_start = datetime.fromisoformat(observation_start_utc.replace("Z", "+00:00"))
            if (parsed_start.tzinfo is None or parsed_start.utcoffset() != timezone.utc.utcoffset(parsed_start)
                    or parsed_start.hour or parsed_start.minute or parsed_start.second or parsed_start.microsecond):
                raise ValueError("observation_start_utc must be UTC midnight")
            if len(source_commit) != 40 or any(c not in "0123456789abcdef" for c in source_commit):
                raise ValueError("source_commit must be a full lowercase 40-character Git SHA")
        self.observation_start_utc = (
            parsed_start.isoformat().replace("+00:00", "Z") if observation_start_utc is not None else None
        )
        self.source_commit = source_commit
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA synchronous = FULL")
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS store_metadata (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS daily_records (
                        candidate_id TEXT NOT NULL,
                        utc_date TEXT NOT NULL,
                        record_json TEXT NOT NULL,
                        record_sha256 TEXT NOT NULL,
                        created_at_utc TEXT NOT NULL,
                        PRIMARY KEY (candidate_id, utc_date)
                    )
                """)
                conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS metadata_no_update
                    BEFORE UPDATE ON store_metadata
                    BEGIN SELECT RAISE(ABORT, 'metadata is immutable'); END
                """)
                conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS metadata_no_delete
                    BEFORE DELETE ON store_metadata
                    BEGIN SELECT RAISE(ABORT, 'metadata is immutable'); END
                """)
                conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS daily_records_no_update
                    BEFORE UPDATE ON daily_records
                    BEGIN SELECT RAISE(ABORT, 'daily records are append-only'); END
                """)
                conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS daily_records_no_delete
                    BEFORE DELETE ON daily_records
                    BEGIN SELECT RAISE(ABORT, 'daily records are append-only'); END
                """)
                expected = {
                    "schema_version": str(SCHEMA_VERSION),
                    "registry_id": self.registry_id,
                    "baseline_id": self.baseline_id,
                    "cohort": self.cohort,
                }
                if self.observation_start_utc is not None:
                    expected["observation_start_utc"] = self.observation_start_utc
                    expected["source_commit"] = self.source_commit
                existing = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM store_metadata")}
                if existing and existing != expected:
                    raise ValueError(f"store identity mismatch: existing={existing}, requested={expected}")
                if not existing:
                    conn.executemany(
                        "INSERT INTO store_metadata(key, value) VALUES (?, ?)",
                        sorted(expected.items()),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def append(self, record: dict[str, Any]) -> str:
        validate_daily_record(record)
        if record["registry_id"] != self.registry_id:
            raise ValueError("record registry_id does not match this store")
        if record["baseline_id"] != self.baseline_id:
            raise ValueError("record baseline_id does not match this store")
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        created = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """INSERT INTO daily_records
                       (candidate_id, utc_date, record_json, record_sha256, created_at_utc)
                       VALUES (?, ?, ?, ?, ?)""",
                    (record["candidate_id"], record["utc_date"], canonical, digest, created),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                conn.rollback()
                raise ValueError("candidate/day record already exists; store is append-only") from exc
            except Exception:
                conn.rollback()
                raise
        return digest

    def get(self, candidate_id: str, utc_date: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json, record_sha256 FROM daily_records WHERE candidate_id=? AND utc_date=?",
                (candidate_id, utc_date),
            ).fetchone()
        if row is None:
            return None
        canonical = row["record_json"]
        actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if actual != row["record_sha256"]:
            raise RuntimeError("stored record SHA-256 integrity check failed")
        return json.loads(canonical)

    def audit(self, *, expected_candidate_ids: Iterable[str], expected_utc_dates: Iterable[str]) -> dict[str, Any]:
        candidate_ids = set(expected_candidate_ids)
        utc_dates = set(expected_utc_dates)
        expected = {
            (candidate, day)
            for candidate in candidate_ids
            for day in utc_dates
        }
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT candidate_id, utc_date, record_json, record_sha256 FROM daily_records"
            ).fetchall()
        observed = set()
        integrity_errors = []
        valid_records = 0
        for row in rows:
            key = (row["candidate_id"], row["utc_date"])
            if key in observed:
                integrity_errors.append(f"duplicate key in database: {key}")
            observed.add(key)
            raw = row["record_json"]
            if hashlib.sha256(raw.encode("utf-8")).hexdigest() != row["record_sha256"]:
                integrity_errors.append(f"hash mismatch: {key}")
                continue
            try:
                record = json.loads(raw)
                validate_daily_record(record)
                if (record["registry_id"] != self.registry_id or record["baseline_id"] != self.baseline_id
                        or key != (record["candidate_id"], record["utc_date"])):
                    raise ValueError("stored record identity mismatch")
                if record["status"] == "VALID":
                    valid_records += 1
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                integrity_errors.append(f"invalid record {key}: {exc}")
        missing = sorted(expected - observed)
        unexpected = sorted(observed - expected)
        return {
            "valid": not integrity_errors and not missing and not unexpected,
            "expected_records": len(expected),
            "observed_records": len(observed),
            "valid_records": valid_records,
            "missing_records": missing,
            "unexpected_records": unexpected,
            "integrity_errors": integrity_errors,
        }

    def audit_integrity(self) -> dict[str, Any]:
        """Verify SQLite structure, immutable record hashes, schemas and store identity."""
        with self._connect() as conn:
            integrity_rows = conn.execute("PRAGMA integrity_check").fetchall()
            metadata = {
                row["key"]: row["value"]
                for row in conn.execute("SELECT key, value FROM store_metadata")
            }
            rows = conn.execute(
                "SELECT candidate_id, utc_date, record_json, record_sha256 FROM daily_records"
            ).fetchall()
        integrity = "; ".join(row[0] for row in integrity_rows)
        expected_metadata = {
            "schema_version": str(SCHEMA_VERSION),
            "registry_id": self.registry_id,
            "baseline_id": self.baseline_id,
            "cohort": self.cohort,
        }
        if self.observation_start_utc is not None:
            expected_metadata["observation_start_utc"] = self.observation_start_utc
            expected_metadata["source_commit"] = self.source_commit
        errors = []
        if metadata != expected_metadata:
            errors.append("store metadata identity/schema mismatch")
        for row in rows:
            key = (row["candidate_id"], row["utc_date"])
            raw = row["record_json"]
            if hashlib.sha256(raw.encode("utf-8")).hexdigest() != row["record_sha256"]:
                errors.append(f"record hash mismatch: {key}")
                continue
            try:
                record = json.loads(raw)
                validate_daily_record(record)
                if (record["registry_id"] != self.registry_id
                        or record["baseline_id"] != self.baseline_id
                        or record["candidate_id"] != row["candidate_id"]
                        or record["utc_date"] != row["utc_date"]):
                    raise ValueError("record/store identity mismatch")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"invalid stored record {key}: {exc}")
        return {
            "valid": integrity == "ok" and not errors,
            "sqlite_integrity": integrity,
            "record_count": len(rows),
            "errors": errors,
        }

    def integrity_check(self) -> str:
        with self._connect() as conn:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
        return "; ".join(row[0] for row in rows)
