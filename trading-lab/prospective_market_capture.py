"""Read-only, isolated closed-candle capture for B8 prospective research.

This module stores market data only. It does not calculate signals, simulate orders,
modify Paper state, or authorize entries. Provider identity is explicit per capture.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Callable, Iterable
import urllib.parse
import urllib.request

INTERVALS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
SYMBOLS = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT")
REGISTRY_ID = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE_ID = "ashur-paper-30d-2026-11-25-v2"


def validate_closed_candles(rows: Iterable[dict], timeframe: str, *, now_ms: int) -> list[dict]:
    if timeframe not in INTERVALS:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    interval = INTERVALS[timeframe]
    result = sorted((dict(row) for row in rows), key=lambda row: int(row["open_time_ms"]))
    if not result:
        raise ValueError("empty candle batch")
    seen = set()
    previous = None
    for row in result:
        stamp = int(row["open_time_ms"])
        if stamp in seen:
            raise ValueError("duplicate candle timestamp")
        seen.add(stamp)
        if stamp % interval:
            raise ValueError("unaligned candle timestamp")
        if stamp + interval > int(now_ms):
            raise ValueError("unclosed candle in capture")
        values = [float(row[k]) for k in ("open", "high", "low", "close", "volume")]
        if not all(__import__("math").isfinite(v) for v in values):
            raise ValueError("non-finite OHLCV value")
        o, h, l, c, volume = values
        if min(o, h, l, c) <= 0 or volume < 0 or h < max(o, c, l) or l > min(o, c):
            raise ValueError("invalid OHLCV range")
        if previous is not None and stamp - previous != interval:
            raise ValueError("candle gap or irregular interval")
        previous = stamp
        row["open_time_ms"] = stamp
        for key, value in zip(("open", "high", "low", "close", "volume"), values):
            row[key] = value
    return result


def fetch_binance_candles(symbol: str, timeframe: str, *, limit: int = 350,
                          now_ms: int | None = None, opener=urllib.request.urlopen) -> tuple[str, list[dict]]:
    if timeframe not in INTERVALS or timeframe == "4h":
        # Binance spot supports 4h, but the interval is passed through verbatim.
        if timeframe != "4h":
            raise ValueError(f"unsupported timeframe: {timeframe}")
    query = urllib.parse.urlencode({"symbol": symbol, "interval": timeframe, "limit": limit})
    url = "https://data-api.binance.vision/api/v3/klines?" + query
    request = urllib.request.Request(url, headers={"User-Agent": "ASHUR-B8-Research/1.0"})
    with opener(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    rows = [{
        "open_time_ms": int(r[0]), "open": float(r[1]), "high": float(r[2]),
        "low": float(r[3]), "close": float(r[4]), "volume": float(r[5]),
        "close_time_ms": int(r[6]),
    } for r in payload]
    cutoff = int(now_ms if now_ms is not None else time.time() * 1000)
    rows = [r for r in rows if r["close_time_ms"] < cutoff]
    return "binance-public", validate_closed_candles(rows, timeframe, now_ms=cutoff)


class MarketCaptureStore:
    def __init__(self, path: str | Path, *, registry_id: str = REGISTRY_ID,
                 baseline_id: str = BASELINE_ID):
        self.path = Path(path)
        if str(path) == ":memory:":
            raise ValueError("capture store must be a durable file")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_id, self.baseline_id = registry_id, baseline_id
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_update BEFORE UPDATE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("CREATE TRIGGER IF NOT EXISTS metadata_no_delete BEFORE DELETE ON metadata BEGIN SELECT RAISE(ABORT,'metadata is immutable'); END")
            db.execute("""CREATE TABLE IF NOT EXISTS candles (
                symbol TEXT NOT NULL, timeframe TEXT NOT NULL, open_time_ms INTEGER NOT NULL,
                provider TEXT NOT NULL, candle_json TEXT NOT NULL, sha256 TEXT NOT NULL,
                PRIMARY KEY(symbol,timeframe,open_time_ms))""")
            db.execute("CREATE TRIGGER IF NOT EXISTS candles_no_update BEFORE UPDATE ON candles BEGIN SELECT RAISE(ABORT,'append-only'); END")
            db.execute("CREATE TRIGGER IF NOT EXISTS candles_no_delete BEFORE DELETE ON candles BEGIN SELECT RAISE(ABORT,'append-only'); END")
            expected = {"registry_id": registry_id, "baseline_id": baseline_id}
            existing = dict(db.execute("SELECT key,value FROM metadata"))
            if existing and existing != expected:
                raise ValueError("capture store identity mismatch")
            if not existing:
                db.executemany("INSERT INTO metadata VALUES (?,?)", sorted(expected.items()))

    def append(self, symbol: str, timeframe: str, provider: str, candles: list[dict]) -> int:
        inserted = 0
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA synchronous=FULL")
            for candle in candles:
                canonical = json.dumps(candle, sort_keys=True, separators=(",", ":"), allow_nan=False)
                digest = hashlib.sha256(canonical.encode()).hexdigest()
                key = (symbol, timeframe, int(candle["open_time_ms"]))
                old = db.execute("SELECT provider,candle_json,sha256 FROM candles WHERE symbol=? AND timeframe=? AND open_time_ms=?", key).fetchone()
                if old:
                    if old != (provider, canonical, digest):
                        raise ValueError(f"conflicting candle already stored: {key}")
                    continue
                db.execute("INSERT INTO candles VALUES (?,?,?,?,?,?)",
                           (*key, provider, canonical, digest))
                inserted += 1
        return inserted

    def audit(self) -> dict:
        with sqlite3.connect(self.path) as db:
            rows = db.execute(
                "SELECT symbol,timeframe,open_time_ms,provider,candle_json,sha256 FROM candles"
            ).fetchall()
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            metadata = dict(db.execute("SELECT key,value FROM metadata"))
        expected_metadata = {"registry_id": self.registry_id, "baseline_id": self.baseline_id}
        metadata_valid = metadata == expected_metadata
        hash_errors = []
        semantic_errors = []
        groups: dict[tuple[str, str, str], list[dict]] = {}
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        for symbol, timeframe, open_time_ms, provider, raw, digest in rows:
            key = (symbol, timeframe, open_time_ms)
            if hashlib.sha256(raw.encode()).hexdigest() != digest:
                hash_errors.append(key)
                continue
            try:
                candle = json.loads(raw)
                if not isinstance(candle, dict) or int(candle["open_time_ms"]) != open_time_ms:
                    raise ValueError("candle payload timestamp does not match database key")
                if not isinstance(provider, str) or not provider.strip():
                    raise ValueError("candle provider is missing")
                interval = INTERVALS.get(timeframe)
                if interval is None:
                    raise ValueError("unsupported stored timeframe")
                if "close_time_ms" in candle and int(candle["close_time_ms"]) != open_time_ms + interval - 1:
                    raise ValueError("candle close timestamp does not match timeframe")
                groups.setdefault((symbol, timeframe, provider), []).append(candle)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                semantic_errors.append(f"{key}: {exc}")
        for group_key, candles in groups.items():
            try:
                validate_closed_candles(candles, group_key[1], now_ms=now_ms)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                semantic_errors.append(f"{group_key}: {exc}")
        return {
            "sqlite_integrity": integrity,
            "candle_count": len(rows),
            "hash_errors": hash_errors,
            "semantic_errors": semantic_errors,
            "metadata_valid": metadata_valid,
            "valid": integrity == "ok" and metadata_valid and not hash_errors and not semantic_errors,
        }


def capture_stream(store: MarketCaptureStore, symbol: str, timeframe: str,
                   fetcher: Callable = fetch_binance_candles, *, now_ms: int | None = None) -> dict:
    provider, candles = fetcher(symbol, timeframe, now_ms=now_ms)
    inserted = store.append(symbol, timeframe, provider, candles)
    return {"symbol": symbol, "timeframe": timeframe, "provider": provider,
            "received": len(candles), "inserted": inserted,
            "last_candle_open_ms": candles[-1]["open_time_ms"]}


def fetch_binance_candles_range(symbol: str, timeframe: str, *, start_time_ms: int,
                               end_time_ms: int | None = None, now_ms: int | None = None,
                               opener=urllib.request.urlopen, page_limit: int = 1000,
                               max_pages: int = 100) -> tuple[str, list[dict]]:
    """Paginate a single-provider contiguous closed-candle range from Binance public data."""
    if timeframe not in INTERVALS:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    if page_limit < 1 or page_limit > 1000 or max_pages < 1:
        raise ValueError("invalid pagination limits")
    interval = INTERVALS[timeframe]
    cutoff = int(now_ms if now_ms is not None else time.time() * 1000)
    end = min(int(end_time_ms) if end_time_ms is not None else cutoff, cutoff)
    cursor = int(start_time_ms)
    if cursor < 0 or cursor % interval or end <= cursor:
        raise ValueError("range boundaries must be positive, aligned UTC milliseconds")
    collected: list[dict] = []
    for _ in range(max_pages):
        query = urllib.parse.urlencode({
            "symbol": symbol, "interval": timeframe, "limit": page_limit,
            "startTime": cursor, "endTime": end,
        })
        request = urllib.request.Request(
            "https://data-api.binance.vision/api/v3/klines?" + query,
            headers={"User-Agent": "ASHUR-B8-Research/1.0"},
        )
        with opener(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not payload:
            break
        page = [{
            "open_time_ms": int(row[0]), "open": float(row[1]), "high": float(row[2]),
            "low": float(row[3]), "close": float(row[4]), "volume": float(row[5]),
            "close_time_ms": int(row[6]),
        } for row in payload]
        page = [row for row in page if row["close_time_ms"] < cutoff and row["open_time_ms"] < end]
        if not page:
            break
        collected.extend(page)
        next_cursor = max(row["open_time_ms"] for row in page) + interval
        if next_cursor <= cursor:
            raise RuntimeError("Binance pagination did not advance")
        cursor = next_cursor
        if cursor >= end or len(payload) < page_limit:
            break
    else:
        raise RuntimeError("Binance pagination exceeded max_pages; refusing partial history")
    if not collected:
        raise ValueError("no closed candles returned for requested range")
    # Full-range validation deliberately rejects gaps; do not bridge outages silently.
    validated = validate_closed_candles(collected, timeframe, now_ms=cutoff)
    if validated[0]["open_time_ms"] != start_time_ms:
        raise ValueError("requested range start candle is missing")
    return "binance-public", validated


def _read_ohlcv(self, symbol: str, timeframe: str, *, start_time_ms: int | None = None,
                end_time_ms: int | None = None) -> tuple[str, list[dict]]:
    query = "SELECT provider,candle_json,sha256 FROM candles WHERE symbol=? AND timeframe=?"
    params: list = [symbol, timeframe]
    if start_time_ms is not None:
        query += " AND open_time_ms>=?"
        params.append(int(start_time_ms))
    if end_time_ms is not None:
        query += " AND open_time_ms<?"
        params.append(int(end_time_ms))
    query += " ORDER BY open_time_ms"
    with sqlite3.connect(self.path) as db:
        rows = db.execute(query, params).fetchall()
    if not rows:
        raise ValueError(f"no captured candles for {symbol} {timeframe}")
    providers = {row[0] for row in rows}
    if len(providers) != 1:
        raise ValueError("provider changed inside one candle series; refusing mixed-source replay")
    candles = []
    for provider, raw, digest in rows:
        if hashlib.sha256(raw.encode()).hexdigest() != digest:
            raise RuntimeError("stored candle SHA-256 integrity check failed")
        candle = json.loads(raw)
        candle["timestamp"] = datetime.fromtimestamp(
            int(candle["open_time_ms"]) / 1000, tz=timezone.utc
        ).isoformat()
        candles.append(candle)
    return next(iter(providers)), candles


MarketCaptureStore.read_ohlcv = _read_ohlcv
