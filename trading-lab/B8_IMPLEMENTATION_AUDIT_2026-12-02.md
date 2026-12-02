# B8 implementation audit — 2026-12-02

## Current decision

**B8 is not ready to start its 30-day prospective clock.** The existing branch contains tested building blocks, but not an end-to-end daily collection process or a verified durable backup/restore path. Do not schedule or launch the observation period yet.

Research remains isolated from `ashur-live-shadow`. No worker, live Paper ledger, baseline, or deployment was changed.

## B5 evidence consumed by this stage

Full registered historical diagnostic: GitHub Actions run [#46620254079](https://github.com/XoPo6o/ASHUR/actions/runs/46620254079), 2026-12-01.

- 54 registered strategies: 48 cross-asset hypotheses + six exact-live strategies.
- 218 synchronized daily mark-to-market observations, 2026-04-26 through 2026-11-30.
- CSCV/PBO: 11.43% across 35 partitions.
- 9/54 historical candidates positive; 45/54 negative.
- No candidate had a positive lower bound in the 95% moving-block bootstrap mean-return interval at 3-, 5-, and 10-day block lengths.
- Best historical result: `KELTNER_BREAKOUT_ADX_SOLUSDT_1h`, +7.13% net total return, annualized Sharpe 2.33, DSR 55.83% at the documented 54-trial minimum. Its bootstrap mean-return interval crosses zero at all tested block lengths.
- Historical holdout is contaminated for final selection. These figures are diagnostic only; no strategy is approved.

## B8 components already present

The `profit-engineering/prospective-walk-forward` branch contains:

- `prospective_candidate_engine.py`: deterministic replay for six hypotheses across four assets and 15m/1h.
- `prospective_market_capture.py`: closed-candle Binance public capture and append-only SQLite storage.
- `prospective_record_validator.py` and `prospective_record_adapter.py`.
- `prospective_shadow_store.py`: append-only daily record store.
- `prospective_trade_store.py`: append-only trade journal.
- Deterministic test suites for these components.

Latest branch head at audit: `8910a65a04806afcc043976a204ff8b7e60690ca`. The latest component test workflows at that head completed successfully on 2026-12-01.

## Blocking implementation gaps

1. **No end-to-end runner.** There is no process that captures candles, loads the accumulated series, runs all 48 candidates, adapts daily marks, writes trades and records, and safely retries a completed UTC day.
2. **No read API for captured candles.** `MarketCaptureStore` can append and audit but does not expose the full persisted OHLCV series required by `replay_daily`.
3. **No reliable gap recovery.** Current market capture fetches a bounded recent batch (default 350 candles); it does not paginate/backfill after a prolonged outage. A gap must remain invalid, never be silently stitched.
4. **Existing six-strategy cohort is not captured prospectively.** The B8 candidate engine covers the 48 experimental candidates only. A separate read-only daily snapshot/trade adapter is still required for the six unchanged Paper accounts, without modifying their baseline.
5. **No scheduler/monitor.** There is no daily UTC execution schedule, stale-run alert, retry policy, or missed-day reconciliation process.
6. **No verified durable host.** CI artifacts and ephemeral runner disks are not a persistent research ledger.
7. **No independent off-host backup/restore drill.** SQLite WAL/FULL and append-only triggers protect local writes; they do not provide an independent backup.
8. **No final freeze manifest.** Before the first observation, persist and verify the registry SHA-256, exact source commit, candidate version, provider, observation start, cost assumptions, and baseline ID.

## Required order of work

1. Implement the isolated orchestration runner and a deterministic retry/idempotency test suite.
2. Add read-only access to the persisted candle store and explicit pagination/backfill with gap detection.
3. Add a separate read-only adapter for the existing six Paper accounts; do not reset or rewrite `ashur-paper-30d-2026-11-25-v2`.
4. Add a frozen run manifest and fail-closed checks for registry/source/baseline identity.
5. Verify a persistent storage location and an independent no-cost off-host backup/restore drill.
6. Only after all gates pass, schedule daily UTC collection and start a new 30-day prospective clock. The existing Nov 25 baseline is not the new cohort and must remain untouched.

## Safety disposition

- Mode: PAPER/SHADOW research only.
- Live order execution: prohibited.
- Leverage: prohibited.
- Worker integration and deployment: not authorized by this stage.
- Candidate promotion: none.
- 30-day prospective clock: **NOT STARTED**.

Draft implementation PR: [#27](https://github.com/XoPo6o/ASHUR/pull/27).


## Progress update — 2026-12-02 13:29 UTC

The first implementation pass has now been committed on this research branch:

- `prospective_candidate_runner.py` orchestrates all 48 registered candidates across eight market streams.
- `prospective_market_capture.py` now paginates historical public candles and exposes hash-verified read-only OHLCV retrieval.
- The runner checks a frozen manifest, exact registry hash, baseline ID, pinned source commit, UTC-midnight start, provider, and PAPER/no-leverage flags. It refuses to run before the observation start.
- Daily candidate records are appended only after a complete UTC day; identical retries are idempotent and conflicting rewrites fail closed.
- `prospective_paper_snapshot_adapter.py` reads the six existing Paper accounts with SQLite `mode=ro` and `query_only=ON`, pins the existing baseline, verifies the exact six-account set and fresh marks, and writes to a separate database. It does not import or modify the worker.

### CI verification

The new combined runner suite passed on commit `0b8c2be86fd00a242cb8f19b6dfce7921c92b8a9`:

- 43 unit tests passed.
- Python compilation passed.
- Deterministic 48-candidate replay and idempotent retry passed.
- Read-only six-account adapter, stale-mark rejection, baseline mismatch, and no-live-DB-write tests passed.
- Existing market capture, record validation, candidate engine, record adapter, daily store, and trade store suites passed.

Workflow: [ASHUR prospective runner tests](https://github.com/XoPo6o/ASHUR/actions/runs/46891845883).

### Updated disposition

B8 orchestration is implemented and its deterministic tests pass, but the 30-day clock is **still NOT STARTED**.

The six-account adapter can preserve account snapshots, but the current worker database lacks raw OHLCV, exact signal timestamps, and intraday equity history. Those records are intentionally labeled `INSUFFICIENT_EVIDENCE`; no missing evidence is fabricated.

Still blocking a real prospective run:

1. A verified persistent host volume for all research databases.
2. Independent off-host backup and a successful restore drill.
3. Daily UTC scheduling, missed-run detection, retries, and alerts.
4. A non-invasive plan for retaining raw candles/provenance for the six live Paper strategies; the current read-only snapshots alone cannot qualify them.
5. Final manifest freeze and preflight after the infrastructure gates pass.

Operational instructions and copy-paste commands are in [B8_RUNNER_OPERATIONS_2026-12-02.md](B8_RUNNER_OPERATIONS_2026-12-02.md).

No changes were made to `ashur-live-shadow`, the worker, the existing Paper ledger, or the SillyDev deployment.


## Progress update — backup/restore implementation

A standard-library backup module has been added:

- `prospective_backup.py` snapshots each SQLite database through SQLite's backup API, so committed WAL content is included consistently.
- Every bundle contains a manifest with file sizes, SHA-256 digests, SQLite integrity results, and table row counts.
- Restore verification checks archive paths, the complete four-database set, hashes, SQLite integrity, and foreign-key integrity.
- Optional S3-compatible upload supports an existing Cloudflare R2 bucket, requires HTTPS, and verifies the remote object's SHA-256 metadata and content length after upload. It does not create buckets or store credentials.

The expanded runner CI suite passed on `5afe67ed5f4c3adb20bfb2249ce4aa1b2b311ad4`: **47 tests passed**, including backup/restore round-trip, source immutability, missing-store rejection, corrupt-payload rejection, and mocked remote-object verification. [Workflow run](https://github.com/XoPo6o/ASHUR/actions/runs/46892837036).

This closes the backup/restore code and deterministic-test gap, **not** the real infrastructure gate. No persistent host volume has been verified, no R2 bucket or credentials have been configured, and no real off-host upload/download/restore has been performed.


## Final verification for this work session — 2026-12-02

The runner now also refuses to report a passing preflight when no complete UTC-day records exist. The CLI exits non-zero for missing daily coverage, not only for broken SQLite/hash checks.

Latest combined runner workflow passed on commit `34e8062fb5ab1e64407cf375ead5266e09dec939`: **48 tests passed** in 3.55 seconds, including the new incomplete-first-day rejection test. [Workflow run](https://github.com/XoPo6o/ASHUR/actions/runs/46893279398).

The research PR remains open and draft. The live branch head remains unchanged at `6131938cec5642e49809bc7c045195dc03e66a43`.


## Hosting research — free-tier persistence and scheduler

Official Silly Development documentation was checked on 2026-12-02:

- Its bot-data guide says SQLite/JSON files on the server filesystem persist across restarts, crashes, and redeploys: https://sillydev.co.uk/guides/bot-data-json-sqlite-or-database
- Its current Terms of Service (updated 2026-11-30) state that each free server has 1 GB disk, but provider backups are not guaranteed to be complete or restorable: https://sillydev.co.uk/terms
- Its Schedules API supports cron-timed console commands and backup tasks; cron fields are evaluated in the panel's timezone: https://sillydev.co.uk/docs/panel/schedules

Updated storage plan: use a directory on the SillyDev server filesystem as the primary persistent B8 store, after verifying the actual server path and available disk. Do not treat provider-managed backups as the independent backup. The off-host R2/S3-compatible backup and clean restore remain mandatory. A daily schedule can be created through the panel after verifying its timezone and API permission; no schedule has been created or activated.

This removes the need to provision a separate paid persistent-volume service. It does not prove the current ASHUR server's path, free disk headroom, schedule timezone, or backup credentials.
