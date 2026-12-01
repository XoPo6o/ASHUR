# ASHUR Profit Engineering — end-of-day closeout
Date: 2026-12-01
Repository: XoPo6o/ASHUR
Mode: PAPER / SHADOW only

## Decision
Today's implementation and research work is closed for the day. This document is a consolidated handoff and release boundary, not approval to merge, deploy, enable a scheduler, promote a strategy, or start the prospective 30-day clock.

## What is complete in code / research
- B1 financial forensics: PR #22 implements SQLite integrity and six-account cash/equity/P&L/fee reconciliation. The latest recorded audit reported zero duplicate closed-trade groups, orphan trades, and malformed rows. This is not a fresh live-server audit.
- B2 qualification guard: PR #20, 35/35 regression tests recorded.
- B3 execution model: PR #24, execution tests 13/13 and combined parser/execution tests 19/19. Calibration against approved live L2 and account-specific fee/slippage data remains open.
- B4 startup watchdog: PR #23, 7/7 tests. It classifies startup state; it does not automatically restart the worker.
- B5 statistical validation: PR #25; registered 54-candidate historical diagnostic completed. 9/54 positive historical net returns; no tested 95% moving-block bootstrap mean-return interval had a positive lower bound. Historical holdout has already been inspected and is contaminated for final selection. No candidate is approved.
- B6 ASHUR vs Freqtrade ("Федя"): PR #26 implements six strategy classes and candle-level signal parity checks. This is signal parity, not matched P&L validation.
- B7 portfolio risk: PR #21 prototype, 47/47 tests recorded. Historical high-watermark reconstruction, stop-gap calibration, thresholds, worker-level authorization/concurrency validation, and observe-only runtime validation remain open.
- B8 prospective walk-forward: PRs #27 and #28. Protocol, validator, isolated market capture, deterministic candidate replay, append-only research stores, read-only Paper observer, encrypted four-database backup/restore utility and hardening are implemented. Latest B8 run #46644715139 is reported successful for the B8 orchestrator test workflow; expanded suite run #46644466761 recorded Python 3.12 compile PASS and 73/73 tests PASS.

## Research findings — do not promote
- The registered 54-candidate historical screen is diagnostic only. PBO/DSR/bootstrap outputs do not establish profitability.
- Exact-live BNB 15m EMA has severe negative historical results and should not be defended on the basis of frequent signals.
- Low-frequency 4h/daily strategies have small samples; positive historical returns are not sufficient evidence.
- Cross-asset SOL 1h Keltner is a research candidate only; insufficient consistency/sample evidence.
- No strategy, parameter change, or risk threshold is approved for the worker.
- The six existing Paper strategies and the 48 research candidates must remain separate cohorts and separate P&L ledgers.

## Hard release blockers
1. Confirm the actual persistent data-volume behavior and mount path on the existing SillyDev server; no current repository evidence proves durable storage across restart.
2. Identify an already-approved, genuinely no-cost independent off-host backup destination. Cloudflare R2 is rejected; do not create a bucket, credentials, payment method, paid service, or subscription.
3. Execute a real off-host backup and an independent restore drill using disposable/test data. Never restore over the live Paper ledger.
4. Only after storage/restore readiness, enable and verify the daily scheduler.
5. Complete B7/B3 outstanding validation and independent B9/B10 review.
6. Before any worker deployment, verify exact tested commit, deploy workflow, server commit parity, PAPER_ONLY mode, heartbeat, six strategy identities, database integrity, and Wall snapshot.

## Frozen invariants
- Preserve baseline `ashur-paper-30d-2026-11-25-v2`; do not reset, rewrite, or merge its history.
- No exchange orders, real capital, leverage, or live strategy promotion.
- Keep B5/B8 research code isolated from `live_shadow_worker.py`.
- Keep the six live Paper strategies and 48 research candidates in separate ledgers.
- Do not start the prospective 30-day clock from CI, ephemeral storage, or a same-host-only backup.

## Next work session — ordered checklist
1. Re-read open PRs #20–#28, their base/head relationships, latest checks, and mergeability; do not bulk-merge the chain.
2. Close B3 execution-calibration and B7 risk-observer gaps using existing approved data and the current server only; do not invent thresholds.
3. Verify SillyDev persistent-volume configuration and prove restart persistence without touching the trading ledger.
4. Resolve independent backup/restore using only an already-approved no-cost destination; if none exists, keep B8 blocked and report the exact limitation.
5. Run integration/regression checks on the intended combined research branch.
6. Obtain independent review and decide explicitly which isolated research PRs can merge. Keep worker deployment separate.
7. Only after all operational gates pass, schedule the prospective observation and record its exact UTC start time. Until then status remains NOT STARTED.

## End-of-day status
- Research implementation: substantial code complete; staged PRs remain unmerged.
- B8 offline validation: 73/73 PASS on recorded run #46644466761.
- Current live server state: not freshly verified in this closeout.
- Worker deployment: not performed by this closeout.
- Prospective 30-day test: NOT STARTED.
- Release decision: BLOCKED on persistent storage, independent no-cost backup/restore, remaining B3/B7 checks, and independent review.

This closeout intentionally stops today's scope. No further changes should be made to the worker, baseline, or strategy configuration as part of this work session.
