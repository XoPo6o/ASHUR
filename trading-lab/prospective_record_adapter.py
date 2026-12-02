"""Adapt deterministic candidate replay marks to the strict B8 daily record schema."""
from __future__ import annotations

from datetime import datetime, timezone

from prospective_record_validator import validate_daily_record

REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"


def _utc_day(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("trade timestamps must be timezone-aware UTC")
    return parsed.date().isoformat()


def adapt_daily_records(daily_marks: list[dict], trades: list[dict], *,
                        candidate_id: str, symbol: str, timeframe: str,
                        candidate_version: str, source_commit: str,
                        data_provider: str = "binance-public") -> list[dict]:
    if len(source_commit) != 40 or any(ch not in "0123456789abcdef" for ch in source_commit):
        raise ValueError("source_commit must be a 40-character lowercase Git SHA")
    result = []
    for mark in daily_marks:
        day = mark["utc_date"]
        entries = [t for t in trades if _utc_day(t["entry_signal_at"]) == day]
        exits = [t for t in trades if _utc_day(t["exit_at"]) == day]
        record = dict(mark)
        record.update({
            "registry_id": REGISTRY_ID,
            "baseline_id": BASELINE_ID,
            "candidate_id": candidate_id,
            "symbol": symbol,
            "timeframe": timeframe,
            "candidate_version": candidate_version,
            "source_commit": source_commit,
            "data_provider": data_provider,
            "entry_signal_timestamps_utc": [t["entry_signal_at"] for t in entries],
            "exit_signal_timestamps_utc": [t["exit_at"] for t in exits if t["reason"] == "SIGNAL"],
            "simulated_fill_prices": (
                [t["entry_fill"] for t in trades if _utc_day(t["entry_at"]) == day]
                + [t["exit_fill"] for t in exits]
            ),
            "exit_reasons": [t["reason"] for t in exits],
        })
        validate_daily_record(record)
        result.append(record)
    return result
