"""Read-only adapter for the six existing ASHUR Paper accounts.

This module opens the worker database with SQLite mode=ro and query_only=ON.
It never imports the worker, calls reset functions, or writes to the live Paper DB.
Because the worker does not persist raw OHLCV or intraday equity paths, exported
records are explicitly INSUFFICIENT_EVIDENCE and cannot qualify a strategy.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import sqlite3

from prospective_record_validator import validate_daily_record
from prospective_shadow_store import ProspectiveShadowStore

REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"
EXPECTED_ACCOUNTS = {
    "BNB_4H_KELTNER_ADX": ("BNB/USDT", "4h"),
    "BNB_4H_ADX_TREND": ("BNB/USDT", "4h"),
    "BNB_1H_DONCHIAN_ADX25": ("BNB/USDT", "1h"),
    "BNB_15M_EMA_TREND": ("BNB/USDT", "15m"),
    "SOL_4H_DONCHIAN_VOL": ("SOL/USDT", "4h"),
    "BNB_1D_DONCHIAN55": ("BNB/USDT", "1d"),
}
FEE_RATE = 0.001
SLIPPAGE_RATE = 0.0005
STARTING_CASH = 1000.0


def _parse_utc(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError(f"{field} must be timezone-aware UTC")
    return parsed.astimezone(timezone.utc)


def _finite(value, field: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{field} is invalid")
    return result


def _read_only_connection(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path).expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Paper database does not exist: {db_path}")
    conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    return conn


def capture_existing_paper_accounts(*, paper_db_path: str | Path,
                                    daily_store_path: str | Path,
                                    source_commit: str,
                                    snapshot_at_utc: str | None = None,
                                    max_mark_age_seconds: int = 900) -> dict:
    if len(source_commit) != 40 or any(ch not in "0123456789abcdef" for ch in source_commit):
        raise ValueError("source_commit must be a 40-character lowercase Git SHA")
    if max_mark_age_seconds <= 0:
        raise ValueError("max_mark_age_seconds must be positive")
    snapshot_at = _parse_utc(
        snapshot_at_utc or datetime.now(timezone.utc).isoformat(), "snapshot_at_utc"
    )
    day = snapshot_at.date().isoformat()
    daily_store = ProspectiveShadowStore(
        daily_store_path, registry_id=REGISTRY_ID, baseline_id=BASELINE_ID,
        cohort="existing-six-paper-read-only",
    )

    conn = _read_only_connection(paper_db_path)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Paper database integrity check failed: {integrity}")
        meta = dict(conn.execute("SELECT key,value FROM ashur_meta"))
        if meta.get("paper_baseline_id") != BASELINE_ID:
            raise ValueError("Paper database baseline_id mismatch; refusing to snapshot")
        accounts = conn.execute(
            "SELECT strategy_id,label,symbol,interval,cash,starting_cash FROM shadow_accounts ORDER BY strategy_id"
        ).fetchall()
        by_id = {row["strategy_id"]: row for row in accounts}
        if set(by_id) != set(EXPECTED_ACCOUNTS):
            raise ValueError("Paper account set does not match the frozen six-strategy cohort")

        results = []
        for strategy_id, (expected_symbol, expected_timeframe) in EXPECTED_ACCOUNTS.items():
            account = by_id[strategy_id]
            interval_map = {"15": "15m", "60": "1h", "240": "4h", "D": "1d"}
            timeframe = interval_map.get(account["interval"])
            if account["symbol"] != expected_symbol or timeframe != expected_timeframe:
                raise ValueError(f"Paper account definition changed: {strategy_id}")
            cash = _finite(account["cash"], "cash", minimum=0)
            starting_cash = _finite(account["starting_cash"], "starting_cash", minimum=0.00000001)
            if abs(starting_cash - STARTING_CASH) > 0.01:
                raise ValueError(f"unexpected starting cash for {strategy_id}")

            position = conn.execute(
                "SELECT * FROM shadow_positions WHERE strategy_id=?", (strategy_id,)
            ).fetchone()
            mark = conn.execute(
                "SELECT price,updated_at FROM shadow_marks WHERE strategy_id=?", (strategy_id,)
            ).fetchone()
            if mark is None:
                raise ValueError(f"missing Paper mark for {strategy_id}")
            mark_price = _finite(mark["price"], "mark_price", minimum=0.00000001)
            mark_at = _parse_utc(mark["updated_at"], "mark.updated_at")
            age = (snapshot_at - mark_at).total_seconds()
            if age < 0 or age > max_mark_age_seconds:
                raise ValueError(f"stale Paper mark for {strategy_id}: age_seconds={age:.1f}")

            liquidation_value = 0.0
            exposure_pct = 0.0
            unrealized = 0.0
            if position:
                qty = _finite(position["qty"], "position.qty", minimum=0.00000001)
                entry = _finite(position["entry"], "position.entry", minimum=0.00000001)
                entry_fee = _finite(position["entry_fee"], "position.entry_fee", minimum=0)
                liquidation_value = qty * mark_price * (1 - SLIPPAGE_RATE) * (1 - FEE_RATE)
                unrealized = liquidation_value - (qty * entry + entry_fee)
                exposure_pct = (qty * mark_price / max(cash + liquidation_value, 1e-12)) * 100
            equity = cash + liquidation_value
            if not math.isfinite(equity) or equity <= 0:
                raise ValueError(f"invalid Paper equity for {strategy_id}")

            previous_day = (snapshot_at.date() - timedelta(days=1)).isoformat()
            previous = daily_store.get(strategy_id, previous_day)
            if previous is None:
                day_start_equity = starting_cash
                continuity = False
            else:
                day_start_equity = _finite(previous["ending_equity_usdt"], "previous_day_equity", minimum=0.00000001)
                continuity = True
            day_trades = conn.execute(
                """SELECT entry,exit,qty,fees,pnl,reason,opened_at,closed_at
                   FROM shadow_trades WHERE strategy_id=? AND substr(closed_at,1,10)=?
                   ORDER BY id""",
                (strategy_id, day),
            ).fetchall()
            closed_pnls = [_finite(t["pnl"], "trade.pnl") for t in day_trades]
            fees = sum(_finite(t["fees"], "trade.fees", minimum=0) for t in day_trades)
            turnover = sum(
                (_finite(t["entry"], "trade.entry", minimum=0) + _finite(t["exit"], "trade.exit", minimum=0))
                * _finite(t["qty"], "trade.qty", minimum=0)
                for t in day_trades
            )
            fills = [
                _finite(price, "trade.fill_price", minimum=0.00000001)
                for trade in day_trades for price in (trade["entry"], trade["exit"])
            ]
            record = {
                "registry_id": REGISTRY_ID,
                "baseline_id": BASELINE_ID,
                "candidate_id": strategy_id,
                "candidate_version": "existing-paper-baseline-v2",
                "source_commit": source_commit,
                "symbol": expected_symbol,
                "timeframe": expected_timeframe,
                "utc_date": day,
                "data_provider": "ashur-paper-ledger-and-shadow-mark",
                "candle_count": 0,
                "gap_count": 0,
                "starting_equity_usdt": day_start_equity,
                "ending_equity_usdt": equity,
                "net_pnl_usdt": equity - day_start_equity,
                "fees_usdt": fees,
                "slippage_estimate_usdt": 0.0,
                "closed_trades": len(day_trades),
                "wins": sum(pnl > 0 for pnl in closed_pnls),
                "losses": sum(pnl < 0 for pnl in closed_pnls),
                "exposure_pct": min(100.0, max(0.0, exposure_pct)),
                "turnover_usdt": turnover,
                "max_intraday_drawdown_pct": 0.0,
                "entry_signal_timestamps_utc": [],
                "exit_signal_timestamps_utc": [],
                "simulated_fill_prices": fills,
                "exit_reasons": [str(t["reason"]) for t in day_trades],
                "mark_freshness": "FRESH",
                "reconciliation_status": "RECONCILED",
                "status": "INSUFFICIENT_EVIDENCE",
                "snapshot_at_utc": snapshot_at.isoformat(),
                "cash_usdt": cash,
                "liquidation_value_usdt": liquidation_value,
                "unrealized_pnl_usdt": unrealized,
                "mark_updated_at_utc": mark_at.isoformat(),
                "evidence_limitations": [
                    "worker database does not persist raw OHLCV candles",
                    "worker database does not persist intraday equity path",
                    "entry and exit signal timestamps are not recorded in shadow_trades",
                    "slippage is embedded in fills but is not separately attributable per trade",
                    "first snapshot has no previous UTC-day mark" if not continuity else
                    "daily drawdown cannot be reconstructed from end-of-day-only snapshots",
                ],
            }
            validate_daily_record(record)
            existing = daily_store.get(strategy_id, day)
            if existing is None:
                daily_store.append(record)
                disposition = "APPENDED"
            elif existing == record:
                disposition = "UNCHANGED"
            else:
                raise ValueError(
                    f"conflicting immutable Paper snapshot already exists: {strategy_id} {day}"
                )
            results.append({
                "strategy_id": strategy_id, "equity_usdt": round(equity, 4),
                "net_pnl_since_previous_snapshot_usdt": round(equity - day_start_equity, 4),
                "closed_trades_today": len(day_trades), "mark_age_seconds": round(age, 1),
                "status": "INSUFFICIENT_EVIDENCE", "store_disposition": disposition,
            })
        return {
            "mode": "READ_ONLY_PAPER_SNAPSHOT",
            "baseline_id": BASELINE_ID,
            "snapshot_at_utc": snapshot_at.isoformat(),
            "account_count": len(results),
            "records": results,
            "live_database_opened_read_only": True,
            "daily_store_integrity": daily_store.integrity_check(),
        }
    finally:
        conn.rollback()
        conn.close()


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper-db-path", required=True)
    parser.add_argument("--daily-store-path", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--snapshot-at-utc")
    parser.add_argument("--max-mark-age-seconds", type=int, default=900)
    args = parser.parse_args(argv)
    result = capture_existing_paper_accounts(
        paper_db_path=args.paper_db_path,
        daily_store_path=args.daily_store_path,
        source_commit=args.source_commit,
        snapshot_at_utc=args.snapshot_at_utc,
        max_mark_age_seconds=args.max_mark_age_seconds,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
