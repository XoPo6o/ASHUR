# B8 expert review and continuation memo — 2026-12-02

## Purpose

Resume the ASHUR B8 storage/research milestone without repeating work, losing branch-only implementation, touching the live Paper worker, or falsely claiming that independent backups or the 30-day experiment are running.

## Safety invariants — do not change

- Keep the existing Paper worker, ledger, live branch, and frozen baseline untouched.
- Frozen baseline: `ashur-paper-30d-2026-11-25-v2`.
- Paper/Shadow only. No exchange orders, leverage, production deployment, or baseline reset.
- Do not start the 30-day clock until persistent host storage, independent off-host backup, and an independently verified restore are all proven.
- No paid subscriptions, new payment methods, or new storage accounts. Cloudflare R2 was explicitly rejected because usage beyond the free allowance can be billed.
- Do not ask the user to run shell commands in the running-process Console. It is not an OS shell.
- No SillyDev API key has been supplied; no panel API call, server file read, backup, upload, or restore has been performed.

## Repository state at review

Repository: `XoPo6o/ASHUR`

### PR #29 — current storage-preflight line

- PR: https://github.com/XoPo6o/ASHUR/pull/29
- Branch: `profit-engineering/b8-storage-preflight`
- Base: `profit-engineering/prospective-walk-forward`
- Reviewed head: `5d38e6df7b05cedd12aeedb4afd1e1992bc5eca0`
- Reviewed base SHA: `8577f162bf688585e445d5cc6697b4580be66772`
- Draft, open, not merged.
- Latest check-run on this exact head: successful `prospective-runner-tests`, run https://github.com/XoPo6o/ASHUR/actions/runs/46898996116
- Contains SillyDev storage preflight, HTTPS endpoint validation, staged restore safety, CI path-filter correction, and runbook updates.
- Keep Draft; do not merge without explicit user approval.

### PR #28 — older B8 orchestrator line

- PR: https://github.com/XoPo6o/ASHUR/pull/28
- Branch: `profit-engineering/b8-orchestrator`
- Reviewed head: `1b1fe02f9c5b60236bc13feabc6ed6326e0aaff9`
- Reviewed base SHA: `8910a65a04806afcc043976a204ff8b7e60690ca`
- Draft, open, not merged.
- PR #28 base is 32 commits behind PR #29's reviewed base. Comparing PR #28 head against PR #29 base reports a diverged history (125 commits ahead, 32 behind). Do not merge PR #28 into PR #29 and do not close PR #28 until its unique code has been safely ported and verified.
- Its latest advertised 77/77 run (#169) tested SHA `088d595c8ac36c8c63072bcfa2d0caaea81cf1f0`, not the reviewed PR #28 head. The reviewed PR #28 head currently has no check-runs attached. Re-run CI after porting.
- Contains important unique B8 code absent from PR #29 base: `prospective_orchestrator.py`, `prospective_paper_observer.py`, their tests, and a dedicated CI workflow; also hardening changes to candidate, market-capture, shadow-store and trade-store modules.
- PR #28 has a different encrypted S3 backup implementation. Do not blindly overwrite PR #29's `prospective_backup.py`: the two branches contain different backup designs and interfaces.

## Expert review panel — code-based desk review

The following are review roles performed as separate analytical passes over the repository and current evidence; they are not external human approvals.

### 1. Quant Researcher / Strategy Validation

Positive:
- The research cohort is frozen at 48 candidates: 6 templates × 4 spot assets × 2 timeframes.
- Replay uses completed candles, a warm-up window, next-open execution assumptions, fees and slippage, and conservative intrabar stop/target handling.
- Current incomplete UTC day is excluded from daily records; current-day trade exits are deferred.
- A regression prevents same-candle retroactive re-entry after an intrabar exit.

Blocking:
- The orchestrator accepts `observation_start_utc` as a CLI argument on every run and validates only that it is UTC midnight. It does not persist and enforce one immutable observation-start timestamp in the store identity. A later invocation could supply an earlier start and backfill history into a run described as prospective.
- `source_commit` is checked for 40-character lowercase SHA syntax, not verified against the actual running source revision.
- No actual 48-candidate market-data capture/replay has been completed in the production-like environment. Synthetic CI fixtures prove code paths, not strategy edge or profitability.
- A 48-candidate run is research, not evidence that the live six Paper strategies are profitable. Report these separately.

Required next work:
1. Persist the first accepted observation start and research source commit in immutable store metadata/manifest.
2. On every subsequent run, refuse any changed start, cohort, candidate version, or source revision unless a new explicitly versioned experiment is created.
3. Add a regression proving a backdated start is rejected after the experiment has been initialized.
4. Keep strategy conclusions marked `INSUFFICIENT_EVIDENCE` until real closed-candle observations and out-of-sample evidence exist.

### 2. Senior Python / Data-Integrity Engineer

Positive:
- Research stores use SQLite, append-only triggers, row hashes, identity metadata, and pre-/post-replay integrity audits.
- Trade and daily-record persistence is designed to reject conflicting retries.
- Restore stages all four databases before publishing the directory, verifies hashes and SQLite integrity, and refuses an existing destination.

Blocking:
- `prospective_paper_observer.fetch_runtime_database()` reads the SQLite file through SillyDev `/files/contents`. The official API limits that endpoint to 4 MiB and explicitly requires a signed download URL for larger files. The observer will therefore stop working once the Paper DB exceeds 4 MiB.
- `audit_shadow_database()` reconciles trade counts and baseline identity, but does not independently reconcile financial balances, realized/unrealized P&L, fees, or trade-level amounts. It is not a complete financial-ledger audit.
- `PaperObserverStore` allows one snapshot per strategy per UTC date. A second capture on the same day with changed account state intentionally fails as a conflict. The scheduler must therefore capture once at a defined daily close, or the schema must be changed to retain multiple timestamped snapshots.

Required next work:
1. Change the database fetch to request `/files/download?file=...`, validate the returned `attributes.url`, then GET the one-time signed URL without forwarding the API bearer token. Keep the small status JSON on `/files/contents`.
2. Add mocked tests for signed URL response, binary SQLite payload, malformed/missing signed URL, and API failure.
3. Add a separate financial reconciliation design using immutable trade identifiers and exact fees/P&L fields; do not claim this exists until implemented and tested.
4. Document/enforce the intended once-per-day observer schedule.

### 3. Security Engineer / Backup Cryptography Reviewer

Positive:
- PR #28's backup path uses AES-256-GCM, binds object keys as authenticated data, derives a separate HMAC-SHA256 manifest key, verifies all four expected databases and their identities, and validates all objects before restore.
- PR #29 adds strict HTTPS endpoint validation before loading the S3 SDK and strengthens staged restore behavior.

Blocking:
- PR #28's `create_backup()` uploads four encrypted objects and then writes the manifest, but it does not read objects back or verify remote object metadata/content after upload. A successful SDK call is not an independent restore test.
- No remote retention/lifecycle policy is configured or verified. Unique backup IDs avoid accidental overwrite but do not prevent unbounded storage growth.
- No independent restore drill has occurred. Local fake-S3 tests do not prove a real provider's behavior.
- Encryption-key custody and recovery remain unresolved. Losing the key makes encrypted backups unusable; storing it beside the backup defeats disaster recovery.

Required next work:
1. Add remote read-back verification for each uploaded object (or an equivalent documented checksum/metadata check), and verify the manifest is retrievable only after all objects pass.
2. Add failure-injection tests for partial object upload, manifest upload failure, read-back mismatch, and retry/orphan behavior.
3. Define retention only after a genuinely no-cost, approved destination is identified; never silently enable paid storage.
4. Define a separate recovery-key custody procedure before any real upload.

### 4. SRE / Disaster-Recovery Auditor

Positive:
- The preflight checks an existing external-to-checkout path, permissions, free space, disposable SQLite online backup/restore, atomic rename, and cleanup.
- The runbook correctly states that one process run cannot prove persistence across restart/redeploy.
- Provider backups are not assumed to be independently restorable.

Blocking:
- No SillyDev data directory has been selected or verified by an authenticated panel read.
- No persistent-volume survival test has been completed.
- No independent off-host copy or restore drill exists.
- No schedule is enabled.

Required next work:
1. Once read-only panel access is actually available, inspect the server's file tree, disk allocation and existing data paths before choosing a B8 location. Do not guess paths.
2. Prove the chosen path is outside the Git deploy checkout and persists across a controlled restart only when explicitly safe to do so.
3. Complete an external upload, read-back, and restore into a separate empty directory; verify all four database identities, hashes, SQLite integrity and foreign keys.
4. Only then consider scheduling.

### 5. QA / CI Auditor

Positive:
- PR #29's exact reviewed head has a successful CI check.
- PR #28 added a separate regression suite and broad tests for replay, observer, stores and backup.
- PR #28's advertised 77/77 run is real but does not cover its current reviewed head SHA.

Blocking:
- PR #28's current head needs a fresh CI run.
- A green test suite with synthetic candles/FakeS3 is not a real exchange or off-host backup test.
- Branch divergence creates a high risk of dropping changes or validating the wrong code version.

Required next work:
1. Port PR #28's unique modules and store hardening onto a fresh branch based on the current target branch, preserving PR #29's preflight work.
2. Keep the encrypted backup implementation separate from the existing archive helper until their contracts are deliberately reconciled.
3. Add the signed-download regression and prospective-start immutability tests.
4. Run Python 3.12 compile and all B8 tests on the final integrated head; record the exact SHA and run URL.

## Overall verdict

**B8 implementation is partially prepared, not operationally complete.**

Code-level progress exists, but there is no verified persistent host path, no independent off-host backup, no remote read-back, no independent restore, and no scheduler. The 30-day B8 clock remains NOT STARTED. The existing Paper baseline and live worker remain untouched.

The highest-priority code blockers are:
1. Port the unique PR #28 orchestrator/observer/store work onto the current target branch without merging the divergent PR.
2. Lock the prospective observation start and source revision immutably.
3. Replace the observer's 4 MiB-limited database read with SillyDev's signed download flow.
4. Strengthen financial reconciliation and remote backup read-back tests.
5. Re-run CI on the exact integrated head.

## Exact continuation sequence

1. Re-read this memo and current PR/branch heads; do not rely on stale SHAs.
2. Compare PR #28 unique changes against the current target branch file by file.
3. Create a fresh integration branch from the current target branch, not from stale PR #28.
4. Port orchestrator, observer, store hardening, tests and workflow. Preserve PR #29's preflight and strict HTTPS/restore protections.
5. Resolve the two backup implementations explicitly; do not replace one with the other blindly.
6. Implement the immutable prospective-start/source-revision gate and signed-download database fetch with regression tests.
7. Run the complete B8 CI suite; inspect the exact head SHA and test run.
8. Keep all PRs Draft and unmerged. Do not deploy, schedule, upload, restore, or start the 30-day clock without the relevant gates and explicit approval.

## User-facing truth

When reporting progress, distinguish:
- implemented in code;
- passed automated tests;
- verified on the actual SillyDev server;
- uploaded to an independent external destination;
- restored and independently verified.

Never collapse these into one word such as "done".
