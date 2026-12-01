"""Paper-only portfolio risk calculations.

This module is intentionally not wired into the trading worker yet. It provides
pure, testable valuation and latch calculations for a later observe-only rollout.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import sqlite3
from typing import Any, Mapping, Sequence


DEFAULT_LIMITS = {
    "daily_loss_pct": 2.0,
    "max_drawdown_pct": 8.0,
    "max_open_risk_pct": 1.5,
    "max_symbol_risk_pct": 0.75,
    "max_mark_age_seconds": 600,
}
DEFAULT_FEE_RATE = 0.001
DEFAULT_SLIPPAGE_RATE = 0.0005


def _validated_limits(limits: Mapping[str, float] | None = None) -> dict[str, float]:
    """Validate every risk threshold before it can influence authorization."""
    supplied = dict(limits or {})
    unknown = set(supplied) - set(DEFAULT_LIMITS)
    if unknown:
        raise ValueError(f"unknown risk limit keys: {', '.join(sorted(unknown))}")
    cfg = {**DEFAULT_LIMITS, **supplied}
    for key in (
        "daily_loss_pct", "max_drawdown_pct",
        "max_open_risk_pct", "max_symbol_risk_pct",
    ):
        if isinstance(cfg[key], bool):
            raise ValueError(f"{key} must be numeric, not boolean")
        value = float(cfg[key])
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError(f"{key} must be finite and between 0 and 100")
        cfg[key] = value
    age = cfg["max_mark_age_seconds"]
    if isinstance(age, bool) or not isinstance(age, int) or age < 0:
        raise ValueError("max_mark_age_seconds must be a non-negative integer")
    return cfg


def _finite_positive(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field} must be finite and positive")
    return number


def _finite_nonnegative(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} must be finite and non-negative")
    return number


def _utc_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def calculate_portfolio_snapshot(
    accounts: Sequence[Mapping[str, Any]],
    positions: Sequence[Mapping[str, Any]],
    marks: Mapping[str, Mapping[str, Any]],
    *,
    now: datetime | str,
    fee_rate: float = DEFAULT_FEE_RATE,
    slippage_rate: float = DEFAULT_SLIPPAGE_RATE,
    max_mark_age_seconds: int = DEFAULT_LIMITS["max_mark_age_seconds"],
) -> dict[str, Any]:
    """Value all accounts at conservative net liquidation marks; fail closed on stale marks."""
    now_utc = _utc_datetime(now)
    if isinstance(fee_rate, bool) or isinstance(slippage_rate, bool):
        raise ValueError("fee and slippage rates must be numeric, not boolean")
    fee_rate = float(fee_rate)
    slippage_rate = float(slippage_rate)
    if not (0 <= fee_rate < 1 and 0 <= slippage_rate < 1):
        raise ValueError("fee and slippage rates must be in [0, 1)")
    if (
        isinstance(max_mark_age_seconds, bool)
        or not isinstance(max_mark_age_seconds, int)
        or max_mark_age_seconds < 0
    ):
        raise ValueError("max_mark_age_seconds must be a non-negative integer")

    cash_total = 0.0
    symbols = set()
    accounts_by_id: dict[str, str] = {}
    for account in accounts:
        raw_strategy_id = account.get("strategy_id")
        raw_symbol = account.get("symbol")
        if (not isinstance(raw_strategy_id, str) or not isinstance(raw_symbol, str)
                or not raw_strategy_id.strip() or not raw_symbol.strip()):
            raise ValueError("every account must have a non-empty string strategy_id and symbol")
        strategy_id = raw_strategy_id.strip()
        symbol = raw_symbol.strip()
        if strategy_id in accounts_by_id:
            raise ValueError(f"duplicate account strategy_id: {strategy_id}")
        cash = _finite_nonnegative(account["cash"], "account cash")
        cash_total += cash
        accounts_by_id[strategy_id] = symbol
        symbols.add(symbol)

    missing_marks = []
    mark_prices: dict[str, float] = {}
    for symbol in symbols:
        mark = marks.get(symbol)
        if not isinstance(mark, Mapping):
            missing_marks.append(symbol)
            continue
        if "price" not in mark or "updated_at" not in mark:
            missing_marks.append(symbol)
            continue
        price = _finite_positive(mark["price"], f"{symbol} mark")
        updated_at = _utc_datetime(mark["updated_at"])
        age = (now_utc - updated_at).total_seconds()
        if age < 0 or age > max_mark_age_seconds:
            missing_marks.append(symbol)
            continue
        mark_prices[symbol] = price

    liquidation_value = 0.0
    open_risk_total = 0.0
    risk_by_symbol: dict[str, float] = {}
    position_values = []
    seen_position_strategies: set[str] = set()
    for position in positions:
        raw_strategy_id = position.get("strategy_id")
        raw_symbol = position.get("symbol")
        if not isinstance(raw_strategy_id, str) or not isinstance(raw_symbol, str):
            raise ValueError("open position strategy_id and symbol must be strings")
        strategy_id = raw_strategy_id.strip()
        symbol = raw_symbol.strip()
        if not strategy_id or strategy_id not in accounts_by_id:
            raise ValueError(f"open position references unknown strategy_id: {strategy_id or '<empty>'}")
        if strategy_id in seen_position_strategies:
            raise ValueError(f"duplicate open position for strategy_id: {strategy_id}")
        seen_position_strategies.add(strategy_id)
        if accounts_by_id[strategy_id] != symbol:
            raise ValueError(
                f"open position symbol mismatch for {strategy_id}: "
                f"account={accounts_by_id[strategy_id]}, position={symbol}"
            )
        if symbol not in mark_prices:
            missing_marks.append(symbol)
            continue
        qty = _finite_positive(position["qty"], f"{symbol} position qty")
        entry = _finite_positive(position["entry"], f"{symbol} entry")
        stop = _finite_positive(position["stop"], f"{symbol} stop")
        if stop >= entry:
            raise ValueError(f"{symbol} long stop must be below entry")
        mark_price = mark_prices[symbol]
        net_liquidation = qty * mark_price * (1 - slippage_rate) * (1 - fee_rate)
        liquidation_value += net_liquidation

        entry_fee = _finite_nonnegative(position.get("entry_fee", 0.0), f"{symbol} entry_fee")
        entry_cost = qty * entry + entry_fee
        stop_liquidation = qty * stop * (1 - slippage_rate) * (1 - fee_rate)
        stop_risk = max(0.0, entry_cost - stop_liquidation)
        open_risk_total += stop_risk
        risk_by_symbol[symbol] = risk_by_symbol.get(symbol, 0.0) + stop_risk
        position_values.append({
            "strategy_id": strategy_id,
            "symbol": symbol,
            "mark": mark_price,
            "net_liquidation_value": net_liquidation,
            "stop_risk": stop_risk,
        })

    missing_marks = sorted(set(missing_marks))
    equity = cash_total + liquidation_value
    if (not math.isfinite(equity) or equity <= 0 or not math.isfinite(open_risk_total)
            or any(not math.isfinite(value) for value in risk_by_symbol.values())):
        raise ValueError("portfolio equity and open risk must be finite and equity positive")
    return {
        "as_of": now_utc.isoformat(),
        "complete": not missing_marks,
        "missing_or_stale_symbols": missing_marks,
        "cash": cash_total,
        "liquidation_value": liquidation_value,
        "equity": equity,
        "open_risk": open_risk_total,
        "open_risk_by_symbol": risk_by_symbol,
        "positions": position_values,
    }


def evaluate_entry_risk(
    snapshot: Mapping[str, Any],
    *,
    symbol: str,
    proposed_stop_risk: float,
    limits: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Check portfolio-wide and same-symbol stop-risk caps for one proposed entry."""
    cfg = _validated_limits(limits)
    proposed = _finite_nonnegative(proposed_stop_risk, "proposed_stop_risk")
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol must be a non-empty string")
    if snapshot.get("complete") is not True:
        return {
            "allowed": False,
            "reason": "INCOMPLETE_OR_STALE_PORTFOLIO_MARKS",
            "open_risk_after": None,
            "symbol_risk_after": None,
        }
    equity = _finite_positive(snapshot["equity"], "portfolio equity")
    current_total = _finite_nonnegative(snapshot["open_risk"], "snapshot open risk")
    raw_risk_by_symbol = snapshot.get("open_risk_by_symbol")
    if not isinstance(raw_risk_by_symbol, Mapping):
        raise ValueError("snapshot open_risk_by_symbol must be a mapping")
    normalized_risk_by_symbol = {}
    for risk_symbol, raw_risk in raw_risk_by_symbol.items():
        if not isinstance(risk_symbol, str) or not risk_symbol.strip():
            raise ValueError("snapshot risk symbols must be non-empty strings")
        normalized_risk_by_symbol[risk_symbol] = _finite_nonnegative(
            raw_risk, f"snapshot {risk_symbol} open risk"
        )
    symbol_risk_sum = sum(normalized_risk_by_symbol.values())
    if not math.isfinite(symbol_risk_sum) or not math.isclose(
        symbol_risk_sum, current_total, rel_tol=1e-9, abs_tol=1e-9
    ):
        raise ValueError("snapshot total open risk does not reconcile to per-symbol risk")
    current_symbol = normalized_risk_by_symbol.get(symbol, 0.0)
    total_after = current_total + proposed
    symbol_after = current_symbol + proposed
    if not math.isfinite(total_after) or not math.isfinite(symbol_after):
        raise ValueError("post-entry open risk must be finite")
    total_pct = total_after / equity * 100
    symbol_pct = symbol_after / equity * 100
    reasons = []
    if total_pct > float(cfg["max_open_risk_pct"]):
        reasons.append("PORTFOLIO_OPEN_RISK_CAP")
    if symbol_pct > float(cfg["max_symbol_risk_pct"]):
        reasons.append("SYMBOL_OPEN_RISK_CAP")
    return {
        "allowed": not reasons,
        "reason": ",".join(reasons) if reasons else None,
        "open_risk_after": total_after,
        "symbol_risk_after": symbol_after,
        "open_risk_pct_after": total_pct,
        "symbol_risk_pct_after": symbol_pct,
    }


def evaluate_latches(
    *,
    equity: float,
    daily_start_equity: float,
    peak_equity: float,
    daily_latched: bool = False,
    hard_latched: bool = False,
    limits: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Pure daily-loss and high-watermark drawdown evaluation."""
    if not isinstance(daily_latched, bool) or not isinstance(hard_latched, bool):
        raise ValueError("latch states must be booleans")
    cfg = _validated_limits(limits)
    equity = _finite_positive(equity, "equity")
    daily_start_equity = _finite_positive(daily_start_equity, "daily_start_equity")
    peak_equity = _finite_positive(peak_equity, "peak_equity")
    daily_loss_pct = max(0.0, (daily_start_equity - equity) / daily_start_equity * 100)
    drawdown_pct = max(0.0, (peak_equity - equity) / peak_equity * 100)
    daily_latched = bool(daily_latched or daily_loss_pct >= float(cfg["daily_loss_pct"]))
    hard_latched = bool(hard_latched or drawdown_pct >= float(cfg["max_drawdown_pct"]))
    return {
        "daily_loss_pct": daily_loss_pct,
        "drawdown_pct": drawdown_pct,
        "daily_latched": daily_latched,
        "hard_latched": hard_latched,
        "would_block_new_entries": daily_latched or hard_latched,
    }


def init_risk_state(conn: sqlite3.Connection) -> None:
    """Create persistent latch state; safe to call repeatedly.

    The caller owns the transaction so risk-state updates can be committed atomically
    with a later entry authorization decision.
    """
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS portfolio_risk_state (
            singleton_id INTEGER PRIMARY KEY CHECK(singleton_id = 1),
            utc_date TEXT NOT NULL,
            daily_start_equity REAL NOT NULL,
            peak_equity REAL NOT NULL,
            last_equity REAL NOT NULL,
            daily_latched INTEGER NOT NULL DEFAULT 0,
            hard_latched INTEGER NOT NULL DEFAULT 0,
            hard_latch_at TEXT,
            last_updated_at TEXT NOT NULL,
            config_json TEXT NOT NULL
        )
    """)


def update_persistent_latches(
    conn: sqlite3.Connection,
    *,
    equity: float,
    now: datetime | str,
    initial_peak_equity: float | None = None,
    initial_daily_start_equity: float | None = None,
    new_day_start_equity: float | None = None,
    limits: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Persist latches; first initialization requires independently reconstructed baselines.

    The caller must derive initial_peak_equity from the preserved PAPER history and
    initial_daily_start_equity from the current UTC day's opening equity. Never
    initialize either value from the current snapshot implicitly: doing so could
    erase a drawdown that occurred before this guard's first run.
    """
    now_utc = _utc_datetime(now)
    equity = _finite_positive(equity, "equity")
    cfg = _validated_limits(limits)
    init_risk_state(conn)
    today = now_utc.date().isoformat()
    stamp = now_utc.isoformat()
    row = conn.execute(
        "SELECT * FROM portfolio_risk_state WHERE singleton_id=1"
    ).fetchone()

    if row is None:
        if initial_peak_equity is None or initial_daily_start_equity is None:
            raise ValueError(
                "first risk-state initialization requires explicit historical "
                "initial_peak_equity and initial_daily_start_equity"
            )
        daily_start = _finite_positive(
            initial_daily_start_equity, "initial_daily_start_equity"
        )
        # A reconstructed UTC day-start value may itself be a new high-watermark
        # if no observer snapshot was captured at the exact boundary.
        peak = max(
            _finite_positive(initial_peak_equity, "initial_peak_equity"),
            daily_start,
            equity,
        )
        daily_latched = hard_latched = False
        hard_latch_at = None
    else:
        try:
            stored_date = datetime.fromisoformat(row["utc_date"]).date().isoformat()
            if row["utc_date"] != stored_date:
                raise ValueError("stored UTC date is not canonical YYYY-MM-DD")
            if stored_date > today:
                raise ValueError("stored UTC date is ahead of the requested evaluation")
            stored_daily_start = _finite_positive(row["daily_start_equity"], "stored daily_start_equity")
            stored_peak = _finite_positive(row["peak_equity"], "stored peak_equity")
            stored_last_equity = _finite_positive(row["last_equity"], "stored last_equity")
            stored_daily_latched = row["daily_latched"]
            stored_hard_latched = row["hard_latched"]
            stored_config = json.loads(row["config_json"])
            last_updated = _utc_datetime(row["last_updated_at"])
            if stored_daily_latched not in (0, 1) or stored_hard_latched not in (0, 1):
                raise ValueError("stored latch flags must be 0 or 1")
            if stored_peak < stored_daily_start:
                raise ValueError("stored peak equity is below UTC day-start equity")
            if stored_config != cfg:
                raise ValueError("persisted risk configuration changed; explicit migration required")
            if last_updated > now_utc:
                raise ValueError("risk-state update timestamp is ahead of the requested evaluation")
            if row["hard_latch_at"] is not None:
                _utc_datetime(row["hard_latch_at"])
            if bool(stored_hard_latched) != (row["hard_latch_at"] is not None):
                raise ValueError("hard-latch flag and trigger timestamp disagree")
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"corrupt or incompatible portfolio risk state: {exc}") from exc
        daily_start = stored_daily_start
        peak = stored_peak
        daily_latched = bool(stored_daily_latched)
        hard_latched = bool(stored_hard_latched)
        hard_latch_at = row["hard_latch_at"]
        if stored_date != today:
            if new_day_start_equity is None:
                raise ValueError(
                    "UTC day rollover requires explicit historical new_day_start_equity"
                )
            daily_start = _finite_positive(new_day_start_equity, "new_day_start_equity")
            peak = max(peak, daily_start)
            daily_latched = False
        peak = max(peak, equity)

    metrics = evaluate_latches(
        equity=equity,
        daily_start_equity=daily_start,
        peak_equity=peak,
        daily_latched=daily_latched,
        hard_latched=hard_latched,
        limits=cfg,
    )
    if metrics["hard_latched"] and hard_latch_at is None:
        hard_latch_at = stamp
    conn.execute("""
        INSERT INTO portfolio_risk_state
            (singleton_id,utc_date,daily_start_equity,peak_equity,last_equity,
             daily_latched,hard_latched,hard_latch_at,last_updated_at,config_json)
        VALUES (1,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(singleton_id) DO UPDATE SET
            utc_date=excluded.utc_date,
            daily_start_equity=excluded.daily_start_equity,
            peak_equity=excluded.peak_equity,
            last_equity=excluded.last_equity,
            daily_latched=excluded.daily_latched,
            hard_latched=excluded.hard_latched,
            hard_latch_at=excluded.hard_latch_at,
            last_updated_at=excluded.last_updated_at,
            config_json=excluded.config_json
    """, (
        today, daily_start, peak, equity,
        int(metrics["daily_latched"]), int(metrics["hard_latched"]),
        hard_latch_at, stamp,
        json.dumps(cfg, sort_keys=True),
    ))
    return {
        **metrics,
        "utc_date": today,
        "daily_start_equity": daily_start,
        "peak_equity": peak,
        "equity": equity,
        "hard_latch_at": hard_latch_at,
        "last_updated_at": stamp,
    }
