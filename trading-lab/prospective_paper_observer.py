"""Read-only observer for the six existing ASHUR Paper accounts.

It reads SillyDev status JSON only. It has no write path to SillyDev, the worker,
the trading ledger, the baseline, or the exchange. Output is a separate research DB.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import urllib.parse
import urllib.request

API_BASE = "https://sillydev.co.uk/panel/api/client"
STATUS_PATH = "/.local/share/ashur/ashur_shadow_status.json"
REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"
EXPECTED_STRATEGIES = frozenset({
    "BNB_15M_EMA_TREND",
    "BNB_1H_DONCHIAN_ADX25",
    "BNB_4H_ADX_TREND",
    "BNB_4H_KELTNER_ADX",
    "SOL_4H_DONCHIAN_VOL",
    "BNB_1D_DONCHIAN55",
})
EXPECTED_ACCOUNTS = len(EXPECTED_STRATEGIES)


def canonical_json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _finite_account_number(account: dict, key: str, *, positive: bool = False) -> float:
    value = account.get(key)
    if isinstance(value, bool):
        raise ValueError(f"account {key} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"account {key} must be numeric") from exc
    if not math.isfinite(number) or (positive and number <= 0):
        qualifier = "finite and positive" if positive else "finite"
        raise ValueError(f"account {key} must be {qualifier}")
    return number


def normalize_status(payload: dict, *, captured_at_utc: str) -> tuple[list[dict], list[dict], dict]:
    if not isinstance(payload, dict):
        raise ValueError("status payload must be an object")
    if payload.get("mode") != "PAPER_ONLY":
        raise ValueError("observer refuses non-PAPER_ONLY runtime")
    experiment = payload.get("experiment") or {}
    if experiment.get("baseline_id") != BASELINE_ID:
        raise ValueError("Paper baseline ID mismatch")
    health = payload.get("worker_health") or {}
    accounts = payload.get("accounts")
    if not isinstance(accounts, list) or len(accounts) != EXPECTED_ACCOUNTS:
        raise ValueError("expected exactly six Paper accounts")
    heartbeat = payload.get("updated_at")
    if not heartbeat:
        raise ValueError("missing worker heartbeat")
    parsed = datetime.fromisoformat(heartbeat.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("worker heartbeat must be timezone-aware UTC")
    captured = datetime.fromisoformat(captured_at_utc.replace("Z", "+00:00"))
    if captured.tzinfo is None or captured.utcoffset() != timezone.utc.utcoffset(captured):
        raise ValueError("capture timestamp must be timezone-aware UTC")
    heartbeat_age = (captured - parsed).total_seconds()
    if heartbeat_age < -60:
        raise ValueError("worker heartbeat is unexpectedly in the future")
    if heartbeat_age > 15 * 60:
        raise ValueError("worker heartbeat is stale (older than 15 minutes)")
    error_count = health.get("error_count")
    if (health.get("all_strategies_ok") is not True
            or isinstance(error_count, bool) or not isinstance(error_count, int)
            or error_count != 0):
        raise ValueError("worker health is not clean; refusing Paper observation")

    snapshots, trades = [], []
    seen_accounts = set()
    for account in accounts:
        strategy_id = account.get("strategy_id")
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ValueError("account has missing strategy_id")
        if strategy_id in seen_accounts:
            raise ValueError(f"duplicate Paper strategy account: {strategy_id}")
        seen_accounts.add(strategy_id)
        for field in ("starting_cash", "cash", "equity", "net_pnl", "realized_pnl", "unrealized_pnl", "fees"):
            _finite_account_number(account, field)
        trade_count = account.get("trades")
        if isinstance(trade_count, bool) or not isinstance(trade_count, int) or trade_count < 0:
            raise ValueError("account trades must be a non-negative integer")
        if account.get("last_price") is not None:
            _finite_account_number(account, "last_price", positive=True)
        snapshot = {
            "registry_id": REGISTRY_ID,
            "baseline_id": BASELINE_ID,
            "strategy_id": strategy_id,
            "captured_at_utc": captured.isoformat(),
            "utc_date": captured.date().isoformat(),
            "worker_updated_at_utc": parsed.isoformat(),
            "mode": payload["mode"],
            "starting_cash": account.get("starting_cash"),
            "cash": account.get("cash"),
            "equity": account.get("equity"),
            "net_pnl": account.get("net_pnl"),
            "realized_pnl": account.get("realized_pnl"),
            "unrealized_pnl": account.get("unrealized_pnl"),
            "trades": account.get("trades"),
            "fees": account.get("fees"),
            "last_price": account.get("last_price"),
            "position": account.get("position"),
            "protection_status": account.get("protection_status"),
            "worker_health": health,
        }
        snapshots.append(snapshot)
        recent = account.get("recent_trades_30d") or []
        if not isinstance(recent, list):
            raise ValueError(f"recent_trades_30d must be a list for {strategy_id}")
        for trade in recent:
            if not isinstance(trade, dict):
                raise ValueError("Paper trade must be an object")
            raw = dict(trade)
            raw["registry_id"] = REGISTRY_ID
            raw["baseline_id"] = BASELINE_ID
            raw["strategy_id"] = strategy_id
            if raw.get("id") in (None, ""):
                raw["observer_trade_key"] = hashlib.sha256(canonical_json(raw).encode()).hexdigest()
            else:
                raw["observer_trade_key"] = str(raw["id"])
            trades.append(raw)
    if seen_accounts != EXPECTED_STRATEGIES:
        missing = sorted(EXPECTED_STRATEGIES - seen_accounts)
        unexpected = sorted(seen_accounts - EXPECTED_STRATEGIES)
        raise ValueError(
            f"Paper strategy identity set mismatch; missing={missing}, unexpected={unexpected}"
        )
    return snapshots, trades, {
        "mode": payload["mode"],
        "baseline_id": experiment.get("baseline_id"),
        "heartbeat": parsed.isoformat(),
        "worker_health": health,
        "account_count": len(snapshots),
    }


class PaperObserverStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) == ":memory:":
            raise ValueError("Paper observer requires a durable file path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_update BEFORE UPDATE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_delete BEFORE DELETE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("""CREATE TABLE IF NOT EXISTS account_snapshots(
                strategy_id TEXT NOT NULL,captured_at_utc TEXT NOT NULL,utc_date TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,snapshot_sha256 TEXT NOT NULL,
                PRIMARY KEY(strategy_id,utc_date))""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_trades(
                strategy_id TEXT NOT NULL,observer_trade_key TEXT NOT NULL,
                trade_json TEXT NOT NULL,trade_sha256 TEXT NOT NULL,
                PRIMARY KEY(strategy_id,observer_trade_key))""")
            for table in ("account_snapshots", "paper_trades"):
                db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT,'append-only'); END")
                db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT,'append-only'); END")
            expected = {"registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID}
            existing = dict(db.execute("SELECT key,value FROM metadata"))
            if existing and existing != expected:
                raise ValueError("Paper observer store identity mismatch")
            if not existing:
                db.executemany("INSERT INTO metadata VALUES (?,?)", sorted(expected.items()))

    def append(self, snapshots: list[dict], trades: list[dict]) -> dict:
        inserted_snapshots = inserted_trades = duplicate_snapshots = duplicate_trades = 0
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                for item in snapshots:
                    raw = canonical_json(item)
                    digest = hashlib.sha256(raw.encode()).hexdigest()
                    key = (item["strategy_id"], item["utc_date"])
                    old = db.execute(
                        "SELECT snapshot_json,snapshot_sha256 FROM account_snapshots WHERE strategy_id=? AND utc_date=?",
                        key,
                    ).fetchone()
                    if old:
                        prior = json.loads(old[0])
                        current = dict(item)
                        # A rerun on the same UTC day may have a newer heartbeat/capture
                        # timestamp; financial/account state must nevertheless match.
                        for volatile in ("captured_at_utc", "worker_updated_at_utc"):
                            prior.pop(volatile, None)
                            current.pop(volatile, None)
                        if canonical_json(prior) != canonical_json(current):
                            raise ValueError(f"conflicting Paper snapshot: {key}")
                        duplicate_snapshots += 1
                    else:
                        db.execute("INSERT INTO account_snapshots VALUES (?,?,?,?,?)",
                                   (key[0], item["captured_at_utc"], key[1], raw, digest))
                        inserted_snapshots += 1
                for item in trades:
                    raw = canonical_json(item)
                    digest = hashlib.sha256(raw.encode()).hexdigest()
                    key = (item["strategy_id"], item["observer_trade_key"])
                    old = db.execute(
                        "SELECT trade_json,trade_sha256 FROM paper_trades WHERE strategy_id=? AND observer_trade_key=?",
                        key,
                    ).fetchone()
                    if old:
                        if old != (raw, digest):
                            raise ValueError(f"conflicting Paper trade: {key}")
                        duplicate_trades += 1
                    else:
                        db.execute("INSERT INTO paper_trades VALUES (?,?,?,?)",
                                   (key[0], key[1], raw, digest))
                        inserted_trades += 1
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {
            "snapshots_inserted": inserted_snapshots,
            "snapshots_unchanged_retries": duplicate_snapshots,
            "trades_inserted": inserted_trades,
            "trades_unchanged_retries": duplicate_trades,
        }

    def audit(self) -> dict:
        with sqlite3.connect(self.path) as db:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            metadata = dict(db.execute("SELECT key,value FROM metadata"))
            snapshots = db.execute(
                "SELECT strategy_id,utc_date,snapshot_json,snapshot_sha256 FROM account_snapshots"
            ).fetchall()
            trades = db.execute(
                "SELECT strategy_id,observer_trade_key,trade_json,trade_sha256 FROM paper_trades"
            ).fetchall()
        expected_metadata = {"registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID}
        metadata_valid = metadata == expected_metadata
        snapshot_errors, trade_errors = [], []
        for strategy_id, utc_date, raw, digest in snapshots:
            key = (strategy_id, utc_date)
            if hashlib.sha256(raw.encode()).hexdigest() != digest:
                snapshot_errors.append(f"hash mismatch: {key}")
                continue
            try:
                item = json.loads(raw)
                if (not isinstance(item, dict) or item.get("registry_id") != REGISTRY_ID
                        or item.get("baseline_id") != BASELINE_ID
                        or item.get("strategy_id") != strategy_id
                        or item.get("utc_date") != utc_date
                        or strategy_id not in EXPECTED_STRATEGIES):
                    raise ValueError("snapshot identity mismatch")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                snapshot_errors.append(f"invalid snapshot {key}: {exc}")
        for strategy_id, trade_key, raw, digest in trades:
            key = (strategy_id, trade_key)
            if hashlib.sha256(raw.encode()).hexdigest() != digest:
                trade_errors.append(f"hash mismatch: {key}")
                continue
            try:
                item = json.loads(raw)
                if (not isinstance(item, dict) or item.get("registry_id") != REGISTRY_ID
                        or item.get("baseline_id") != BASELINE_ID
                        or item.get("strategy_id") != strategy_id
                        or item.get("observer_trade_key") != trade_key
                        or strategy_id not in EXPECTED_STRATEGIES):
                    raise ValueError("trade identity mismatch")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                trade_errors.append(f"invalid trade {key}: {exc}")
        return {
            "sqlite_integrity": integrity,
            "snapshot_count": len(snapshots),
            "trade_count": len(trades),
            "snapshot_errors": snapshot_errors,
            "trade_errors": trade_errors,
            "metadata_valid": metadata_valid,
            "valid": integrity == "ok" and metadata_valid and not snapshot_errors and not trade_errors,
        }


def decode_sqlite_response(raw: bytes) -> bytes:
    if raw.startswith(b"SQLite format 3\x00"):
        return raw
    payload = json.loads(raw.decode("utf-8"))
    candidates = [
        payload.get("content"),
        payload.get("attributes", {}).get("content"),
        payload.get("data", {}).get("attributes", {}).get("content"),
    ]
    encoded = next((value for value in candidates if isinstance(value, str) and value), None)
    encoding = payload.get("encoding") or payload.get("attributes", {}).get("encoding") or "base64"
    if not encoded:
        raise ValueError("SillyDev database response has no file content")
    data = __import__("base64").b64decode(encoded) if encoding == "base64" else encoded.encode()
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("SillyDev response did not decode to a SQLite database")
    return data


def audit_shadow_database(db_bytes: bytes, accounts: list[dict]) -> dict:
    """Independently reconcile full trade count, realized P&L, fees and recent trade rows."""
    if not db_bytes.startswith(b"SQLite format 3\\x00"):
        raise ValueError("invalid SQLite database header")
    path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="ashur-paper-audit-", suffix=".sqlite3", delete=False) as handle:
            handle.write(db_bytes)
            path = handle.name
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        meta = dict(conn.execute("SELECT key,value FROM ashur_meta"))
        table_names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "shadow_trades" not in table_names:
            raise ValueError("shadow_trades table is missing")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(shadow_trades)")}
        required = {"id", "strategy_id", "symbol", "entry", "exit", "qty", "fees", "pnl", "reason", "opened_at", "closed_at"}
        if not required.issubset(columns):
            raise ValueError("shadow_trades financial schema is incomplete")
        rows = conn.execute(
            """SELECT id,strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at
               FROM shadow_trades ORDER BY id"""
        ).fetchall()
        account_map = {a["strategy_id"]: a for a in accounts}
        by_strategy: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            by_strategy.setdefault(row["strategy_id"], []).append(row)
        mismatches = {}
        totals = {"trade_count": 0, "realized_pnl": 0.0, "fees": 0.0}
        def close_enough(left, right, tolerance=0.00025):
            return math.isfinite(float(left)) and math.isfinite(float(right)) and math.isclose(
                float(left), float(right), rel_tol=0.0, abs_tol=tolerance
            )
        for strategy_id, account in account_map.items():
            trades = by_strategy.get(strategy_id, [])
            count = len(trades)
            realized = sum(float(row["pnl"]) for row in trades)
            fees = sum(float(row["fees"]) for row in trades)
            totals["trade_count"] += count
            totals["realized_pnl"] += realized
            totals["fees"] += fees
            errors = {}
            if count != account.get("trades"):
                errors["trade_count"] = {"status": account.get("trades"), "sqlite": count}
            if not close_enough(realized, account.get("realized_pnl", float("nan"))):
                errors["realized_pnl"] = {"status": account.get("realized_pnl"), "sqlite": realized}
            if not close_enough(fees, account.get("fees", float("nan"))):
                errors["fees"] = {"status": account.get("fees"), "sqlite": fees}
            starting_cash = account.get("starting_cash")
            equity = account.get("equity")
            net_pnl = account.get("net_pnl")
            realized_status = account.get("realized_pnl")
            unrealized = account.get("unrealized_pnl")
            if not close_enough(float(starting_cash) + float(net_pnl), equity):
                errors["equity_vs_starting_cash_and_net_pnl"] = {
                    "starting_cash": starting_cash, "net_pnl": net_pnl, "equity": equity
                }
            if not close_enough(float(realized_status) + float(unrealized), net_pnl):
                errors["net_pnl_vs_realized_and_unrealized"] = {
                    "realized_pnl": realized_status, "unrealized_pnl": unrealized, "net_pnl": net_pnl
                }
            db_by_id = {int(row["id"]): row for row in trades}
            seen_recent = set()
            for item in account.get("recent_trades_30d") or []:
                trade_id = item.get("id")
                if isinstance(trade_id, bool) or not isinstance(trade_id, int) or trade_id in seen_recent:
                    errors.setdefault("recent_trade_ids", []).append(trade_id)
                    continue
                seen_recent.add(trade_id)
                row = db_by_id.get(trade_id)
                if row is None:
                    errors.setdefault("recent_trade_missing_from_sqlite", []).append(trade_id)
                    continue
                fields = {
                    "entry": "entry", "exit": "exit", "qty": "qty",
                    "fees": "fees", "net_pnl": "pnl",
                }
                for status_field, db_field in fields.items():
                    if not close_enough(item.get(status_field, float("nan")), row[db_field], 0.00001):
                        errors.setdefault("recent_trade_value_mismatch", {}).setdefault(trade_id, {})[status_field] = {
                            "status": item.get(status_field), "sqlite": row[db_field]
                        }
                for field in ("opened_at", "closed_at", "reason"):
                    if item.get(field) != row[field]:
                        errors.setdefault("recent_trade_value_mismatch", {}).setdefault(trade_id, {})[field] = {
                            "status": item.get(field), "sqlite": row[field]
                        }
            if errors:
                mismatches[strategy_id] = errors
        for strategy_id in sorted(set(by_strategy) - set(account_map)):
            mismatches[strategy_id] = {"reason": "unexpected_strategy_in_sqlite"}
        baseline = meta.get("paper_baseline_id")
        valid = integrity == "ok" and baseline == BASELINE_ID and not mismatches
        conn.close()
        return {
            "available": True, "valid": valid, "sqlite_integrity": integrity,
            "db_baseline_id": baseline, "account_trade_count": sum(int(a.get("trades", 0)) for a in accounts),
            "sqlite_trade_count": totals["trade_count"],
            "account_realized_pnl": sum(float(a.get("realized_pnl", 0)) for a in accounts),
            "sqlite_realized_pnl": totals["realized_pnl"],
            "account_fees": sum(float(a.get("fees", 0)) for a in accounts),
            "sqlite_fees": totals["fees"],
            "financial_mismatches": mismatches,
        }
    finally:
        if path:
            Path(path).unlink(missing_ok=True)


def extract_signed_download_url(raw: bytes) -> str:
    """Extract SillyDev's one-time signed URL; never accept a plaintext or credential URL."""
    payload = json.loads(raw.decode("utf-8"))
    attributes = payload.get("attributes") if isinstance(payload, dict) else None
    signed_url = attributes.get("url") if isinstance(attributes, dict) else None
    if not isinstance(signed_url, str) or not signed_url:
        raise ValueError("SillyDev download response is missing attributes.url")
    parsed = urllib.parse.urlsplit(signed_url)
    if (parsed.scheme.lower() != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment):
        raise ValueError("SillyDev signed download URL is malformed or not HTTPS")
    return signed_url

def fetch_runtime_database(api_key: str, server_id: str, *, opener=urllib.request.urlopen) -> bytes:
    """Download SQLite through SillyDev's signed URL flow (contents API is capped at 4 MiB)."""
    if not api_key or not server_id:
        raise ValueError("SILLYDEV_API_KEY and SILLYDEV_SERVER_ID are required")
    query = urllib.parse.urlencode({"file": "/.local/share/ashur/ashur_shadow.db"})
    url = f"{API_BASE}/servers/{urllib.parse.quote(server_id, safe='')}/files/download?{query}"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {api_key}", "Accept": "application/json",
    })
    with opener(request, timeout=30) as response:
        signed_url = extract_signed_download_url(response.read())
    # The signed URL is a one-time bearer capability. Do not forward the SillyDev API token.
    signed_request = urllib.request.Request(signed_url, headers={"Accept": "application/octet-stream"})
    with opener(signed_request, timeout=60) as response:
        raw = response.read()
    return decode_sqlite_response(raw)


def fetch_runtime_status(api_key: str, server_id: str, *, opener=urllib.request.urlopen) -> dict:
    if not api_key or not server_id:
        raise ValueError("SILLYDEV_API_KEY and SILLYDEV_SERVER_ID are required")
    query = urllib.parse.urlencode({"file": STATUS_PATH})
    url = f"{API_BASE}/servers/{urllib.parse.quote(server_id, safe='')}/files/contents?{query}"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {api_key}", "Accept": "application/json",
    })
    with opener(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    # Runtime audit confirms the endpoint returns the status JSON as the top-level object.
    return payload


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observer-db", required=True)
    args = parser.parse_args()
    api_key = os.environ.get("SILLYDEV_API_KEY", "")
    server_id = os.environ.get("SILLYDEV_SERVER_ID", "")
    captured = datetime.now(timezone.utc).isoformat()
    status = fetch_runtime_status(api_key, server_id)
    snapshots, trades, health = normalize_status(status, captured_at_utc=captured)
    database = fetch_runtime_database(api_key, server_id)
    reconciliation = audit_shadow_database(database, status["accounts"])
    if not reconciliation["valid"]:
        raise SystemExit("Paper status/SQLite reconciliation failed: " + json.dumps(reconciliation))
    store = PaperObserverStore(args.observer_db)
    result = store.append(snapshots, trades)
    output = {"health": health, "sqlite_reconciliation": reconciliation,
              "persist": result, "audit": store.audit(),
              "mode": "READ_ONLY_PAPER_OBSERVER"}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if not output["audit"]["valid"]:
        raise SystemExit("Paper observer storage audit failed")


if __name__ == "__main__":
    main()
