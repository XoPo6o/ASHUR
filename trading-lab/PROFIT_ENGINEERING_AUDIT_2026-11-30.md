# ASHUR Profit Engineering — Phase 1 audit
Date: 2026-11-30
Scope: read-only audit of the deployed Paper/Shadow runtime and source branch, followed by an isolated, non-deployed qualification-guard candidate.

## Safety and baseline
- Runtime mode: PAPER_ONLY.
- Experiment baseline: `ashur-paper-30d-2026-11-25-v2`.
- Starting capital: 1,000 USDT per strategy, six isolated accounts; 6,000 USDT total.
- No real exchange orders or leverage.
- The deployed branch and persistent server state were not modified by this candidate. This branch is not deployed.

## Verified financial snapshot
Source: successful GitHub Actions paper report, generated 2026-11-30T09:28:29Z (16:28:29 Vietnam time); worker status timestamp 09:27:59Z (29 seconds old).

| Item | Value |
|---|---:|
| Aggregate starting equity | 6,000.0000 USDT |
| Aggregate equity | 5,990.2028 USDT |
| Aggregate Net P&L | -9.7972 USDT |
| Closed trades | 5 |
| Open positions | 0 |
| Fees recorded | 4.1027 USDT |
| Strategy accounts | 6 |
| Worker errors | 0 |
| Intrabar protection degraded | 0 |

All five closed trades belonged to BNB_15M_EMA_TREND:
1. +0.93201161 USDT; fees 0.63261751.
2. -0.97756786 USDT; fees 0.78115005.
3. -4.84018609 USDT; fees 1.31708089.
4. -3.15023433 USDT; fees 0.75417354.
5. -1.76125429 USDT; fees 0.61771772.

Reconciliation:
- Sum of the five recorded trade P&Ls = -9.79723096 USDT.
- Sum of recorded trade fees = 4.10273972 USDT.
- The P&L is already net of entry/exit fees and modeled slippage. Fees are a separate disclosure field and must NOT be subtracted a second time.
- 5,990.2028 USDT aggregate equity = 6,000 USDT starting equity + rounded aggregate net P&L.
- The earlier morning snapshot had four closed trades and one open position; its realized P&L (-8.0360) plus unrealized P&L (-1.0890) reconciles to -9.1250. The later fifth close explains the updated total. A prior conversational figure of 5,991.964 USDT omitted the open-position mark-to-liquidation loss and should not be reused.

## Runtime health and operational findings
- Latest report: server running, PAPER_ONLY, worker heartbeat 29 seconds old, SQLite integrity check `ok`, all six strategy workers successful, zero worker errors, zero degraded intrabar protections.
- News collector, last 24h: 75 runs, 21,467 fetched, 832 inserted, 2 feed errors (BTC/USDT HTTP 429). There were 15 tracked news veto outcomes; sample is too small for strategy conclusions.
- At the latest report there were no open paper positions.
- The 30-day baseline remains unchanged.

## Confirmed strategy findings
- BNB_15M_EMA_TREND is labelled `REJECTED_HISTORICAL_SCREEN` in the live strategy configuration, yet the entry path did not enforce the grade before calling `open_position`. This allowed the rejected strategy to continue opening paper positions.
- BNB_1H_DONCHIAN_ADX25 is labelled `NO_EDGE_IN_HELD_OUT_TEST`; its grade was likewise descriptive metadata, not an entry permission.
- The other strategies are marked promising/experimental but remain low-sample candidates.
- Existing research artifacts report for BNB 15m EMA a held-out result of -52.633%, PF 0.384, 479 test trades and 53.15% max drawdown. These historical results are not a forecast, but they support keeping this strategy out of any promotion path.
- BNB 4h Keltner and BNB 4h ADX had positive but small held-out samples (12 and 18 trades). They remain research candidates, not proven edges.
- Faster 15m candidate screens were generally negative after costs. SOL 1h Keltner was a notable candidate (+6.943% test return, PF 2.942, 24 trades), but rolling-window consistency was weak and it is not approved for deployment.

## Phase 1 candidate change
This branch adds a fail-closed strategy entry qualification helper:
- Only `PAPER_VALIDATION`, `PROMISING_LOW_SAMPLE`, and `EXPERIMENTAL_LOW_SAMPLE` grades may open new paper positions.
- `REJECTED_HISTORICAL_SCREEN`, `NO_EDGE_IN_HELD_OUT_TEST`, missing, and unknown grades are blocked from new entries.
- Existing positions continue through the normal stop, target, intrabar-protection and strategy-exit handling.
- A diagnostic blocker `STRATEGY_GRADE_NOT_ENTRY_ELIGIBLE` is recorded.
- Offline unit and integration regression tests were added, along with a pull-request test workflow.

## Deployment decision
NOT DEPLOYED. The existing 30-day baseline and deployed runtime remain untouched pending CI results and independent review. This candidate is an isolated safety/qualification correction, not a claim of profitability.

## Next work
1. Run the new offline regression suite and inspect its CI result.
2. Reconcile the full database ledger, account snapshots and fee fields from a fresh runtime capture.
3. Finish signal-gate frequency and blocker analysis for all six strategies.
4. Reproduce the historical research with identical fees/slippage and explicit train/validation/test windows.
5. Build a separate candidate paper ledger for qualified strategies; do not overwrite the original 30-day baseline.
