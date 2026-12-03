"""B8.1 research-only orchestrator for the 48-candidate prospective cohort.

This process has no exchange trading client and cannot place orders. It reads/writes
only the isolated market-capture, prospective-shadow and prospective-trade databases.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time
import urllib.parse
import urllib.request

import pandas as pd

from prospective_candidate_engine import CANDIDATES, prepare_candidate_frame, replay_daily
from prospective_market_capture import (
    BASELINE_ID, INTERVALS, REGISTRY_ID, SYMBOLS,
    MarketCaptureStore, validate_closed_candles,
)
from prospective_record_adapter import adapt_daily_records
from prospective_shadow_store import ProspectiveShadowStore
from prospective_trade_store import ProspectiveTradeStore

TIMEFRAMES = ("15m", "1h")
COHORT = "B8-PROSPECTIVE-48-RESEARCH-ONLY"
CANDIDATE_VERSION = "b8-candidate-engine-v1"
INITIAL_WARMUP_BARS = 205
EXPECTED_CANDIDATE_COUNT = 48
FEE_RATE = 0.001
SLIPPAGE_RATE = 0.0005


def parse_utc_midnight(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("observation start must be timezone-aware UTC")
    if parsed.hour or parsed.minute or parsed.second or parsed.microsecond:
        raise ValueError("observation start must be exactly 00:00:00 UTC")
    return parsed


def validate_source_revision(source_commit: str, *, expected_source_commit: str | None = None) -> str:
    """Require the manifest SHA to identify the code revision actually running."""
    if len(source_commit) != 40 or any(c not in "0123456789abcdef" for c in source_commit):
        raise ValueError("source_commit must be a full lowercase 40-character Git SHA")
    expected = expected_source_commit or os.environ.get("ASHUR_SOURCE_COMMIT") or os.environ.get("GITHUB_SHA")
    if not isinstance(expected, str) or len(expected) != 40 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("ASHUR_SOURCE_COMMIT or GITHUB_SHA must identify the running source revision")
    if source_commit != expected:
        raise ValueError("source_commit does not match the running source revision")
    return source_commit


def fetch_history(symbol: str, timeframe: str, start_ms: int, *, now_ms: int,
                  opener=urllib.request.urlopen) -> list[dict]:
    """Fetch closed Binance spot candles from a fixed start, with bounded pagination."""
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    interval = INTERVALS[timeframe]
    cursor = start_ms
    rows: list[dict] = []
    while cursor + interval <= now_ms:
        query = urllib.parse.urlencode({
            "symbol": symbol, "interval": timeframe, "startTime": cursor,
            "endTime": now_ms, "limit": 1000,
        })
        url = "https://data-api.binance.vision/api/v3/klines?" + query
        request = urllib.request.Request(url, headers={"User-Agent": "ASHUR-B8-Research/1.0"})
        with opener(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, list):
            raise RuntimeError(f"unexpected Binance payload for {symbol} {timeframe}")
        if not payload:
            break
        batch = [{
            "open_time_ms": int(row[0]), "open": float(row[1]), "high": float(row[2]),
            "low": float(row[3]), "close": float(row[4]), "volume": float(row[5]),
            "close_time_ms": int(row[6]),
        } for row in payload]
        batch = [row for row in batch if row["close_time_ms"] < now_ms]
        if not batch:
            break
        rows.extend(batch)
        next_cursor = int(payload[-1][0]) + interval
        if next_cursor <= cursor:
            raise RuntimeError(f"Binance pagination stalled for {symbol} {timeframe}")
        cursor = next_cursor
        if len(payload) < 1000:
            break
        time.sleep(0.08)
    return validate_closed_candles(rows, timeframe, now_ms=now_ms)


def load_frame(capture_db: str | Path, symbol: str, timeframe: str) -> pd.DataFrame:
    with sqlite3.connect(capture_db) as db:
        rows = db.execute(
            """SELECT open_time_ms,candle_json FROM candles
               WHERE symbol=? AND timeframe=? ORDER BY open_time_ms""",
            (symbol, timeframe),
        ).fetchall()
    if not rows:
        raise RuntimeError(f"no captured candles for {symbol} {timeframe}")
    candles = [json.loads(raw) for _, raw in rows]
    return pd.DataFrame({
        "timestamp": pd.to_datetime([r["open_time_ms"] for r in candles], unit="ms", utc=True),
        "open": [r["open"] for r in candles],
        "high": [r["high"] for r in candles],
        "low": [r["low"] for r in candles],
        "close": [r["close"] for r in candles],
        "volume": [r["volume"] for r in candles],
    })


def completed_trades_before_utc_day(trades: list[dict], current_utc_date) -> list[dict]:
    """Keep only trades closed before today's UTC boundary.

    Daily records intentionally exclude the incomplete current UTC day; the
    immutable trade journal must obey the same evidence boundary.
    """
    from datetime import date
    if not isinstance(current_utc_date, date):
        raise ValueError("current_utc_date must be a UTC date")
    completed = []
    for trade in trades:
        if not isinstance(trade, dict) or not isinstance(trade.get("exit_at"), str):
            raise ValueError("trade exit_at must be an ISO-8601 UTC timestamp")
        try:
            exited_at = datetime.fromisoformat(trade["exit_at"].replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("trade exit_at must be an ISO-8601 UTC timestamp") from exc
        if exited_at.tzinfo is None or exited_at.utcoffset() != timezone.utc.utcoffset(exited_at):
            raise ValueError("trade exit_at must be timezone-aware UTC")
        if exited_at.date() < current_utc_date:
            completed.append(trade)
    return completed


def persist_record(store: ProspectiveShadowStore, record: dict) -> str:
    """Idempotent at the orchestrator boundary; conflicting retries fail closed."""
    existing = store.get(record["candidate_id"], record["utc_date"])
    if existing is not None:
        if existing != record:
            raise ValueError(
                "prospective daily record conflict for "
                f'{record["candidate_id"]}/{record["utc_date"]}'
            )
        import hashlib
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False, allow_nan=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return store.append(record)


def audit_stores_before_replay(capture: MarketCaptureStore,
                              shadow: ProspectiveShadowStore,
                              trades_store: ProspectiveTradeStore) -> dict:
    """Reject damaged pre-existing research stores before appending any new results."""
    capture_audit = capture.audit()
    trade_audit = trades_store.audit()
    shadow_audit = shadow.audit_integrity()
    if not capture_audit.get("valid"):
        raise RuntimeError("B8 market-capture preflight audit failed")
    if not trade_audit.get("valid"):
        raise RuntimeError("B8 simulated-trade preflight audit failed")
    if not shadow_audit.get("valid"):
        raise RuntimeError(f"B8 prospective-shadow preflight audit failed: {shadow_audit}")
    return {
        "capture_audit": capture_audit,
        "trade_audit": trade_audit,
        "shadow_audit": shadow_audit,
    }


def run_cohort(*, capture_db: str, shadow_db: str, trade_db: str,
               observation_start_utc: str, source_commit: str,
               now: datetime | None = None) -> dict:
    observation_start = parse_utc_midnight(observation_start_utc)
    validate_source_revision(source_commit)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(now):
        raise ValueError("now must be timezone-aware UTC")
    now_ms = int(now.timestamp() * 1000)
    configured_candidate_count = len(CANDIDATES) * len(SYMBOLS) * len(TIMEFRAMES)
    if configured_candidate_count != EXPECTED_CANDIDATE_COUNT:
        raise RuntimeError(
            f"frozen B8 cohort must contain exactly {EXPECTED_CANDIDATE_COUNT} candidates; "
            f"configured={configured_candidate_count}"
        )

    capture = MarketCaptureStore(capture_db)
    shadow = ProspectiveShadowStore(
        shadow_db, registry_id=REGISTRY_ID, baseline_id=BASELINE_ID, cohort=COHORT,
        observation_start_utc=observation_start.isoformat().replace("+00:00", "Z"),
        source_commit=source_commit,
    )
    trades_store = ProspectiveTradeStore(
        trade_db, registry_id=REGISTRY_ID, baseline_id=BASELINE_ID
    )
    # Do not let corrupted historical stores influence a replay and only discover
    # the damage after immutable daily records/trades have already been appended.
    audit_stores_before_replay(capture, shadow, trades_store)

    capture_results = []
    persisted_days = 0
    persisted_trades = 0
    skipped_current_day = 0
    candidate_results = []
    for symbol in SYMBOLS:
        for timeframe in TIMEFRAMES:
            interval = INTERVALS[timeframe]
            start_ms = int(observation_start.timestamp() * 1000) - INITIAL_WARMUP_BARS * interval
            candles = fetch_history(symbol, timeframe, start_ms, now_ms=now_ms)
            inserted = capture.append(symbol, timeframe, "binance-public", candles)
            capture_results.append({
                "symbol": symbol, "timeframe": timeframe,
                "received": len(candles), "inserted": inserted,
            })
            frame = prepare_candidate_frame(load_frame(capture_db, symbol, timeframe), timeframe)
            start_iso = observation_start.isoformat().replace("+00:00", "Z")
            for candidate in CANDIDATES:
                daily, raw_trades = replay_daily(
                    frame, candidate, symbol, timeframe,
                    observation_start_utc=start_iso,
                    fee_rate=FEE_RATE, slippage_rate=SLIPPAGE_RATE,
                )
                candidate_id = f"{candidate}_{symbol.replace('/', '')}_{timeframe}"
                records = adapt_daily_records(
                    daily, raw_trades, candidate_id=candidate_id,
                    symbol=symbol, timeframe=timeframe,
                    candidate_version=CANDIDATE_VERSION, source_commit=source_commit,
                )
                for record in records:
                    # The current UTC date is deliberately not closed evidence.
                    if record["utc_date"] >= now.date().isoformat():
                        skipped_current_day += 1
                        continue
                    if record["status"] != "VALID":
                        raise RuntimeError(
                            f"candidate day failed data-quality gate: "
                            f'{candidate_id}/{record["utc_date"]}: '
                            f'{record.get("data_quality_reason") or record["status"]}'
                        )
                    persist_record(shadow, record)
                    persisted_days += 1
                # The trade journal shares the daily-record evidence boundary:
                # trades closed during today's incomplete UTC day are replayed
                # again tomorrow, when their exit day is complete.
                completed_trades = completed_trades_before_utc_day(raw_trades, now.date())
                for trade in completed_trades:
                    trades_store.append(trade)
                    persisted_trades += 1
                candidate_results.append({
                    "candidate_id": candidate_id,
                    "daily_marks": len(daily),
                    "trades_seen": len(raw_trades),
                })

    capture_audit = capture.audit()
    trade_audit = trades_store.audit()
    shadow_audit = shadow.audit_integrity()
    if not capture_audit["valid"] or not trade_audit["valid"] or not shadow_audit["valid"]:
        raise RuntimeError(
            "B8 post-replay storage integrity audit failed: "
            f"capture={capture_audit}, trades={trade_audit}, shadow={shadow_audit}"
        )
    return {
        "registry_id": REGISTRY_ID,
        "baseline_id": BASELINE_ID,
        "cohort": COHORT,
        "candidate_version": CANDIDATE_VERSION,
        "source_commit": source_commit,
        "observation_start_utc": observation_start.isoformat(),
        "capture": capture_results,
        "candidate_count": len(candidate_results),
        "expected_candidate_count": EXPECTED_CANDIDATE_COUNT,
        "candidate_runs": candidate_results,
        "daily_records_processed": persisted_days,
        "raw_trades_processed": persisted_trades,
        "current_utc_day_marks_skipped": skipped_current_day,
        "capture_audit": capture_audit,
        "trade_audit": trade_audit,
        "shadow_audit": shadow_audit,
        "mode": "PAPER_ONLY_RESEARCH_NO_ORDER_CAPABILITY",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-db", required=True)
    parser.add_argument("--shadow-db", required=True)
    parser.add_argument("--trade-db", required=True)
    parser.add_argument("--observation-start-utc", required=True,
                        help="Fixed UTC midnight, e.g. 2026-12-02T00:00:00Z")
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    result = run_cohort(
        capture_db=args.capture_db, shadow_db=args.shadow_db, trade_db=args.trade_db,
        observation_start_utc=args.observation_start_utc, source_commit=args.source_commit,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
