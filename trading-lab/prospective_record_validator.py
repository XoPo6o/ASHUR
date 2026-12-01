"""Fail-closed validation for prospective ASHUR daily shadow records."""
from __future__ import annotations

from datetime import date, datetime, timezone
import math
import re
from typing import Any, Iterable

REQUIRED_FIELDS = {
    "registry_id", "baseline_id", "candidate_id", "candidate_version", "source_commit",
    "symbol", "timeframe", "utc_date", "data_provider", "candle_count",
    "gap_count", "starting_equity_usdt", "ending_equity_usdt", "net_pnl_usdt",
    "fees_usdt", "slippage_estimate_usdt", "closed_trades", "wins", "losses",
    "exposure_pct", "turnover_usdt", "max_intraday_drawdown_pct",
    "entry_signal_timestamps_utc", "exit_signal_timestamps_utc",
    "simulated_fill_prices", "exit_reasons", "mark_freshness",
    "reconciliation_status", "status",
}
STATUSES = {"VALID", "INVALID_DATA", "INSUFFICIENT_EVIDENCE", "RISK_BREACH"}
FRESHNESS = {"FRESH", "STALE", "MISSING"}
RECONCILIATION = {"RECONCILED", "UNRECONCILED"}


def _finite_number(record: dict[str, Any], key: str, *, minimum: float | None = None) -> float:
    value = record[key]
    if isinstance(value, bool):
        raise ValueError(f"{key} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be numeric") from exc
    if not math.isfinite(number) or (minimum is not None and number < minimum):
        raise ValueError(f"{key} must be finite and >= {minimum}")
    return number


def _utc_timestamp(value: Any, field: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError(f"{field} must be timezone-aware UTC")


def validate_daily_record(record: dict[str, Any], *, pnl_tolerance_usdt: float = 0.01) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("daily record must be an object")
    missing = sorted(REQUIRED_FIELDS - set(record))
    if missing:
        raise ValueError(f"missing required fields: {missing}")

    for key in ("registry_id", "baseline_id", "candidate_id", "candidate_version", "symbol", "timeframe", "data_provider"):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f"{key} must be a non-empty string")
    if not re.fullmatch(r"[0-9a-f]{40}", str(record["source_commit"])):
        raise ValueError("source_commit must be a 40-character lowercase Git SHA")
    try:
        date.fromisoformat(record["utc_date"])
    except (TypeError, ValueError) as exc:
        raise ValueError("utc_date must be YYYY-MM-DD") from exc
    if not isinstance(record["utc_date"], str) or len(record["utc_date"]) != 10:
        raise ValueError("utc_date must be YYYY-MM-DD")

    integer_fields = ("candle_count", "gap_count", "closed_trades", "wins", "losses")
    for key in integer_fields:
        value = record[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{key} must be a non-negative integer")
    if record["gap_count"] > record["candle_count"]:
        raise ValueError("gap_count cannot exceed candle_count")
    if record["wins"] + record["losses"] > record["closed_trades"]:
        raise ValueError("wins plus losses cannot exceed closed_trades")

    start = _finite_number(record, "starting_equity_usdt", minimum=0.00000001)
    end = _finite_number(record, "ending_equity_usdt", minimum=0.00000001)
    pnl = _finite_number(record, "net_pnl_usdt")
    if abs((end - start) - pnl) > pnl_tolerance_usdt:
        raise ValueError("net_pnl_usdt does not reconcile to ending minus starting equity")
    for key in ("fees_usdt", "slippage_estimate_usdt", "turnover_usdt"):
        _finite_number(record, key, minimum=0)
    for key in ("exposure_pct", "max_intraday_drawdown_pct"):
        value = _finite_number(record, key, minimum=0)
        if value > 100:
            raise ValueError(f"{key} cannot exceed 100")

    for key in ("entry_signal_timestamps_utc", "exit_signal_timestamps_utc"):
        if not isinstance(record[key], list):
            raise ValueError(f"{key} must be a list")
        for stamp in record[key]:
            _utc_timestamp(stamp, key)
    if not isinstance(record["simulated_fill_prices"], list):
        raise ValueError("simulated_fill_prices must be a list")
    for price in record["simulated_fill_prices"]:
        if isinstance(price, bool) or not math.isfinite(float(price)) or float(price) <= 0:
            raise ValueError("simulated fill prices must be finite and positive")
    if not isinstance(record["exit_reasons"], list) or any(not isinstance(x, str) or not x for x in record["exit_reasons"]):
        raise ValueError("exit_reasons must be a list of non-empty strings")

    if record["mark_freshness"] not in FRESHNESS:
        raise ValueError("mark_freshness must be FRESH, STALE, or MISSING")
    if record["reconciliation_status"] not in RECONCILIATION:
        raise ValueError("reconciliation_status must be RECONCILED or UNRECONCILED")
    if record["status"] not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    if record["status"] == "VALID":
        if record["gap_count"] != 0 or record["mark_freshness"] != "FRESH":
            raise ValueError("VALID record cannot contain candle gaps or stale/missing marks")
        if record["reconciliation_status"] != "RECONCILED":
            raise ValueError("VALID record must be reconciled")
    return {"candidate_id": record["candidate_id"], "utc_date": record["utc_date"], "status": record["status"]}


def validate_batch(
    records: Iterable[dict[str, Any]],
    *,
    expected_candidate_ids: Iterable[str],
    expected_utc_dates: Iterable[str],
) -> dict[str, Any]:
    candidates = sorted(set(expected_candidate_ids))
    dates = sorted(set(expected_utc_dates))
    if not candidates or not dates:
        raise ValueError("expected candidate IDs and UTC dates must be non-empty")
    for value in dates:
        try:
            parsed = date.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid expected UTC date: {value!r}") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"expected UTC date must be YYYY-MM-DD: {value!r}")

    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    valid_count = 0
    for index, record in enumerate(records):
        try:
            summary = validate_daily_record(record)
            key = (summary["candidate_id"], summary["utc_date"])
            if key in seen:
                raise ValueError(f"duplicate candidate/day record: {key}")
            seen.add(key)
            if key[0] not in candidates or key[1] not in dates:
                raise ValueError(f"unexpected candidate/day record: {key}")
            if summary["status"] == "VALID":
                valid_count += 1
        except (TypeError, ValueError) as exc:
            errors.append(f"record[{index}]: {exc}")

    expected = {(candidate, day) for candidate in candidates for day in dates}
    missing = sorted(expected - seen)
    if missing:
        errors.append(f"missing candidate/day records: {missing}")
    return {
        "valid": not errors,
        "expected_records": len(expected),
        "observed_records": len(seen),
        "valid_records": valid_count,
        "missing_records": missing,
        "errors": errors,
    }
