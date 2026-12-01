# ASHUR Spot execution model — Phase B3

Status: isolated research prototype; not connected to the PAPER worker, exchange APIs, or live orders.

## Current implementation gap

The deployed PAPER worker and historical replay currently use fixed proportional assumptions:
- fee: 0.10% each side;
- slippage: 0.05% each side;
- signal prices from closed candles / ticker;
- no order-book spread sweep, visible depth, market-impact estimate, partial fills, or unfilled IOC remainder.

The fixed fee assumption matches Bybit's published VIP 0 crypto-spot base rate of 0.10% maker / 0.10% taker for crypto-crypto pairs. Bybit warns rates may vary by region and account tier; the account's My Fee Rate page is authoritative. No account-specific fee tier has been verified.

## Bybit mechanics to model

- REST V5 order book returns bid/ask price levels with quantities and a server timestamp. The snapshot is usable only while fresh.
- Market orders are converted by Bybit into IOC limit orders for slippage protection; if liquidity is insufficient or no levels remain inside the slippage limit, the remainder is cancelled.
- Spot order book levels are sorted: bids descending, asks ascending.
- Bybit charges fees only on filled quantity; unfilled/cancelled quantity has no trading fee.
- For spot, fee denomination depends on the purchased asset. The prototype reports buy fee in base asset and sell fee in quote asset, plus a quote-equivalent field for analytics.

## Prototype behavior

`execution_model.py` is a deterministic pure function:
- validates book age, bid/ask ordering, crossed/locked book, finite values and parameter ranges;
- rejects excessive quoted spread;
- sweeps visible asks for buys / bids for sells;
- calculates VWAP and adverse slippage versus mid;
- applies configurable adverse impact and a Bybit-style slippage boundary;
- optionally caps order size as a fraction of recent base volume;
- returns FILLED / PARTIALLY_FILLED / UNFILLED / REJECTED and charges fees only on filled quantity.

No automatic retry, order submission, leverage, or live exchange connection exists.

## Public L2 capture utility

`bybit_l2_capture.py` fetches public Bybit V5 Spot order-book snapshots for BTCUSDT and ETHUSDT without credentials. It validates response code, symbol, timestamp freshness, level ordering and crossed books, then appends one JSON object per snapshot to an NDJSON file. It stores raw visible bid/ask levels, update/sequence IDs, capture time, book time, best prices, mid and quoted spread.

Example local PAPER research command:

```bash
python trading-lab/bybit_l2_capture.py --symbols BTCUSDT ETHUSDT --limit 50 --output trading-lab/research-output/bybit_spot_l2.ndjson
```

The collector does not send orders. Its parser has offline fixture tests; CI does not call Bybit or require API credentials. A one-time GitHub-hosted runner smoke request returned HTTP 403 for both BTCUSDT and ETHUSDT, so no live snapshot artifact was produced. Bybit's integration guide states that requests from US and Mainland China IPs are restricted; the exact runner egress location/cause was not independently confirmed. Do not retry rapidly or treat this as a parser failure. The next operational step is to run the collector from an approved non-restricted host/network and retain snapshots independently of Git commits.

### Strict input validation hardening — 2026-12-01
- Execution-model numeric inputs now reject booleans and non-numeric values rather than silently coercing them to 0/1.
- L2 parser now requires integer, non-boolean API return codes, capture timestamps and book-age limits; boolean price/quantity levels are rejected.
- Offline verification: execution model 13/13 tests PASS; combined L2 parser + execution suite 19/19 tests PASS on Python 3.12.
- This improves deterministic input safety only. It does not provide live order-book calibration or justify changing the worker's fixed-cost assumptions.

## Limitations still open

1. A single REST snapshot is not a queue-position or latency model. It cannot establish what would have filled after network delay.
2. Visible depth is not guaranteed to remain available; RPI liquidity is not included in the documented public order book.
3. The adverse-impact parameter is a stress assumption, not a calibrated market-impact curve.
4. Historical OHLCV does not contain historical L2 order-book snapshots. This model cannot be backfilled honestly from candles alone.
5. Recent base-volume participation is a coarse cap, not a substitute for depth/volume profile and volatility-aware impact.
6. The worker has not yet captured actual bid/ask, book timestamp, order-book depth, order intent, fill quantity, fee currency, or rejected remainder. These need event-level telemetry before forward validation.

## Required next validation

- Collect public Bybit Spot L2 snapshots for BTC/USDT and ETH/USDT in PAPER only, with server timestamps and freshness monitoring.
- Record simulated order intent, depth consumed, VWAP, fee currency/quote equivalent, partial/unfilled remainder, and model version.
- Compare the fixed 5 bps slippage model with observed spread + depth sweep + impact distributions by symbol and time of day.
- Run conservative p50/p90/p99 execution-cost stress and reject any model that understates observed costs.
- Keep the current fixed-cost historical results as legacy screening only; do not relabel them as L2-calibrated.
