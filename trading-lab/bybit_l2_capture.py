"""Capture public Bybit Spot L2 snapshots for PAPER execution research."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from typing import Any, Callable, Mapping
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE_URL = "https://api.bybit.com/v5/market/orderbook"
DEFAULT_SYMBOLS = ("BTCUSDT", "ETHUSDT")


def _level_rows(raw: Any, name: str, *, descending: bool) -> list[list[str]]:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{name} must be a non-empty list")
    rows: list[list[str]] = []
    previous = None
    for i, item in enumerate(raw):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError(f"{name}[{i}] must contain price and quantity")
        if isinstance(item[0], bool) or isinstance(item[1], bool):
            raise ValueError(f"{name}[{i}] contains boolean price/quantity")
        try:
            price, qty = float(item[0]), float(item[1])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}[{i}] contains non-numeric price/quantity") from exc
        if not math.isfinite(price) or not math.isfinite(qty) or price <= 0 or qty <= 0:
            raise ValueError(f"{name}[{i}] contains invalid price/quantity")
        if previous is not None and (
            (descending and price > previous) or (not descending and price < previous)
        ):
            order = "descending" if descending else "ascending"
            raise ValueError(f"{name} must be sorted by {order} price")
        previous = price
        rows.append([str(item[0]), str(item[1])])
    return rows


def parse_orderbook_response(
    payload: Mapping[str, Any],
    *,
    symbol: str,
    captured_at_ms: int,
    max_book_age_ms: int = 3_000,
) -> dict[str, Any]:
    ret_code = payload.get("retCode")
    if isinstance(ret_code, bool) or not isinstance(ret_code, int) or ret_code != 0:
        raise ValueError(f"Bybit retCode={ret_code}: {payload.get('retMsg')}")
    if isinstance(captured_at_ms, bool) or not isinstance(captured_at_ms, int) or captured_at_ms < 0:
        raise ValueError("captured_at_ms must be a non-negative integer")
    if (isinstance(max_book_age_ms, bool) or not isinstance(max_book_age_ms, int)
            or max_book_age_ms < 0):
        raise ValueError("max_book_age_ms must be a non-negative integer")
    result = payload.get("result")
    if not isinstance(result, Mapping):
        raise ValueError("Bybit response result is missing")
    if result.get("s") != symbol:
        raise ValueError(f"response symbol mismatch: expected {symbol}, got {result.get('s')}")
    timestamp = result.get("ts")
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 0:
        raise ValueError("order-book timestamp is invalid")
    age = captured_at_ms - timestamp
    if age < 0 or age > max_book_age_ms:
        raise ValueError(f"order-book snapshot is stale or future-dated: age_ms={age}")
    bids = _level_rows(result.get("b"), "bids", descending=True)
    asks = _level_rows(result.get("a"), "asks", descending=False)
    best_bid = float(bids[0][0])
    best_ask = float(asks[0][0])
    if best_bid >= best_ask:
        raise ValueError("order book is crossed or locked")
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10_000.0
    return {
        "schema_version": 1,
        "source": "bybit_v5_public_spot_orderbook",
        "category": "spot",
        "symbol": symbol,
        "captured_at_ms": captured_at_ms,
        "captured_at_utc": datetime.fromtimestamp(captured_at_ms / 1000, timezone.utc).isoformat(),
        "book_timestamp_ms": timestamp,
        "book_age_ms": age,
        "update_id": result.get("u"),
        "cross_sequence": result.get("seq"),
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid,
        "spread_bps": spread_bps,
        "bids": bids,
        "asks": asks,
    }


def fetch_orderbook(
    symbol: str,
    *,
    limit: int = 50,
    timeout: float = 8.0,
    max_book_age_ms: int = 3_000,
    opener: Callable[..., Any] = urlopen,
    now_ms: Callable[[], int] | None = None,
) -> dict[str, Any]:
    if not isinstance(symbol, str) or not symbol or symbol.upper() != symbol:
        raise ValueError("symbol must be uppercase, e.g. BTCUSDT")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer from 1 to 1000")
    if isinstance(timeout, bool) or not math.isfinite(float(timeout)) or timeout <= 0:
        raise ValueError("timeout must be positive")
    if (isinstance(max_book_age_ms, bool) or not isinstance(max_book_age_ms, int)
            or max_book_age_ms < 0):
        raise ValueError("max_book_age_ms must be a non-negative integer")
    query = urlencode({"category": "spot", "symbol": symbol, "limit": limit})
    request = Request(
        f"{BASE_URL}?{query}",
        headers={"User-Agent": "ASHUR-PAPER-L2-Research/1.0", "Accept": "application/json"},
    )
    with opener(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    captured = (now_ms or (lambda: int(time.time() * 1000)))()
    return parse_orderbook_response(
        payload, symbol=symbol, captured_at_ms=captured, max_book_age_ms=max_book_age_ms
    )


def append_snapshot(path: str | Path, snapshot: Mapping[str, Any]) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(dict(snapshot), separators=(",", ":"), sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", nargs="+", default=list(DEFAULT_SYMBOLS))
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--max-book-age-ms", type=int, default=3_000)
    parser.add_argument("--output", default="research-output/bybit_spot_l2.ndjson")
    args = parser.parse_args()
    errors = 0
    for symbol in args.symbols:
        try:
            snapshot = fetch_orderbook(
                symbol, limit=args.limit, timeout=args.timeout,
                max_book_age_ms=args.max_book_age_ms,
            )
            append_snapshot(args.output, snapshot)
            print(
                f"L2_CAPTURE_OK symbol={symbol} age_ms={snapshot['book_age_ms']} "
                f"spread_bps={snapshot['spread_bps']:.4f} levels={len(snapshot['bids'])}/{len(snapshot['asks'])}"
            )
        except Exception as exc:
            errors += 1
            print(f"L2_CAPTURE_ERROR symbol={symbol} error={type(exc).__name__}:{str(exc)[:300]}")
    print(f"L2_CAPTURE_SUMMARY symbols={len(args.symbols)} errors={errors} output={args.output}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
