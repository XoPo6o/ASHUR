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

## Cross-asset faster-candidate screen recovered from the existing research branch
A second successful research run on 2026-11-26 tested 48 candidate/market/timeframe combinations across BNB, BTC, ETH, SOL on 15m and 1h. It used the same next-open execution, fee/slippage and ATR risk assumptions, chronological 60/20/20 split, cost stress tests, rolling 60-day windows and regime attribution. None of these candidates is enabled in the live worker.

Key held-out test observations:
- Most 15m candidates were strongly negative across all four assets; examples include BNB 15m EMA20 reclaim -24.322% (PF 0.358), BNB 15m triple momentum -51.990% (PF 0.312), BTC 15m triple momentum -63.664% (PF 0.204), ETH 15m triple momentum -53.243% (PF 0.304), SOL 15m triple momentum -46.140% (PF 0.343).
- The standout was SOL/USDT 1h Keltner breakout + ADX: +6.943% test return, PF 2.942, 24 test trades, 1.59% max drawdown; 0 raw entry signals in the last 30 days, 58 in the last 90 days, 172 in the last 180 days, and only 2 positive 60-day rolling windows.
- SOL/USDT 1h Donchian20 + ADX + volume: +2.658%, PF 1.359, 34 test trades, 2.54% max drawdown; 1 signal in the last 30 days.
- BNB/USDT 1h Keltner: +0.316%, PF 1.039, 38 trades; not compelling after costs.
- BTC 1h EMA pullback RSI40: +0.517%, PF 1.173, 13 trades; too small a sample and no recent signals.
Interpretation: SOL 1h Keltner is a research candidate for an isolated forward paper account, not an approved replacement. Its sample and rolling-window consistency are insufficient to promote. Faster 15m variants do not solve the trade-frequency problem without incurring severe historical losses.

Artifact source: GitHub Actions run `45831883455`, job `139950478554`, workflow `fast-candidate-research.yml` on branch `ashur-signal-observability`.

## Runtime audit finding: repeated NEWS_VETO event spam
The 2026-11-26 read-only SillyDev runtime audit found 59 NEWS_VETO rows in 24h, all from one repeated headline and one strategy. The veto itself was active as intended, but the worker re-logged the same headline on every five-minute poll while the same signal remained eligible. This inflated the event ledger and made event counts misleading; it did not create 59 independent veto decisions.
The repair branch now deduplicates NEWS_VETO records by strategy + closed candle + headline ID. The news veto still blocks the entry on every relevant cycle; only duplicate event writes are suppressed. A regression test covers repeated and distinct headlines.

## Post-deploy verification
Added a read-only SillyDev runtime audit triggered only after a successful `ASHUR checks and Silly Development deploy` workflow. It verifies deployed commit parity, server state, PAPER_ONLY mode, unchanged 30-day baseline, worker/protection health, SQLite integrity, check cadence, trade ledger consistency, news-veto outcomes, and reports per-strategy signal-diagnostic coverage. It performs GET/read operations only; it does not restart or mutate the server.


---

## Profit Engineering 2.0 — verified status update (2026-12-01)

This section supersedes earlier interim research status where the same stages have since completed. It does not authorize merging, deployment, strategy promotion, or a new PAPER baseline.

### Stage ledger

| Stage | Scope | Current evidence | Status |
|---|---|---|---|
| B1 | Financial forensics | PR #22: SQLite integrity and six-account cash/equity/P&L/fee reconciliation; duplicate closed-trade groups, orphan trades and malformed rows all zero in the latest recorded audit | DONE — Draft, not deployed |
| B2 | Qualification Guard | PR #20: fail-closed qualification gate; 35/35 regression tests | IMPLEMENTED — Draft, not deployed |
| B3 | Execution model | PR #24: strict input validation; execution model 13/13 and combined L2/parser + execution suite 19/19 tests passed | IMPLEMENTED — live L2 capture and calibration against approved execution data remain open |
| B4 | Startup watchdog | PR #23: startup-state classifier and 7/7 tests; no automatic restart | IMPLEMENTED — Draft, not deployed |
| B5 | Statistical validation | PR #25: full registered 54-candidate report completed successfully in Actions run #141 | DONE — diagnostic only; Draft |
| B6 | ASHUR vs «Федя» parity | PR #26: six Freqtrade strategy classes load; candle-level entry/exit parity 3/3 tests | DONE — signal parity only; no matched P&L claim |
| B7 | Portfolio risk guard | PR #21: strict numeric/state validation, high-watermark rollover correction, exact-six read-only observer, overlapping bucket diagnostics and total/per-symbol risk reconciliation; 47/47 tests passed | PROTOTYPE — actual historical high-watermark reconstruction, calibrated stop-gap buffer, bucket thresholds and worker-level concurrency/authorization tests remain open |
| B8 | Prospective walk-forward | PR #27 protocol + PR #28 orchestrator/observer/backup; expanded B8 CI run #46644466761 passed 73/73 tests after backup identity, restore identity and replay timing safeguards | CODE HARDENED — not operationally ready; persistent volume, independent free backup destination, real restore drill and scheduler remain blocked |
| B9–B10 | Final independent review / release qualification | No external independent approvals or release authorization recorded | NOT STARTED |

### B5 full 54-candidate historical diagnostic

Source: Actions run #141, artifact `b5_statistical_validation.json`; period 2026-04-26 through 2026-11-30, 218 synchronized daily observations.

- CSCV/PBO: 11.43% across 35 partitions.
- 9 of 54 candidates had positive historical net total return; 45 were negative.
- No candidate's 95% moving-block bootstrap mean-return confidence interval had a positive lower bound at all tested block lengths (3, 5 and 10 days).
- Highest historical result: `KELTNER_BREAKOUT_ADX_SOLUSDT_1h`, +7.13% net total return, annualized Sharpe 2.33, DSR 55.83% under the 54-trial assumption. Its bootstrap confidence intervals still cross zero.
- The historical holdout is contaminated for final selection. PBO and DSR remain diagnostics, not profitability probabilities or approval criteria.
- All 15m cross-asset candidates were negative in this sample.
- Exact-live BNB 15m EMA test result: 477 trades, -51.83% net return, PF 0.387, max drawdown 52.28%. This is a severe historical risk finding, not a live-worker result or a parameter-change authorization.

### B7/B3 verification update — 2026-12-01

- B7 PR #21 now rejects boolean/malformed numeric inputs, malformed account identities, corrupted persistent latch flags, changed risk configuration, out-of-order state timestamps and non-canonical dates.
- Reconstructed UTC day-start equity now raises the high-watermark if it is higher than the last observed peak, preventing understated drawdown after a missed midnight snapshot.
- The read-only B7 observer requires the exact six frozen strategy IDs and exact baseline, checks SQLite integrity and refuses partial account sets.
- Added overlapping broad-crypto / major-crypto / alt-L1 concentration diagnostics. These are descriptive only; bucket limits and enforcement are not approved.
- B7 workflow run #46644334217 passed 47/47 tests on Python 3.12.
- B3 PR #24 now rejects boolean numeric parameters and invalid timestamp/retCode types in the execution model and L2 parser. Execution suite passed 13/13; combined parser + execution suite passed 19/19.
- B3 remains uncalibrated: the prior GitHub-hosted public L2 request returned HTTP 403; no live snapshots or account-specific fee/slippage observations exist. Running capture on the existing PAPER host requires separate command/deployment approval.

### B8 hardening and operational boundary

- Fixed the malformed literal-newline import in the orchestrator tests; compilation and 23/23 B8 tests passed.
- The read-only Paper observer rejects orphan SQLite trade rows whose strategy ID is not in the exact six-account status payload; a dedicated regression test is included.
- Backup restore now stages all four databases and publishes them with one atomic directory rename, fsyncs database files and directory entries, and refuses existing destinations. Failure-injection and durability tests cover these guarantees.
- The isolated simulated-trade journal validates UTC timestamp chronology and finite numeric metrics, rejects booleans/non-finite values, and correctly permits zero-fee test models. CI now explicitly compiles and runs this test suite.
- The orchestrator now audits the existing market-capture, simulated-trade and prospective-shadow stores before replay begins; corrupt pre-existing storage fails closed before any new immutable results are appended. Three regression tests cover each preflight failure.
- Expanded B8 semantic integrity audits: market candles are checked for hashes, identity, OHLCV validity, closed status and continuity; shadow records and simulated trades are checked for hashes, schema and row identity; Paper observer snapshots/trades are checked for hashes and identities. Paper financial fields reject booleans/non-finite values and invalid trade counts. Metadata rows are immutable.
- Candidate replay now blocks a retroactive same-open re-entry after an intrabar exit; a deterministic regression test proves the second trade cannot be fabricated. Replay performs semantic storage audits both before and after writes.
- Latest B8 Actions run #84 passed 34/34 tests on Python 3.12; companion orchestrator workflow #83 also passed. New expanded regression run is pending verification. PR #28 remains Draft.
- Cloudflare R2 is rejected. No bucket, credentials, payment method, or subscription is to be created.
- No persistent host volume is evidenced by the current repository configuration; this does not prove the provider has no persistent storage.
- No already-approved independent no-cost backup destination, actual off-host upload, restore drill, or scheduler is available/verified.
- Therefore the 30-day prospective observation remains **NOT STARTED**. Do not start it from an ephemeral GitHub Actions workspace or a non-independent local copy.

### Global release boundary

- All Profit Engineering PRs remain Draft; none of these research/prototype changes are merged into the deployed worker.
- Deployed Paper worker remains unchanged; the recorded server commit is `6131938`.
- Existing baseline `ashur-paper-30d-2026-11-25-v2` remains unchanged.
- No exchange orders, leverage, real capital, baseline reset, balance mutation, or strategy promotion.
- The next valid work is to finish the B8 regression review and B7/B3 blockers, obtain actual independent reviews, and satisfy persistent-storage plus no-cost independent backup/restore gates. Only then may the untouched prospective observation be considered.


### B8 detailed code review — 2026-12-01

A deeper review after the expanded CI pass identified two correctness gaps that unit tests had not previously covered:

1. The backup identity validator used a generic shadow-cohort label instead of the orchestrator's frozen `B8-PROSPECTIVE-48-RESEARCH-ONLY` identifier. That would have rejected the actual prospective shadow database at backup time. The validator and backup fixtures now use the exact frozen cohort; a negative test rejects a substituted cohort.
2. The orchestrator excluded the current incomplete UTC day from daily records but still appended trades closed during that day to the immutable trade journal. The journal now persists only trades with a completed UTC exit day. Same-day exits are replayed and appended after the day closes; naive/non-UTC timestamps fail closed. Two regression tests cover this boundary.

The candidate engine's pandas Timedelta construction was also made explicit to remove a NumPy deprecation warning. Actions run #46643651346 on commit `ace51f0fd841ea708ac297175ab0b009a8915d09` passed Python 3.12 compilation and 72/72 tests with no candidate-engine timedelta deprecation warnings. Two newer follow-up commits (cohort-negative test and documentation) still need final CI verification.

The B8 code review is not an operational signoff: persistent host storage, an approved no-cost independent backup destination, real off-host restore, and scheduling remain unresolved. B9 independent review and B10 release qualification have not started.


### B8 restore-side identity verification — 2026-12-01

The restore path now repeats the full database identity check after decryption and SQLite integrity validation, before staging any output. This prevents a correctly encrypted, checksum-consistent, HMAC-authenticated manifest from restoring a valid SQLite file under the wrong B8 database role. A regression test substitutes a different valid B8 database, updates the digest and manifest authentication, and confirms restore rejects it without publishing a destination.

Latest code verification: [Actions run #46644466761](https://github.com/XoPo6o/ASHUR/actions/runs/46644466761) — Python 3.12 compile PASS, 73/73 tests PASS, no candidate-engine timedelta deprecation warnings. PR #28 remains Draft and unmerged.


### B7 second-pass entry-risk integrity check — 2026-12-01

The portfolio entry gate previously trusted aggregate open risk and the per-symbol map independently. A malformed/inconsistent snapshot could understate aggregate risk and incorrectly pass an entry. It now validates every per-symbol risk value and requires the sum to reconcile to total open risk. Regression tests reject mismatched totals and boolean values even in a symbol other than the proposed entry's symbol. Latest B7 run [#46644334217](https://github.com/XoPo6o/ASHUR/actions/runs/46644334217): 47/47 tests PASS. No worker integration or deployment.
