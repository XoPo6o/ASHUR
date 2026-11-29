# ASHUR Trading Repair — 2026-11-29

## Scope and safety
- Preserve the existing 30-day paper baseline: `ashur-paper-30d-2026-11-25-v2`.
- Keep all execution PAPER_ONLY; no exchange order placement and no real capital.
- Do not alter live strategy parameters until signal diagnostics and an independent out-of-sample comparison are reviewed.

## Verified live snapshot
Source: `wall-data.json`, generated 2026-11-29T12:20:23Z; source heartbeat 109 seconds.
- 6 isolated paper accounts, $1,000 starting equity each.
- 3 closed trades, all on BNB_15M_EMA_TREND.
- Net P&L -4.8857 USDT; fees 2.7308 USDT.
- 1 win / 2 losses; Profit Factor 0.1602.
- Other five strategies have zero closed trades.
- Worker reported 6/6 successful strategies, zero worker errors, all protections OK.
This snapshot is historical and must not be described as current runtime state without a fresh read.

## Repository/runtime mismatch
- `ashur-live-shadow` branch head at audit time: `c67034c23d3765b93580b376f3328eff7fcc3c74` (2026-11-26).
- Wall snapshot is updated on 2026-11-29 via the reporting/main branch.
- `ashur-live-shadow` has a separate six-strategy paper worker and a separate research branch/workflow lineage. The research output cannot be assumed to describe the exact deployed strategy implementation until commit/version parity is verified.
- The old in-repository SQLite/status files are not authoritative live state; persistent `ASHUR_DATA_DIR` is used by the daemon.

## Confirmed signal rules
- BNB 4h Keltner: close > EMA20 + 2 ATR, EMA50 > EMA200, ADX > 15.
- BNB 4h ADX trend: EMA50 > EMA200, ADX > 20, close > EMA50.
- BNB 1h Donchian: at least 2 of 3 prior-channel breakouts, close > EMA200, ADX > 25.
- SOL 4h Donchian: close > prior 55-bar high, close > EMA200, ATR percentile below rolling 80th percentile.
- BNB 15m EMA: close > EMA20, EMA20 > EMA50, ADX > 12.
- BNB daily Donchian: close > prior 55-day high and EMA200.
- Long-only, closed-candle signal evaluation.

## Repair change in this branch
Added `signal_diagnostics(row, strategy_id)`, which reports every entry gate, every exit trigger, and exact blockers. The existing `signals()` API delegates to this function, preserving decision semantics. The existing per-candle CHECK event now records blocker names and gate booleans. Added unit tests for all six strategy decision paths and unknown strategy rejection.
Added pull-request CI triggering so the regression suite can run before any merge/deployment.

## Next gates (not yet approved/deployed)
1. Pass Python compile and full offline regression suite.
2. Obtain fresh live DB diagnostics: per-strategy closed-candle counts, gate pass counts, blockers, news vetoes, cooldowns, protection readiness, and errors.
3. Run identical strategy candidates on separate paper ledgers and on held-out data with fees/slippage.
4. Only promote parameter/strategy changes after enough independent observations; preserve baseline unchanged.
5. Merge/deploy only after tests pass and verify deployed SHA + runtime heartbeat + Wall snapshot.

## Explicit limitations
This branch does not change the trading strategy, sizing, risk, or baseline. It improves observability only. It does not claim that increased trade frequency or profitability has been achieved.

## Exact-live-six research recovered from the existing research branch
A previously existing, successful research run on 2026-11-26 tested the exact six live signal formulas over 1,095 days. Signal parity matched the live worker for every candle in each dataset. This evidence was present on the separate `ashur-signal-observability` branch and had not been integrated into the live branch.

Held-out test results from that run:
| Strategy | Test trades | Net return | Profit Factor | Max DD | Entry signals last 30d | last 90d | last 180d |
|---|---:|---:|---:|---:|---:|---:|---:|
| BNB 4h Keltner ADX | 12 | +1.119% | 1.606 | 1.40% | 0 | 25 | 53 |
| BNB 4h ADX Trend | 18 | +0.765% | 1.347 | 1.92% | 0 | 115 | 230 |
| BNB 1h Donchian ADX25 | 25 | +0.521% | 1.073 | 3.26% | 1 | 25 | 69 |
| BNB 15m EMA Trend | 479 | -52.633% | 0.384 | 53.15% | 746 | 2,650 | 5,734 |
| SOL 4h Donchian Vol | 6 | +1.098% | 2.351 | 1.13% | 0 | 1 | 9 |
| BNB 1d Donchian55 | 2 | +0.366% | 1.733 | 0.68% | 0 | 2 | 6 |

Important interpretation:
- The 15m EMA strategy is the only strategy with frequent signals, but it is catastrophically negative in the held-out historical simulation. Its high signal count is not a reason to keep it enabled.
- The four-hour strategies have zero entry signals in the most recent 30-day historical window in that run; their inactivity in a four-day live sample is therefore unsurprising.
- The 1h Donchian strategy had only one signal in the most recent 30 days; the 4h SOL and daily Donchian variants are extremely sparse.
- The 4h Keltner and ADX strategies have modest positive held-out returns but low sample counts (12 and 18 test trades); they are research candidates, not proven profitable systems.
- These are historical results from data ending around 2026-11-26, not a current-market forecast. Signal counts are raw qualifying candle signals, not executed trade counts.
- The historical engine models next-bar-open execution, fees and slippage, ATR stops/targets and conservative stop-first OHLC fills. It does not model the live news veto or intrabar protection feed. The live research branch also explicitly tested signal formula parity and OHLCV continuity.

Artifact source: GitHub Actions run `45831892509`, job `139950511612`, workflow `live-six-research.yml` on branch `ashur-signal-observability`.
