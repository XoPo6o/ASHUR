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

Financial audit scope note: this is a reconciliation of the server-generated report snapshot and the closed-trade rows printed by the report workflow. The raw SQLite database has not yet been independently materialized and re-queried outside that workflow. Therefore, the aggregate snapshot reconciles, but full ledger-level forensic sign-off remains pending.

## Runtime health and operational findings
- Latest report: server running, PAPER_ONLY, worker heartbeat 29 seconds old, SQLite integrity check `ok`, all six strategy workers successful, zero worker errors, zero degraded intrabar protections.
- News collector, last 24h: 75 runs, 21,467 fetched, 832 inserted, 2 feed errors (BTC/USDT HTTP 429). There were 15 tracked news veto outcomes; sample is too small for strategy conclusions.
- At the latest report there were no open paper positions.
- The 30-day baseline remains unchanged.

## Risk-engine implementation review
Read-only inspection of the deployed worker source confirms:
- Per-strategy starting paper cash: 1,000 USDT.
- Nominal risk budget: 0.5% of current account cash per trade.
- Stop distance: 3 × ATR; target: 4 × stop distance (nominal 4R).
- Maximum position notional: 95% of available cash.
- Entry and exit fee assumptions: 0.10% each side; slippage: 0.05% each side.
- Position sizing includes both-side fees and slippage in the estimated stop loss.
- Daily loss cutoff: 2% of the strategy account's 1,000 USDT starting cash, with open-position liquidation P&L included in the running check.
- New entries require a recent successful closed-1m-candle protection probe. If existing-position intrabar history cannot be reconstructed, the paper worker flattens at the current validated mark and blocks a new entry for that cycle.

Assessment: the basic sizing and execution safeguards are present. They reduce modeled risk but do not prevent losses from a strategy with negative expectancy, and a 3 ATR stop is not a guaranteed maximum loss during gaps or feed outages. No cumulative portfolio max-drawdown kill switch or explicit correlated-symbol exposure cap was found in the worker. The per-account daily stop is not a substitute for a cumulative portfolio circuit breaker. Add these as a separately tested risk-control task before any live-capital consideration. The current guard PR addresses strategy qualification, not changes to risk parameters. Do not tune risk upward to compensate for low trade frequency.

## Confirmed strategy findings — exact six-strategy replay (2026-11-30)
A separate GitHub Actions run reproduced the six strategies currently configured in the live worker. It completed successfully on the isolated branch. Source artifact: workflow run 46395560934, artifact 15368265218.

Method:
- 1,095 days of OHLCV, 2023-12-01 through 2026-11-30 (timeframe-specific final candle).
- Chronological 60% train / 20% validation / 20% untouched test.
- 10,000 USDT independent starting equity per strategy.
- 0.10% fee per side and 0.05% slippage per side.
- Closed-candle signals, execution at the next candle open.
- Signal parity checked row-by-row against the live signal implementation for all 6,569 / 26,279 / 105,120 candles per strategy.
- 2x and 3x execution-cost stress tests; six independent flat-start 60-day windows.

| Live strategy | Test return | PF | Test trades | Max DD | Positive 60d windows | Return at 3x costs |
|---|---:|---:|---:|---:|---:|---:|
| BNB 4h Keltner + ADX | +1.506% | 2.024 | 11 | 1.40% | 1/6 | +0.370% |
| BNB 4h ADX trend | +1.117% | 1.599 | 17 | 1.92% | 1/6 | -0.411% |
| BNB 1h Donchian + ADX25 | +1.026% | 1.153 | 24 | 3.26% | 1/6 | -2.427% |
| BNB 15m EMA trend | -52.332% | 0.381 | 477 | 52.33% | 0/6 | -77.062% |
| SOL 4h Donchian + volatility | +1.098% | 2.351 | 6 | 1.13% | 3/6 | +0.563% |
| BNB 1d Donchian55 | +0.366% | 1.733 | 2 | 0.68% | 1/6 | +0.268% |

Additional diagnostics:
- BNB 4h Keltner: train +3.396% (34 trades), validation +0.726% (8), test +1.506% (11). Median rolling 60d return -0.102%; only 1/6 positive windows. No entry signals in the most recent 30 days.
- BNB 4h ADX: train +2.891% (83), validation -0.923% (17), test +1.117% (17). Median rolling 60d return -0.201%; only 1/6 positive windows. No entry signals in the most recent 30 days.
- BNB 1h Donchian: train -3.538% (86), validation -3.388% (25), test +1.026% (24). Median rolling 60d return -1.366%; only 1/6 positive windows. Test result turns negative at 2x modeled costs; 3x cost return -2.427%. One raw entry signal in the most recent 30 days.
- BNB 15m EMA: train -80.813%, validation -44.108%, test -52.332%. All six rolling 60d windows are negative (median -17.431%). Recent 30d has 768 raw entry-condition candles, demonstrating that its activity is not a lack-of-signals problem; the signal/exit/fee economics are bad.
- SOL 4h Donchian: train +2.227%, validation -1.142%, test +1.098%. 3/6 rolling windows positive, but median rolling return is only +0.045%, there are only 6 test trades and no raw entry signals in the most recent 30 days. It is the most interesting research candidate, not a deployable edge.
- BNB 1d Donchian55: only 2 test trades and 1/6 positive rolling windows. The positive test result is statistically weak and has no recent 30d entry signal.

Decision:
- No strategy passes a robust promotion gate today. A positive aggregate held-out return alone is insufficient when validation, rolling windows, cost stress or trade count fail.
- BNB_15M_EMA_TREND and BNB_1H_DONCHIAN_ADX25 remain disqualified from new entries.
- BNB_4H_KELTNER_ADX, BNB_4H_ADX_TREND, SOL_4H_DONCHIAN_VOL and BNB_1D_DONCHIAN55 may remain in isolated PAPER research only. They are not approved for live capital.
- Do not simply loosen filters to manufacture more trades. The 15m EMA already produces hundreds of raw entry-condition candles per month and loses heavily after costs.

Research limitations:
- Historical candles are from the Binance public data mirror; the live worker prefers Bybit and falls back to Binance. Venue/source differences remain.
- The simulation does not model live news vetoes, minute-feed outages, or live intrabar protection gates.
- When stop and target are both touched within one strategy-timeframe candle, replay assumes stop first.
- Rolling 60-day windows are independent flat-start tests, not one continuously compounded portfolio.
- Small held-out trade counts make PF and return estimates unstable. Further walk-forward and forward PAPER evidence are mandatory.

## Parameter-grid research cross-check
A separate v4.1 experiment screened 480 Keltner/ADX parameter combinations across BTC, ETH, SOL and BNB on 1h/4h data. Selection was based only on chronological validation data, with a minimum of 12 validation trades, positive validation return and PF > 1. Only 5/480 combinations passed:
- BNB 4h Keltner, EMA 50/100, ADX 15, channel 1.5 ATR: validation +2.458%, PF 2.056, 12 trades; held-out test +1.461%, PF 1.754, 15 trades.
- BNB 4h Keltner, EMA 50/100, ADX 12, channel 1.5 ATR: validation +2.490%, PF 2.085, 12 trades; held-out test +1.400%, PF 1.702, 15 trades.
- ETH 1h Keltner candidate barely cleared validation (+0.004%, PF 1.001, 24 trades); held-out test +0.878%, PF 1.149, 22 trades.
- Two BTC 1h candidates passed validation but failed held-out test (-0.658% and -1.345%, PF 0.910 and 0.835).

Interpretation: the BNB 4h Keltner family is the only repeatable-looking survivor in that small grid, but the two parameter sets are near-neighbours rather than independent evidence. The exact-live-six replay then found only 1/6 positive rolling 60-day windows and zero raw entry signals in the latest 30 days. Keep it in isolated PAPER research; do not promote it yet.

## BNB 15m EMA loss decomposition
Source: 477 held-out trades in the exact-live-six research artifact, 10,000 USDT research starting equity.

| Exit reason | Trades | Net P&L | Recorded fees | Winning trades |
|---|---:|---:|---:|---:|
| Signal exit | 375 | -4,725.22 | 2,761.85 | 49 |
| Stop | 76 | -2,758.01 | 598.43 | 0 |
| Target | 25 | +2,284.35 | 194.68 | 25 |
| Entry-bar stop | 1 | -34.33 | 3.85 | 0 |
| Total | 477 | -5,233.20 | 3,558.81 | 74 |

- Total recorded fees equal about 68% of the final net loss. Fees are already included in net P&L and must not be deducted again.
- Adding fees back to net P&L leaves approximately -1,674.39 USDT before fees but still after modeled slippage. Thus fee drag is severe, but it is not the sole cause: the underlying trade selection/exit logic is also negative.
- Entry-regime P&L was negative in every regime: BULL -2,558.83 USDT; BEAR -2,059.66 USDT; MIXED -614.71 USDT. A simple bull-only regime gate is not supported by this held-out sample.
- Most exits were signal exits (375), with only 49 winners; stop exits were all losing trades. Targets were profitable but too infrequent to offset signal and stop losses.
- Conclusion: do not merely raise ADX or add a single EMA200 regime filter. The present 15m rule needs a different entry/exit hypothesis and a validation-only research cycle before any further decision.

## Live signal diagnostics (latest available snapshot)
Source: 194 `CHECK` events from the successful paper-statistics job log on 2026-11-30. This is a recent event sample, not a complete 30-day census.

| Strategy | CHECK events | `entry=True` events in log | Most common observed blockers |
|---|---:|---:|---|
| BNB 15m EMA | 134 | 49 | close above EMA20 (24), EMA20 above EMA50 (5), ADX above 12 (3) |
| BNB 1h Donchian | 33 | 0 | Donchian votes >=2 (18), ADX >25 (17), close above EMA200 (10) |
| SOL 4h Donchian | 9 | 0 | close above Donchian55 (5), close above EMA200 (5) |
| BNB 4h ADX | 8 | 0 | EMA50 above EMA200 (5), ADX above 20 (5), close above EMA50 (3) |
| BNB 4h Keltner | 8 | 0 | close above Keltner (5), EMA50 above EMA200 (5) |
| BNB 1d Donchian55 | 2 | 0 | close above Donchian55 (1), close above EMA200 (1) |

Interpretation:
- The 15m EMA strategy was not inactive: 49 of 134 sampled CHECK rows had `entry=True` before qualification enforcement. Its negative OOS economics, not a lack of entry signals, is the dominant issue.
- BNB 1h Donchian has multiple simultaneous gates failing in the sampled period. The research run also found only one raw entry-condition candle in the most recent 30 days.
- The 4h/1d strategies have very low recent signal frequency. The exact historical replay found zero raw entry-condition candles in the most recent 30 days for both BNB 4h systems, SOL 4h Donchian and BNB 1d Donchian55.
- Do not loosen gates solely to increase trade count. First test whether any individual gate adds measurable out-of-sample expectancy after costs, with all other conditions held constant.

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
1. Preserve the 30-day baseline and finish a read-only reconciliation against a fresh live runtime capture.
2. Analyze live CHECK diagnostics and entry blockers per strategy, separating raw signals from eligible entries, news vetoes, risk vetoes, and actual fills.
3. Investigate the 15m EMA failure by decomposing entry quality, exit timing, stop/target interaction, turnover and fee drag; do not optimize on the untouched test period.
4. Research replacement candidates on train/validation only, with parameter stability, regime splits, walk-forward tests, 2x/3x costs, and untouched OOS confirmation.
5. Only after a candidate clears those gates, create a separate candidate paper ledger and compare it against the unchanged baseline for at least 30 days.

## Research methodology correction — rolling-window scope
A code review of the new 48-combination candidate screen found that the shared rolling-window helper originally evaluated the most recent 360 calendar days, not exclusively the held-out test split. With a chronological 60/20/20 split over roughly three years, part of that 360-day window overlaps training/validation. Those windows must not be described or used as OOS robustness evidence.

Correction committed on the isolated branch:
- `rolling_60d_tests` now accepts the held-out test start index and includes only complete 60-day windows wholly contained inside the test split.
- Both the exact-live-six research path and the new cross-asset candidate screen pass the chronological test boundary.
- For a ~219-day test split this yields at most three complete 60-day windows, rather than six mixed-scope windows.
- Existing previously reported 6-window robustness counts are historical diagnostics only and must be re-run under the corrected scope before promotion decisions.
- The already-running candidate workflow was checked out before this correction and therefore uses the earlier helper. Its train/validation/test split metrics remain separately inspectable, but its rolling-window field is not valid OOS-only evidence. A corrected workflow run is required.

No live worker, paper ledger, deployed service, or 30-day baseline was changed.


## Corrected exact-live-six rerun — 2026-11-30 11:05Z

Source: GitHub Actions run `46405565556`, artifact `15372640347`, generated from PR head `9294bfde2b2e8a4e2c4815437a657fb816019454`. The corrected helper now restricts rolling windows to the chronological held-out 20% test segment. This supersedes the earlier six-window counts in this report.

| Strategy | Train return / trades | Validation return / trades | Test return / trades | Test PF | Test max DD | 2x cost | 3x cost | Positive 60d windows |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BNB 4h Keltner + ADX | +3.396% / 34 | +0.726% / 8 | +1.506% / 11 | 2.024 | 1.40% | +0.892% | +0.370% | 1/3 |
| BNB 4h ADX trend | +2.891% / 83 | -0.923% / 17 | +1.117% / 17 | 1.599 | 1.92% | +0.292% | -0.411% | 1/3 |
| BNB 1h Donchian + ADX25 | -3.710% / 86 | -3.015% / 24 | +1.026% / 24 | 1.153 | 3.26% | -0.666% | -2.427% | 1/3 |
| BNB 15m EMA trend | -80.860% / 1,475 | -43.991% / 458 | -52.332% / 477 | 0.381 | 52.33% | -68.950% | -77.062% | 0/3 |
| SOL 4h Donchian + volatility | +2.227% / 28 | -1.142% / 5 | +1.098% / 6 | 2.351 | 1.13% | +0.812% | +0.563% | 2/3 |
| BNB 1d Donchian55 | +0.148% / 5 | +0.909% / 3 | +0.366% / 2 | 1.733 | 0.68% | +0.315% | +0.268% | 1/3 |

Rolling windows are exactly three complete 60-day periods inside the test split (2026-06-03 to 2026-11-30; daily candles have adjacent boundary dates):
- BNB 4h Keltner: 0 trades / 0.000%, then 6 / +2.069%, then 1 / -0.204%.
- BNB 4h ADX: 2 / -0.280%, then 10 / +1.757%, then 1 / -0.500%.
- BNB 1h Donchian: 6 / -1.598%, then 8 / +2.924%, then 3 / -1.134%.
- BNB 15m EMA: 122 / -20.501%, 152 / -15.135%, 126 / -22.000%.
- SOL 4h Donchian: 1 / +0.090%, 4 / +0.967%, 0 / 0.000%.
- BNB 1d Donchian55: 0 / 0.000%, 1 / +1.235%, 0 / 0.000%.

Signal frequency (entry-condition bars / rising edges):
- BNB 4h Keltner: 0/0 last 30d; 25/7 last 90d; 45/10 last 180d.
- BNB 4h ADX: 0/0; 99/7; 211/14.
- BNB 1h Donchian: 1/1; 25/20; 63/46.
- BNB 15m EMA: 768/91; 2,635/311; 5,767/676.
- SOL 4h Donchian: 0/0; 1/1; 9/6.
- BNB 1d Donchian55: 0/0; 2/2; 5/3.

Interpretation:
- The corrected rolling-window scope leaves only three complete 60-day windows, not six. Do not quote prior 1/6 or 3/6 counts as corrected OOS evidence.
- BNB 15m EMA remains conclusively rejected: all three test-contained windows lose heavily and test PF is 0.381.
- BNB 4h Keltner is the least-bad existing live candidate, but only 11 test trades, 8 validation trades, one positive 60d window, and no entry-condition bars in the latest 30 days. It is not qualified.
- SOL 4h has only six test trades and negative validation; 2/3 windows are positive but this is too sparse to qualify.
- BNB 4h ADX fails validation; BNB 1h Donchian fails validation and turns negative under 2x/3x costs; BNB 1d has only two test trades.
- No current strategy is promoted. Continue forward PAPER/SHADOW only with frozen rules and require adequate trade sample/regime coverage.

Run status: exact-live-six historical research and artifact upload passed. This is reproducibility evidence for the corrected script, not independent prospective profitability evidence.

## Exact-live-six reproducibility confirmation — run #101

- Workflow run: [#101](https://github.com/XoPo6o/ASHUR/actions/runs/46406939249), completed successfully on 2026-11-30.
- Artifact: `ashur-live-six-historical-research` (SHA-256: `b0770496f00b3096732607b93cbf8bd3435888606001918260546a0d8d4be9c5`).
- Compared against the prior successful exact-live-six artifact from run #99: all six strategies' train, validation, test return, test trade count, test PF, test MDD, 2x/3x cost-stress returns, and rolling-window counts are identical.
- Rolling-window denominator is confirmed as **3 held-out 60-day windows per strategy**, not 6. No corrected metric changed in this rerun.
- This is a reproducibility confirmation only. It does not create new independent evidence, repair the selection bias of the historical test split, or qualify any strategy for promotion.

## Exact-live-six rerun #105 — final split stability check

- Workflow run [#105](https://github.com/XoPo6o/ASHUR/actions/runs/46408040775) completed successfully on the updated PR head.
- All six strategies' validation and held-out test returns, trade counts, PF, drawdown, 2x/3x cost-stress returns, and rolling-window results match runs #99/#101.
- One immaterial training-only difference appeared for BNB 15m EMA: train return moved from -80.860% to -80.873% because the 15m history start boundary advanced by one candle (11:15 to 11:30 UTC). Validation (-43.991%) and test (-52.332%, 477 trades) are unchanged. This is a data-window boundary effect, not a change in the strategy result.
- Therefore the six-strategy validation/test conclusions are reproducible. This still does not qualify any strategy; all historical test results remain retrospective screening evidence.
