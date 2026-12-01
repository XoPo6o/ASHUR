# ASHUR Portfolio-Level Risk Guard — Design Proposal

Status: DESIGN ONLY. No worker behavior, thresholds, balances, or deployment are changed by this document.
Base: `ashur-live-shadow`; implementation must be a separate reviewed PR.

## 1. Why this is needed

The current worker keeps six isolated strategy accounts with 1,000 USDT starting cash each. Each account has its own 2% daily stop, but the worker has no cumulative portfolio high-watermark drawdown latch and no explicit cross-strategy/symbol exposure cap. Six independent account stops do not fully express one portfolio-level risk budget.

The portfolio guard must complement, not replace:
- strategy-grade eligibility;
- per-account sizing and daily loss controls;
- intrabar stop/target protection;
- stale/missing-market-data fail-safe behavior.

## 2. Portfolio equity definition

At each risk evaluation timestamp:

`portfolio_equity = SUM(account.cash) + SUM(open_position.net_liquidation_value)`

For each open position, net liquidation value must use the same conservative mark as the dashboard:
`qty × validated_mark × (1 - slippage) × (1 - exit_fee)`.

Entry fees are already deducted from account cash when a position opens. Do not subtract them a second time. Include realized net P&L through account cash and unrealized P&L through the net liquidation mark.

Never sum individual strategy return percentages or add independent backtest returns to approximate portfolio performance.

## 3. Persistent state

Use a dedicated SQLite table, for example `portfolio_risk_state`, with:
- schema/version;
- UTC trading date;
- daily-start equity;
- peak equity (high-watermark);
- current equity and last evaluation timestamp;
- daily-stop latch and reason;
- max-drawdown latch, trigger timestamp and reason;
- manual re-arm audit metadata.

State must survive process and host restarts. First initialization must receive two independently reconstructed values from the preserved PAPER history: (1) the experiment high-watermark from its baseline/history, and (2) the current UTC day's opening equity. On every later UTC date rollover, the caller must also provide that new day's opening equity reconstructed from persisted history; the guard must refuse the rollover update if it is absent. It must never silently substitute the current snapshot equity for a day-start value, because a delayed worker heartbeat could otherwise erase a loss accumulated since midnight. Never reset, rebase, or overwrite the 30-day experiment baseline as a side effect of risk-guard initialization.

Use a transaction around state updates and entry authorization. Unknown/corrupt state must fail closed for new entries.

## 4. Proposed limits — NOT ACTIVE

These are conservative starting proposals for paper-only calibration, not approved production parameters:

| Control | Proposed threshold | Action |
|---|---:|---|
| Aggregate daily loss | 2.0% of UTC day-start portfolio equity | Latch new entries off until next UTC day |
| Aggregate peak-to-trough drawdown | 8.0% from persisted portfolio high-watermark | Persistent hard latch; manual review/re-arm only |
| Aggregate open risk at stop | 1.5% of current portfolio equity | Block entries that would exceed cap |
| Same-symbol open risk | 0.75% of current portfolio equity | Block additional same-symbol exposure |
| Mark freshness | Every required symbol mark no older than 2 worker cycles | If stale/missing, block all new entries |

Thresholds must be configurable, versioned, reported in the dashboard and reviewed against the actual paper baseline before implementation is enabled. Do not loosen them to increase trade frequency.

## 5. Evaluation order and failure behavior

1. Refresh validated ticker marks for every distinct symbol needed by the six accounts before authorizing any new entry.
2. Compute conservative portfolio equity, day-start loss and high-watermark drawdown.
3. Update persistent risk state atomically.
4. Apply risk authorization together with strategy grade, signal, cooldown, news and intrabar-protection gates.
5. If any required mark, account, open position, or risk-state row is missing/stale/invalid, block new entries globally for that cycle.
6. Continue managing existing positions: stop, target, intrabar exits and normal strategy exits must remain active even while the entry circuit breaker is latched.
7. On the 8% hard drawdown latch, block all new entries persistently. A flatten-all action must be a separate explicit policy decision; do not silently alter exit behavior in the first implementation.
8. Daily latch may clear only at the next UTC day boundary after a fresh, complete portfolio valuation. Hard drawdown latch never auto-clears.
9. Manual re-arm must require an explicit operator action, record actor/time/reason and preserve the prior high-watermark and trigger history. Re-arm must not erase drawdown history.

## 6. Correlation and exposure

Do not assume six strategies are six independent risk sources. BTC, ETH, BNB and SOL can share broad crypto-market shocks.

For each open position calculate worst-case stop risk net of estimated entry/exit fees and slippage. Aggregate:
- total open risk across the portfolio;
- open risk by symbol;
- overlapping exposure by configurable correlation bucket.

Initial correlation buckets should be conservative and documented; do not rely on a rolling correlation estimate from a tiny sample. A later phase may use rolling 90-day return correlation with shrinkage and a minimum sample, but static conservative buckets are safer for the first paper implementation.

## 7. Required tests

- Equity aggregation includes cash and conservative net liquidation value exactly once.
- Entry fees are not double-counted.
- Daily-start equity persists across restart and rolls only at UTC day change.
- High-watermark drawdown persists across restart and never decreases on losses.
- Daily latch blocks new entries but does not suppress exits.
- Hard drawdown latch survives day change and restart.
- Missing/stale ticker mark blocks all new entries while valid existing-position exits still execute.
- Missing/corrupt risk state fails closed.
- Risk cap accounts for fees, slippage, stop gaps and all open positions.
- Concurrent/repeated worker cycles cannot exceed the exposure cap.
- Manual re-arm is audited and cannot silently reset the baseline or high-watermark.
- Legacy database migration is idempotent and preserves trades, balances, baseline ID and all prior state.

## 8.1. Read-only observer adapter (implemented, not deployed)

The isolated branch now includes `portfolio_risk_observer.py`. It opens a copied PAPER SQLite database with SQLite `mode=ro`, verifies the baseline ID, reconstructs accounts/positions/marks, and calls the pure snapshot calculator. It fails closed when any strategy mark for a symbol is missing or stale.

The adapter deliberately does not initialize or update `portfolio_risk_state`, does not infer daily-start equity or the experiment high-watermark from the current snapshot, and does not return entry authorization. It reports historical latches as `NOT_EVALUATED` until their baselines are independently reconstructed from preserved history. Its tests verify read-only behavior, baseline preservation, missing/stale mark handling, and refusal when the baseline ID is absent.

### Observer identity and integrity hardening — 2026-12-01
- The observer now requires the exact six frozen Paper strategy IDs and exact baseline ID; a partial or substituted portfolio cannot produce a seemingly complete snapshot.
- It runs SQLite `PRAGMA integrity_check` before reading risk data, rejects invalid UTC offsets, and validates mark-age limits before comparison.
- Portfolio calculations reject boolean numeric inputs, non-finite values, malformed account identities, invalid latch-state types, and post-entry risk overflow.
- Persistent latch state is validated on every update: canonical UTC date, finite positive equity fields, 0/1 latch flags, consistent hard-latch timestamp, monotonic update time, and unchanged persisted risk configuration. Corrupt or silently changed state fails closed.
- Reconstructed UTC day-start equity is included in the high-watermark. This prevents missed midnight snapshots from understating drawdown when the day starts above the previously observed peak.
- Conservative overlapping descriptive risk buckets report broad crypto-market, major-crypto, and alt-L1 concentration. They do not net exposures or authorize entries; bucket limits remain unapproved and unenforced.
- Correlation diagnostics reject boolean/non-numeric returns and thresholds, non-string strategy IDs, malformed risk inputs, and invalid bucket definitions. The B7 workflow now runs correlation tests on push as well as pull requests.
- Additional fail-closed checks: malformed mark rows are treated as missing/stale; future-dated persisted risk-state dates are rejected; entry-risk symbol must be a non-empty string.

Example against a copied database only:

```bash
python trading-lab/portfolio_risk_observer.py --db /path/to/copied/ashur_shadow.sqlite3
```

This is an isolated diagnostic tool. It is not imported by the worker and has not been run against the live server database. No observe-only seven-day period has started.

## 8. Rollout

1. Implement pure calculation helpers and schema migration on an isolated branch.
2. Add deterministic unit tests and SQLite restart/migration tests.
3. Run in observe-only mode against a copy/read-only view of PAPER state; report would-block decisions without changing entries.
4. Compare aggregate equity to the dashboard and independently reconcile with ledger rows.
5. Run a minimum 7-day observe-only period with zero unexplained discrepancies.
6. Enable enforcement only in a separate reviewed change after explicit approval; deploy only after CI and rollback plan pass.

No live orders, leverage, or real capital are permitted in any phase of this work.


### Entry-risk snapshot reconciliation — 2026-12-01

The second-pass review found that a caller-supplied snapshot could claim a low portfolio `open_risk` while reporting a larger or malformed per-symbol risk map. Since entry checks use both aggregate and symbol-level caps, trusting these fields independently could understate exposure. `evaluate_entry_risk` now validates every symbol and amount and requires the sum of per-symbol risk to reconcile to the aggregate before evaluating an entry. The isolated test fixture was corrected to represent a reconciled portfolio, and new regression tests reject inconsistent totals and boolean risk values in any symbol.

Latest workflow: [#46644334217](https://github.com/XoPo6o/ASHUR/actions/runs/46644334217) — Python 3.12 compile PASS, 47/47 tests PASS. This remains prototype code only; it is not wired into the Worker.
