"""Read-only PAPER portfolio risk observer.

This adapter never writes to the SQLite database, changes worker behavior, or
authorizes entries. It reconstructs a conservative current snapshot only.
Historical daily-start equity and experiment high-watermark are intentionally
not inferred from a single snapshot; latch evaluation remains unavailable until
those baselines are independently reconstructed from preserved history.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from portfolio_risk import calculate_portfolio_snapshot, DEFAULT_LIMITS


BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"
EXPECTED_STRATEGIES = frozenset({
    "BNB_15M_EMA_TREND",
    "BNB_1H_DONCHIAN_ADX25",
    "BNB_4H_ADX_TREND",
    "BNB_4H_KELTNER_ADX",
    "SOL_4H_DONCHIAN_VOL",
    "BNB_1D_DONCHIAN55",
})


def observe_database(
    database_path: str | Path,
    *,
    now: datetime | None = None,
    max_mark_age_seconds: int = DEFAULT_LIMITS["max_mark_age_seconds"],
) -> dict[str, Any]:
    path = Path(database_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    observed_at = now or datetime.now(timezone.utc)
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observer timestamp must be timezone-aware")
    if isinstance(max_mark_age_seconds, bool) or not isinstance(max_mark_age_seconds, int) or max_mark_age_seconds < 0:
        raise ValueError("max_mark_age_seconds must be a non-negative integer")

    uri = path.as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=10) as conn:
        conn.row_factory = sqlite3.Row
        required = {"shadow_accounts", "shadow_positions", "shadow_marks", "ashur_meta"}
        existing = {
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        missing_tables = sorted(required - existing)
        if missing_tables:
            raise ValueError(f"missing required PAPER tables: {missing_tables}")

        meta = {
            row["key"]: row["value"]
            for row in conn.execute(
                "SELECT key,value FROM ashur_meta WHERE key IN ('paper_baseline_id','paper_baseline_at')"
            )
        }
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"PAPER database integrity check failed: {integrity}")
        accounts = [dict(row) for row in conn.execute(
            "SELECT strategy_id,symbol,cash,starting_cash FROM shadow_accounts ORDER BY strategy_id"
        )]
        positions = [dict(row) for row in conn.execute(
            "SELECT strategy_id,symbol,qty,entry,entry_fee,stop FROM shadow_positions ORDER BY strategy_id"
        )]
        mark_rows = [dict(row) for row in conn.execute(
            "SELECT strategy_id,price,updated_at FROM shadow_marks ORDER BY strategy_id"
        )]

    if not accounts:
        raise ValueError("PAPER database contains no strategy accounts")
    account_ids = {row["strategy_id"] for row in accounts}
    if account_ids != EXPECTED_STRATEGIES:
        raise ValueError(
            "PAPER strategy identity set mismatch; "
            f"missing={sorted(EXPECTED_STRATEGIES - account_ids)}, "
            f"unexpected={sorted(account_ids - EXPECTED_STRATEGIES)}"
        )
    if meta.get("paper_baseline_id") != BASELINE_ID:
        raise ValueError("PAPER baseline ID mismatch; refusing to label this snapshot")

    accounts_by_id = {row["strategy_id"]: row for row in accounts}
    marks_by_symbol: dict[str, list[dict[str, Any]]] = {}
    stale_or_missing_accounts: list[str] = []
    now_utc = observed_at.astimezone(timezone.utc)
    for mark in mark_rows:
        account = accounts_by_id.get(mark["strategy_id"])
        if account is None:
            raise ValueError(f"orphan mark for strategy {mark['strategy_id']}")
        marks_by_symbol.setdefault(account["symbol"], []).append(mark)

    marks: dict[str, dict[str, Any]] = {}
    for symbol in sorted({row["symbol"] for row in accounts}):
        symbol_accounts = [row for row in accounts if row["symbol"] == symbol]
        symbol_marks = marks_by_symbol.get(symbol, [])
        marks_by_id = {row["strategy_id"]: row for row in symbol_marks}
        valid = []
        for account in symbol_accounts:
            mark = marks_by_id.get(account["strategy_id"])
            if mark is None:
                stale_or_missing_accounts.append(account["strategy_id"])
                continue
            updated_at = datetime.fromisoformat(
                mark["updated_at"].replace("Z", "+00:00")
            )
            if updated_at.tzinfo is None or updated_at.utcoffset() is None:
                stale_or_missing_accounts.append(account["strategy_id"])
                continue
            age = (now_utc - updated_at.astimezone(timezone.utc)).total_seconds()
            if age < 0 or age > max_mark_age_seconds:
                stale_or_missing_accounts.append(account["strategy_id"])
                continue
            valid.append((updated_at.astimezone(timezone.utc), mark))
        if len(valid) == len(symbol_accounts):
            _, newest = max(valid, key=lambda item: item[0])
            marks[symbol] = {
                "price": newest["price"],
                "updated_at": newest["updated_at"],
            }

    snapshot = calculate_portfolio_snapshot(
        accounts=accounts,
        positions=positions,
        marks=marks,
        now=now_utc,
        max_mark_age_seconds=max_mark_age_seconds,
    )
    return {
        "observer": "ASHUR_PORTFOLIO_RISK_OBSERVER",
        "mode": "READ_ONLY",
        "database_path": str(path),
        "baseline_id": meta["paper_baseline_id"],
        "baseline_at": meta.get("paper_baseline_at"),
        "observed_at": now_utc.isoformat(),
        "account_count": len(accounts),
        "position_count": len(positions),
        "mark_accounts_missing_or_stale": sorted(set(stale_or_missing_accounts)),
        "snapshot": snapshot,
        "historical_latches": {
            "status": "NOT_EVALUATED",
            "reason": (
                "A single current snapshot cannot reconstruct daily-start equity "
                "or the experiment high-watermark. No latch baseline was guessed."
            ),
        },
        "entry_authorization": "NOT_PROVIDED",
        "database_mutations": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to a copied PAPER SQLite database")
    parser.add_argument("--max-mark-age-seconds", type=int, default=DEFAULT_LIMITS["max_mark_age_seconds"])
    args = parser.parse_args()
    result = observe_database(
        args.db, max_mark_age_seconds=args.max_mark_age_seconds
    )
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
