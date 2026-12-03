"""Pure research helpers for robust news-event outcome measurement.

This module is deliberately isolated from the live Paper Worker. It does not
read a database, fetch market data, or place orders.
"""
from datetime import datetime, timedelta, timezone
import math

HORIZONS_SECONDS = {
    "5m": 5 * 60,
    "15m": 15 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "24h": 24 * 60 * 60,
}


def parse_utc(value):
    """Parse ISO timestamps and normalize them to timezone-aware UTC."""
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise TypeError("timestamp must be datetime or ISO string")
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def horizon_statuses(event_at, observed_at, completed=(), max_lateness_seconds=600):
    """Return pending/ready/missed/complete status for every research horizon.

    The first valid observation after a target time may be used only within the
    configured lateness tolerance. A delayed worker must not silently assign a
    much later price to an old horizon.
    """
    if not math.isfinite(float(max_lateness_seconds)) or max_lateness_seconds < 0:
        raise ValueError("max_lateness_seconds must be finite and non-negative")
    event_time = parse_utc(event_at)
    observed_time = parse_utc(observed_at)
    completed = set(completed)
    result = {}
    for name, seconds in HORIZONS_SECONDS.items():
        if name in completed:
            result[name] = "complete"
            continue
        due_at = event_time + timedelta(seconds=seconds)
        if observed_time < due_at:
            result[name] = "pending"
            continue
        lateness = (observed_time - due_at).total_seconds()
        result[name] = "ready" if lateness <= max_lateness_seconds else "missed"
    return result


def directional_returns(entry_price, exit_price, direction="long",
                        fee_rate=0.001, slippage_rate=0.0005):
    """Return gross/net counterfactual returns for long or short research.

    Costs are charged on both entry and exit. This is a conservative simple
    model, not a fill simulator; callers must record its assumptions.
    """
    entry = float(entry_price)
    exit_ = float(exit_price)
    fee = float(fee_rate)
    slippage = float(slippage_rate)
    if not math.isfinite(entry) or not math.isfinite(exit_) or entry <= 0 or exit_ <= 0:
        raise ValueError("prices must be finite and positive")
    if (not math.isfinite(fee) or not math.isfinite(slippage)
            or not 0 <= fee < 1 or not 0 <= slippage < 1):
        raise ValueError("fee and slippage rates must be finite and in [0, 1)")
    if direction == "long":
        gross = exit_ / entry - 1.0
        net = (exit_ * (1 - slippage) * (1 - fee)) / (
            entry * (1 + slippage) * (1 + fee)
        ) - 1.0
    elif direction == "short":
        gross = entry / exit_ - 1.0
        net = (entry * (1 - slippage) * (1 - fee)) / (
            exit_ * (1 + slippage) * (1 + fee)
        ) - 1.0
    else:
        raise ValueError("direction must be 'long' or 'short'")
    return {
        "gross_return": gross,
        "net_return": net,
        "estimated_cost_drag": gross - net,
        "direction": direction,
    }
