"""Append-only raw simulated-trade journal for isolated B8 research."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3


class ProspectiveTradeStore:
    def __init__(self, path: str | Path, *, registry_id: str, baseline_id: str):
        self.path = Path(path)
        if str(path) == ":memory:":
            raise ValueError("trade store must use a durable file path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_id, self.baseline_id = registry_id, baseline_id
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_update BEFORE UPDATE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_delete BEFORE DELETE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("""CREATE TABLE IF NOT EXISTS trades (
                candidate_id TEXT NOT NULL, entry_at TEXT NOT NULL, exit_at TEXT NOT NULL,
                trade_json TEXT NOT NULL, trade_sha256 TEXT NOT NULL, created_at_utc TEXT NOT NULL,
                PRIMARY KEY(candidate_id,entry_at,exit_at))""")
            db.execute("CREATE TRIGGER IF NOT EXISTS trades_no_update BEFORE UPDATE ON trades BEGIN SELECT RAISE(ABORT,'append-only'); END")
            db.execute("CREATE TRIGGER IF NOT EXISTS trades_no_delete BEFORE DELETE ON trades BEGIN SELECT RAISE(ABORT,'append-only'); END")
            expected={"registry_id":registry_id,"baseline_id":baseline_id}
            existing=dict(db.execute("SELECT key,value FROM metadata"))
            if existing and existing != expected:
                raise ValueError("trade store identity mismatch")
            if not existing:
                db.executemany("INSERT INTO metadata VALUES (?,?)", sorted(expected.items()))

    def append(self, trade: dict) -> str:
        required={"candidate_id","symbol","timeframe","entry_at","exit_at","entry_signal_at",
                  "entry_fill","exit_fill","qty","net_pnl_usdt","fees_usdt","reason"}
        missing=required-set(trade)
        if missing:
            raise ValueError(f"missing trade fields: {sorted(missing)}")
        for key in ("candidate_id", "symbol", "timeframe", "reason"):
            if not isinstance(trade[key], str) or not trade[key].strip():
                raise ValueError(f"{key} must be a non-empty string")
        timestamps = {}
        for key in ("entry_at", "exit_at", "entry_signal_at"):
            if not isinstance(trade[key], str):
                raise ValueError(f"{key} must be an ISO-8601 string")
            try:
                value = datetime.fromisoformat(trade[key].replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"{key} must be a valid ISO-8601 timestamp") from exc
            if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
                raise ValueError(f"{key} must be timezone-aware UTC")
            timestamps[key] = value
        if timestamps["exit_at"] < timestamps["entry_at"]:
            raise ValueError("exit_at cannot precede entry_at")
        if timestamps["entry_signal_at"] > timestamps["entry_at"]:
            raise ValueError("entry_signal_at cannot follow entry_at")
        for key in ("entry_fill", "exit_fill", "qty", "fees_usdt", "net_pnl_usdt"):
            raw = trade[key]
            if isinstance(raw, bool):
                raise ValueError(f"{key} must be numeric, not boolean")
            try:
                value = float(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{key} must be numeric") from exc
            if not math.isfinite(value):
                raise ValueError(f"{key} must be finite")
            if key == "fees_usdt":
                if value < 0:
                    raise ValueError("fees_usdt must be non-negative")
            elif key != "net_pnl_usdt" and value <= 0:
                raise ValueError(f"{key} must be positive")
        canonical=json.dumps(trade,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
        digest=hashlib.sha256(canonical.encode()).hexdigest()
        key = (trade["candidate_id"], trade["entry_at"], trade["exit_at"])
        with sqlite3.connect(self.path) as db:
            existing = db.execute(
                "SELECT trade_json,trade_sha256 FROM trades WHERE candidate_id=? AND entry_at=? AND exit_at=?",
                key,
            ).fetchone()
            if existing:
                if existing == (canonical, digest):
                    return digest
                raise ValueError(f"conflicting trade already stored: {key}")
            db.execute("INSERT INTO trades VALUES (?,?,?,?,?,?)",(
                trade["candidate_id"],trade["entry_at"],trade["exit_at"],canonical,digest,
                datetime.now(timezone.utc).isoformat()))
        return digest

    def audit(self) -> dict:
        with sqlite3.connect(self.path) as db:
            rows=db.execute("SELECT candidate_id,entry_at,exit_at,trade_json,trade_sha256 FROM trades").fetchall()
            integrity=db.execute("PRAGMA integrity_check").fetchone()[0]
        bad=[r[:3] for r in rows if hashlib.sha256(r[3].encode()).hexdigest()!=r[4]]
        return {"sqlite_integrity":integrity,"trade_count":len(rows),"hash_errors":bad,
                "valid":integrity=="ok" and not bad}
