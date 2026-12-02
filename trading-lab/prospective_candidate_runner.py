"""Isolated B8 runner for the 48 frozen research-only candidate hypotheses.

The runner never imports the live worker or touches the existing Paper ledger.
It requires an explicitly frozen manifest and durable local database paths.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

import pandas as pd

from prospective_candidate_engine import CANDIDATES, prepare_candidate_frame, replay_daily
from prospective_market_capture import (
    INTERVALS, MarketCaptureStore, fetch_binance_candles_range,
)
from prospective_record_adapter import adapt_daily_records
from prospective_shadow_store import ProspectiveShadowStore
from prospective_trade_store import ProspectiveTradeStore

REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"
SYMBOLS = ("BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT")
TIMEFRAMES = ("15m", "1h")
WARMUP_BARS = 205


def load_frozen_manifest(path: str | Path, registry_path: str | Path) -> dict:
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    registry_bytes = Path(registry_path).read_bytes()
    expected_hash = hashlib.sha256(registry_bytes).hexdigest()
    if manifest.get("status") != "FROZEN":
        raise ValueError("forward manifest is not FROZEN; prospective clock cannot run")
    if manifest.get("registry_id") != REGISTRY_ID:
        raise ValueError("manifest registry_id mismatch")
    if manifest.get("baseline_id") != BASELINE_ID:
        raise ValueError("manifest baseline_id mismatch")
    if manifest.get("registry_sha256") != expected_hash:
        raise ValueError("frozen registry SHA-256 mismatch")
    source_commit = manifest.get("source_commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("manifest source_commit must be a 40-character Git SHA")
    start = manifest.get("observation_start_utc", "")
    try:
        parsed = datetime.fromisoformat(start.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid observation_start_utc") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("observation_start_utc must be timezone-aware UTC")
    if parsed.hour or parsed.minute or parsed.second or parsed.microsecond:
        raise ValueError("observation_start_utc must be exactly midnight UTC")
    if manifest.get("provider") != "binance-public":
        raise ValueError("manifest provider must be binance-public")
    if manifest.get("live_worker_enabled") is not False or manifest.get("leverage") is not False:
        raise ValueError("research runner requires live_worker_enabled=false and leverage=false")
    return manifest


def run_candidate_cohort(*, manifest: dict, data_dir: str | Path,
                         now_ms: int | None = None, fetcher=fetch_binance_candles_range) -> dict:
    if manifest.get("status") != "FROZEN":
        raise ValueError("forward manifest is not FROZEN; prospective clock cannot run")
    if manifest.get("registry_id") != REGISTRY_ID or manifest.get("baseline_id") != BASELINE_ID:
        raise ValueError("manifest registry/baseline identity mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("registry_sha256", ""))):
        raise ValueError("manifest registry_sha256 must be a 64-character lowercase SHA-256")
    if not re.fullmatch(r"[0-9a-f]{40}", str(manifest.get("source_commit", ""))):
        raise ValueError("manifest source_commit must be a 40-character lowercase Git SHA")
    if manifest.get("provider") != "binance-public":
        raise ValueError("manifest provider must be binance-public")
    if manifest.get("live_worker_enabled") is not False or manifest.get("leverage") is not False:
        raise ValueError("research runner requires live_worker_enabled=false and leverage=false")
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    start = datetime.fromisoformat(
        manifest["observation_start_utc"].replace("Z", "+00:00")
    )
    start_ms = int(start.timestamp() * 1000)
    cutoff = int(now_ms if now_ms is not None else datetime.now(timezone.utc).timestamp() * 1000)
    if cutoff <= start_ms:
        raise ValueError("prospective observation start has not been reached")

    capture = MarketCaptureStore(root / "market-capture.sqlite3")
    daily_store = ProspectiveShadowStore(
        root / "candidate-daily.sqlite3", registry_id=REGISTRY_ID,
        baseline_id=BASELINE_ID, cohort="research-only-48",
    )
    trade_store = ProspectiveTradeStore(
        root / "candidate-trades.sqlite3", registry_id=REGISTRY_ID,
        baseline_id=BASELINE_ID,
    )

    captured = []
    for symbol in SYMBOLS:
        for timeframe in TIMEFRAMES:
            interval = INTERVALS[timeframe]
            backfill_start = start_ms - WARMUP_BARS * interval
            provider, candles = fetcher(
                symbol.replace("/", ""), timeframe,
                start_time_ms=backfill_start, end_time_ms=cutoff, now_ms=cutoff,
            )
            inserted = capture.append(symbol.replace("/", ""), timeframe, provider, candles)
            captured.append({
                "symbol": symbol, "timeframe": timeframe, "received": len(candles),
                "inserted": inserted, "provider": provider,
            })

    saved_daily = 0
    unchanged_daily = 0
    processed_trades = 0
    for symbol in SYMBOLS:
        for timeframe in TIMEFRAMES:
            provider, candles = capture.read_ohlcv(
                symbol.replace("/", ""), timeframe, start_time_ms=start_ms - WARMUP_BARS * INTERVALS[timeframe],
                end_time_ms=cutoff,
            )
            frame = pd.DataFrame(candles)
            prepared = prepare_candidate_frame(frame, timeframe)
            for candidate in CANDIDATES:
                candidate_id = f"{candidate}_{symbol.replace('/', '')}_{timeframe}"
                daily_marks, trades = replay_daily(
                    prepared, candidate, symbol, timeframe,
                    observation_start_utc=manifest["observation_start_utc"],
                )
                records = adapt_daily_records(
                    daily_marks, trades, candidate_id=candidate_id, symbol=symbol,
                    timeframe=timeframe, candidate_version="v1",
                    source_commit=manifest["source_commit"], data_provider=provider,
                )
                # Do not persist partial first/last UTC days as final daily marks.
                for record in records:
                    if record["status"] != "VALID":
                        continue
                    existing = daily_store.get(candidate_id, record["utc_date"])
                    if existing is None:
                        daily_store.append(record)
                        saved_daily += 1
                    elif existing == record:
                        unchanged_daily += 1
                    else:
                        raise ValueError(
                            f"replay changed an immutable daily record: {candidate_id} {record['utc_date']}"
                        )
                for trade in trades:
                    trade_store.append(trade)
                    processed_trades += 1

    expected_candidates = [
        f"{candidate}_{symbol.replace('/', '')}_{timeframe}"
        for symbol in SYMBOLS for timeframe in TIMEFRAMES for candidate in CANDIDATES
    ]
    market_audit = capture.audit()
    daily_audit = daily_store.audit(
        expected_candidate_ids=expected_candidates,
        expected_utc_dates=sorted({
            row["utc_date"]
            for candidate_id in expected_candidates
            for row in _daily_rows_for_candidate(daily_store, candidate_id)
        }),
    )
    if daily_audit["observed_records"] == 0:
        daily_audit["valid"] = False
        daily_audit["reason"] = "no complete UTC-day records have been produced yet"
    trade_audit = trade_store.audit()
    return {
        "mode": "RESEARCH_ONLY_SHADOW",
        "live_orders": False,
        "baseline_id": BASELINE_ID,
        "registry_id": REGISTRY_ID,
        "candidate_count": len(expected_candidates),
        "captured_streams": captured,
        "saved_daily_records": saved_daily,
        "unchanged_daily_records": unchanged_daily,
        "processed_trade_records": processed_trades,
        "market_audit": market_audit,
        "trade_audit": trade_audit,
        "daily_store_integrity": daily_store.integrity_check(),
        "daily_audit": daily_audit,
    }


def _daily_rows_for_candidate(store: ProspectiveShadowStore, candidate_id: str) -> list[dict]:
    # Read only known dates from the append-only table; the store's public get() verifies hashes.
    import sqlite3
    with sqlite3.connect(store.path) as db:
        dates = [row[0] for row in db.execute(
            "SELECT utc_date FROM daily_records WHERE candidate_id=? ORDER BY utc_date",
            (candidate_id,),
        )]
    return [record for day in dates if (record := store.get(candidate_id, day)) is not None]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--registry", default="research_registry.json")
    parser.add_argument("--data-dir", required=True)
    args = parser.parse_args(argv)
    manifest = load_frozen_manifest(args.manifest, args.registry)
    result = run_candidate_cohort(manifest=manifest, data_dir=args.data_dir)
    print(json.dumps(result, indent=2, sort_keys=True))
    if (
        not result["market_audit"]["valid"]
        or not result["trade_audit"]["valid"]
        or not result["daily_audit"]["valid"]
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
