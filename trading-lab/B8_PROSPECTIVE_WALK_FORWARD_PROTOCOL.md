# B8 — Prospective Walk-Forward Protocol

Status: DESIGN FROZEN FOR IMPLEMENTATION
Created: 2026-12-01
Parent research registry: ASHUR-PROFIT-ENGINEERING-2026-12-01
Mode: PAPER / SHADOW only; no exchange orders; no leverage.

## 1. Why a fresh forward period is mandatory

The historical held-out 20% test has already been inspected during earlier research. It is therefore contaminated for final candidate selection. B5 may report it for diagnostics, but no candidate may be promoted solely because of that historical result, its Sharpe, profit factor, or bootstrap interval.

The registered 54-candidate universe is a documented minimum, not necessarily the full number of experiments ever tried. Earlier unregistered experiments may increase the effective multiple-testing burden. Keep the frozen registry unchanged; every formula, parameter, market, timeframe, cost assumption, or execution change creates a new versioned trial.

## 2. Freeze before forward observation

Before the first prospective observation, persist:
- registry ID and SHA-256 of the exact registry file;
- source commit SHA for signal, indicator, sizing, and simulator code;
- candidate IDs, formula definitions, symbol and timeframe;
- fee and slippage assumptions, risk sizing, stop/target rules;
- candle source/provider and UTC candle-close convention;
- start timestamp and the exact baseline ID.

Do not tune thresholds, remove weak candidates, or change formulas during the observation window. Any change starts a new candidate version and a new forward clock.

## 3. Signal and execution convention

- Spot only; no leverage.
- Evaluate a signal only after its candle is fully closed.
- Earliest simulated entry is the next candle open.
- Apply fees on both sides and adverse slippage on entry and exit.
- Use gap-aware stop/target fills.
- If stop and target are both touched in one OHLC candle, assume stop first.
- Record rejected, skipped, and zero-signal observations; do not silently drop them.
- Do not use future candles, future volume, revised indicators, or same-candle close fills.
- Record provider, retrieval time, candle timestamp, and data-gap status. Never silently stitch providers inside a series.

## 4. Prospective observation design

Run two clearly separated cohorts:

### A. Existing six live Paper strategies
Observe the existing Paper accounts under the unchanged baseline `ashur-paper-30d-2026-11-25-v2`. Do not reset, reseed, or modify its ledger. Capture daily UTC snapshots and per-trade details independently.

### B. Forty-eight research-only candidates
Run candidates in an isolated shadow ledger. They must not share cash with live Paper accounts, change worker decisions, or submit orders. Use identical starting equity and the frozen risk/cost assumptions for comparability. Persist every candidate daily mark, signal, simulated order, fill, fee, stop/target event, and reason for no trade.

The two cohorts must never be merged into one P&L series. The 48 candidates remain disabled in the live worker.

## 5. Walk-forward cadence

- Keep the first prospective cohort locked for 30 consecutive calendar days.
- Publish a daily data-quality and operational report; do not publish daily winner rankings that invite tuning.
- At day 30, calculate net returns, drawdown, trade count, turnover, costs, signal frequency, regime distribution, and execution sensitivity.
- Continue a second untouched 30-day forward window for any candidate considered for promotion.
- If the market-data feed has a gap, missing mark, or stale price beyond the registered tolerance, mark the affected interval invalid; do not fill forward or fabricate a trade.
- If a code, formula, parameter, or cost change is required, version it and restart that candidate's forward clock.

Thirty days is a screening interval, not proof of durable profitability. Low-frequency candidates may need longer observation to accumulate a meaningful sample.

## 6. Risk and qualification gates

These are fail-closed operational gates, not claims of statistical significance:

1. All daily marks and trade records reconcile; no unexplained cash/equity differences.
2. Net P&L is calculated after actual modeled fees and slippage; no gross-return promotion.
3. No stale or missing mark is treated as a valid complete portfolio snapshot.
4. Use the proposed 8% hard-drawdown and 2% daily-loss thresholds only after they are explicitly reviewed and frozen for this experiment. They are currently design proposals, not approved production limits or active worker controls. A breach means stop new simulated entries and investigate, not reset the latch.
5. A candidate must show positive net expectancy in the forward sample and remain viable under at least 2x modeled execution costs. Report 3x stress as an additional sensitivity.
6. Report sample size and uncertainty. If trade count is too small for a meaningful conclusion, label INSUFFICIENT_EVIDENCE rather than PASS.
7. Correlated candidates are not independent trials. Use the complete registered universe and disclose the unknown historical trial count.
8. Passing this screen only permits another shadow observation period; it does not authorize real capital.

No single Sharpe, profit factor, win rate, or positive 30-day return can override a failed risk or data-quality gate.

## 7. Required daily record schema

Each candidate/day record must contain:
- registry_id, exact baseline_id (`ashur-paper-30d-2026-11-25-v2`), candidate_id, candidate_version, source_commit;
- symbol, timeframe, UTC date, data provider, candle count, gap count;
- starting equity, ending equity, net P&L, fees, slippage estimate;
- closed trades, wins, losses, exposure, turnover, max intraday drawdown;
- entry and exit signal timestamps, next-open simulated fill prices;
- stop/target and exit reason;
- mark freshness and reconciliation status;
- status: VALID, INVALID_DATA, INSUFFICIENT_EVIDENCE, or RISK_BREACH.

Retain raw trade rows and daily marks. Summary-only artifacts are insufficient for forensic reconciliation.

## 7.1. Automated daily-record validation

The isolated branch includes `prospective_record_validator.py` and deterministic tests. The validator checks:
- immutable registry/baseline/candidate/source identifiers and UTC timestamps;
- finite, non-negative financial and count fields;
- daily P&L reconciliation against ending minus starting equity;
- fresh marks, zero candle gaps, and reconciled records before a day can be labeled VALID;
- exactly one record for every expected candidate/UTC-day pair, with no missing days or duplicates.

Run the checks with:

```bash
cd trading-lab
python -m unittest -v test_prospective_record_validator.py
```

The validator does not collect market data, execute simulated trades, or persist records. It is a quality gate for a future capture runner, not a substitute for one.

## 7.3. Closed-candle market capture component

`prospective_market_capture.py` is the first isolated acquisition component. It:
- fetches public Binance spot candles with explicit provider identity (no silent provider stitching);
- rejects open, duplicate, unaligned, malformed, or gapped candles;
- persists raw candle payloads in a separate SQLite database pinned to registry and baseline IDs;
- uses append-only triggers, idempotent identical replays, conflict rejection, SHA-256 verification, and SQLite integrity audit.

Run its deterministic offline tests with:

```bash
cd trading-lab
python -m unittest -v test_prospective_market_capture.py
```

This is not yet the complete capture runner: candidate signal evaluation, next-open fill simulation, fee/slippage accounting, daily equity marks, scheduler, durable host placement, off-host backup, and restore drill remain outstanding. It must not start the 30-day clock.

## 7.2. Append-only independent shadow store

The branch also includes `prospective_shadow_store.py`, a standard-library SQLite store intended for a separate research database file. It is deliberately not the live Paper database.

Example initialization from `trading-lab`:

```python
from prospective_shadow_store import ProspectiveShadowStore

store = ProspectiveShadowStore(
    "../research-forward/ashur-prospective-shadow.sqlite3",
    registry_id="ASHUR-PROFIT-ENGINEERING-2026-12-01",
    baseline_id="ashur-paper-30d-2026-11-25-v2",
    cohort="research-only",
)
```

The store pins registry/baseline/cohort identity, uses SQLite WAL with FULL synchronous writes, records a SHA-256 digest for each canonical daily record, rejects duplicate candidate/day keys, and blocks application-level UPDATE/DELETE operations with SQLite triggers. Its audit checks expected candidate/day coverage and stored-record hashes.

This is a storage component only. It does not yet acquire candles, calculate signals, simulate fills, schedule daily collection, copy the existing Paper database, or provision independent off-host backup. The 30-day forward clock must not start until those operational pieces and a verified backup/restore drill exist.

## 8. Promotion decision

At the end of the first 30 days, classify each candidate:
- REJECT — negative net expectancy, risk breach, or execution-cost fragility;
- INSUFFICIENT_EVIDENCE — insufficient trades, missing data, or unstable estimates;
- CONTINUE_SHADOW — promising but not yet independently confirmed;
- ELIGIBLE_FOR_SECOND_WINDOW — all first-window gates pass; continue unchanged for another 30 days.

Only after two untouched prospective windows, complete reconciliation, independent risk review, and a separate human approval can a candidate be considered for any later deployment review. This protocol itself never grants live-trading authorization.

## 9. Baseline and deployment protections

- Do not change `ashur-paper-30d-2026-11-25-v2`.
- Do not reset or rewrite existing Paper history.
- Do not import this research harness into `live_shadow_worker.py`.
- Do not merge experimental branches or deploy to SillyDev as part of B8.
- Store forward records independently of ephemeral CI workspaces before treating the observation as durable.
