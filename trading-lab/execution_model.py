"""Deterministic Bybit Spot market-order execution model.

This is an isolated research component. It does not call the exchange or submit orders.
It sweeps a timestamped order-book snapshot, applies a taker fee and an explicit
adverse-impact allowance, and models IOC-style unfilled quantity.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


BPS = 10_000.0
DEFAULT_TAKER_FEE_RATE = 0.001  # Bybit VIP 0 crypto-spot reference; verify account tier/region.


def _positive(value: Any, field: str, *, allow_zero: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric, not boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be finite and {qualifier}")
    return number


def _levels(raw: Sequence[Sequence[Any]], field: str, *, descending: bool) -> list[tuple[float, float]]:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError(f"{field} must contain at least one price level")
    result: list[tuple[float, float]] = []
    previous = None
    for index, level in enumerate(raw):
        if not isinstance(level, (list, tuple)) or len(level) != 2:
            raise ValueError(f"{field}[{index}] must be [price, quantity]")
        price = _positive(level[0], f"{field}[{index}].price")
        qty = _positive(level[1], f"{field}[{index}].quantity")
        if previous is not None:
            if descending and price > previous:
                raise ValueError(f"{field} must be sorted by descending price")
            if not descending and price < previous:
                raise ValueError(f"{field} must be sorted by ascending price")
        previous = price
        result.append((price, qty))
    return result


def simulate_spot_market_order(
    order_book: Mapping[str, Any],
    *,
    side: str,
    quantity: float,
    now_ms: int,
    taker_fee_rate: float = DEFAULT_TAKER_FEE_RATE,
    max_book_age_ms: int = 1_000,
    max_spread_bps: float = 25.0,
    slippage_tolerance_bps: float = 100.0,
    adverse_impact_bps: float = 0.0,
    recent_base_volume: float | None = None,
    max_participation_rate: float | None = None,
) -> dict[str, Any]:
    """Simulate a Spot IOC market order against visible depth.

    Buy quantity is expressed in base asset. Buy fees are reported in base and
    converted to quote-equivalent for comparison. Sell fees are deducted in quote.
    Unfilled quantity is not charged a fee. A participation cap is optional but,
    when enabled, requires a positive recent base-volume observation.
    """
    side = str(side).strip().lower()
    if side not in {"buy", "sell"}:
        raise ValueError("side must be 'buy' or 'sell'")
    requested = _positive(quantity, "quantity")
    if isinstance(now_ms, bool) or not isinstance(now_ms, int) or now_ms < 0:
        raise ValueError("now_ms must be a non-negative integer")
    if isinstance(max_book_age_ms, bool) or not isinstance(max_book_age_ms, int) or max_book_age_ms < 0:
        raise ValueError("max_book_age_ms must be a non-negative integer")

    fee_rate = _positive(taker_fee_rate, "taker_fee_rate", allow_zero=True)
    impact_bps = _positive(adverse_impact_bps, "adverse_impact_bps", allow_zero=True)
    spread_limit = _positive(max_spread_bps, "max_spread_bps", allow_zero=True)
    slippage_limit = _positive(slippage_tolerance_bps, "slippage_tolerance_bps", allow_zero=True)
    if fee_rate >= 1 or impact_bps >= BPS or spread_limit >= BPS or slippage_limit >= BPS:
        raise ValueError("fee and basis-point parameters are outside supported ranges")

    timestamp = order_book.get("timestamp_ms")
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 0:
        raise ValueError("order_book.timestamp_ms must be a non-negative integer")
    age_ms = now_ms - timestamp
    if age_ms < 0 or age_ms > max_book_age_ms:
        return {
            "status": "REJECTED", "reason": "STALE_OR_FUTURE_ORDER_BOOK",
            "requested_qty": requested, "filled_qty": 0.0,
            "remaining_qty": requested, "book_age_ms": age_ms,
        }

    bids = _levels(order_book.get("bids"), "bids", descending=True)
    asks = _levels(order_book.get("asks"), "asks", descending=False)
    best_bid, best_ask = bids[0][0], asks[0][0]
    if best_bid >= best_ask:
        raise ValueError("order book is crossed or locked")
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * BPS
    if spread_bps > spread_limit:
        return {
            "status": "REJECTED", "reason": "SPREAD_ABOVE_LIMIT",
            "requested_qty": requested, "filled_qty": 0.0,
            "remaining_qty": requested, "book_age_ms": age_ms,
            "spread_bps": spread_bps,
        }

    executable_qty = requested
    participation_cap = None
    if max_participation_rate is not None:
        rate = _positive(max_participation_rate, "max_participation_rate")
        if rate > 1:
            raise ValueError("max_participation_rate must be <= 1")
        if recent_base_volume is None:
            raise ValueError("recent_base_volume is required when participation cap is enabled")
        volume = _positive(recent_base_volume, "recent_base_volume")
        participation_cap = volume * rate
        executable_qty = min(requested, participation_cap)

    levels = asks if side == "buy" else bids
    best_opposite = best_ask if side == "buy" else best_bid
    price_limit = (
        best_opposite * (1.0 + slippage_limit / BPS)
        if side == "buy"
        else best_opposite * (1.0 - slippage_limit / BPS)
    )
    filled = 0.0
    quote_notional = 0.0
    fills = []
    for raw_price, available_qty in levels:
        adjusted_price = raw_price * (
            1.0 + impact_bps / BPS if side == "buy" else 1.0 - impact_bps / BPS
        )
        if (side == "buy" and adjusted_price > price_limit) or (
            side == "sell" and adjusted_price < price_limit
        ):
            break
        take = min(available_qty, executable_qty - filled)
        if take <= 0:
            break
        quote = take * adjusted_price
        fills.append({"price": adjusted_price, "qty": take, "quote": quote})
        filled += take
        quote_notional += quote
        if filled >= executable_qty:
            break

    remaining = max(0.0, requested - filled)
    avg_price = quote_notional / filled if filled else None
    if side == "buy":
        fee_base = filled * fee_rate
        fee_quote = 0.0
        net_base_received = filled - fee_base
        net_quote_received = None
        fee_quote_equivalent = fee_base * avg_price if avg_price is not None else 0.0
    else:
        fee_base = 0.0
        fee_quote = quote_notional * fee_rate
        net_base_received = None
        net_quote_received = quote_notional - fee_quote
        fee_quote_equivalent = fee_quote

    if filled <= 0:
        status = "UNFILLED"
    elif remaining > max(1e-12, requested * 1e-12):
        status = "PARTIALLY_FILLED"
    else:
        status = "FILLED"

    adverse_slippage_bps = None
    if avg_price is not None:
        adverse_slippage_bps = (
            (avg_price - mid) / mid * BPS
            if side == "buy"
            else (mid - avg_price) / mid * BPS
        )

    return {
        "status": status,
        "reason": None if status == "FILLED" else "IOC_REMAINDER_UNFILLED",
        "side": side,
        "requested_qty": requested,
        "executable_qty_after_participation_cap": executable_qty,
        "filled_qty": filled,
        "remaining_qty": remaining,
        "participation_cap_qty": participation_cap,
        "fills": fills,
        "quote_notional": quote_notional,
        "average_fill_price": avg_price,
        "mid_price": mid,
        "spread_bps": spread_bps,
        "adverse_slippage_vs_mid_bps": adverse_slippage_bps,
        "book_age_ms": age_ms,
        "taker_fee_rate": fee_rate,
        "fee_base": fee_base,
        "fee_quote": fee_quote,
        "fee_quote_equivalent": fee_quote_equivalent,
        "net_base_received": net_base_received,
        "net_quote_received": net_quote_received,
    }
