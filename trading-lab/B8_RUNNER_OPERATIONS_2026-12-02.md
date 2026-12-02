# B8 runner operations — 2026-12-02

## What is implemented

Research-only code on `profit-engineering/prospective-walk-forward`:

- `prospective_candidate_runner.py`: orchestration for all 48 registered candidates (6 hypotheses × 4 assets × 2 timeframes).
- `prospective_market_capture.py`: paginated Binance public candle backfill, closed-candle checks, immutable SQLite storage, hash verification, and read-only OHLCV retrieval.
- `prospective_paper_snapshot_adapter.py`: six-account ASHUR Paper snapshot reader. Opens the existing Paper DB in SQLite `mode=ro` and `query_only=ON`; it does not import or execute the worker.
- Separate stores for research candles, daily candidate records, simulated trades, and the six-account Paper snapshots.
- Tests cover deterministic 48-candidate replay, idempotent retries, immutable records, stale marks, baseline mismatch, and read-only Paper DB behavior.

## SillyDev storage path preflight

A standard-library-only preflight is available as
`trading-lab/sillydev_storage_preflight.py`. It accepts only an existing absolute data
directory outside the project checkout. It refuses missing paths rather than creating an
unverified location, reports free/total disk, checks process permissions, and exercises
disposable SQLite create/integrity/online-backup/restore plus same-directory atomic rename.
All probe files are removed before exit.

The probe does not open or modify existing databases, inspect environment variables, contact
a network endpoint, or touch the Paper worker. A successful run proves only that the selected
path works for the current process. It cannot prove persistence across a restart/redeploy, and
it is not an off-host backup. Do not restart or redeploy the live Paper server to test
persistence. The actual server path and available disk remain unverified; do not guess them.

The CI suite tests valid external paths and cleanup, checkout-path rejection, missing-path
refusal, and free-space threshold enforcement. This preflight is not a start signal for the
48-candidate observation or the 30-day clock.

The restore path stages all four databases in a temporary directory, verifies every
SHA-256 digest and SQLite integrity/foreign-key check, and only then moves the complete
validated set into an empty destination. If a move fails, already moved files are rolled
back. A failed hash/integrity check therefore leaves no partial restored database set.

## Backup transport URL validation

The optional S3-compatible uploader validates its endpoint before creating or using the
SDK client. Only a well-formed HTTPS URL is accepted; embedded credentials, query strings,
fragments, malformed URLs, and invalid ports are rejected. This is a transport safety guard,
not proof of remote encryption, retention, account ownership, or successful restore. No
credentials or external upload are configured by this code change.

## Explicit evidence limits

The existing worker database contains account cash, open positions, closed trades, and the latest mark. It does **not** persist the complete OHLCV history used by each strategy, per-trade signal timestamps, or an intraday equity path.

Therefore the six-account adapter records the current balances and marks as `INSUFFICIENT_EVIDENCE`. It deliberately does not invent candle counts, signal timestamps, slippage attribution, or intraday drawdown. The adapter is useful for preserving snapshots, but it is not a substitute for a historical trade/candle audit and cannot qualify a strategy.

The 48-candidate runner and six-account snapshot adapter use separate SQLite databases and separate cohort IDs. Their P&L series must never be combined.

## Frozen manifest gate

The runner refuses to start unless `forward_manifest.json` has status `FROZEN`, the exact registry SHA-256, the expected registry/baseline IDs, a pinned source commit, UTC-midnight observation start, Binance provider, and both `live_worker_enabled=false` and `leverage=false`.

Create a draft manifest only after the durable storage and backup gates are approved:

```bash
cd trading-lab
python - <<'PY'
import hashlib, json
from pathlib import Path

registry = Path("research_registry.json").read_bytes()
manifest = {
    "status": "DRAFT",
    "registry_id": "ASHUR-PROFIT-ENGINEERING-2026-12-01",
    "baseline_id": "ashur-paper-30d-2026-11-25-v2",
    "registry_sha256": hashlib.sha256(registry).hexdigest(),
    "source_commit": "50473f8fc72a5a181c3518f9981f85a27ab431fd",
    "observation_start_utc": "2026-12-03T00:00:00Z",
    "provider": "binance-public",
    "live_worker_enabled": False,
    "leverage": False
}
Path("forward_manifest.json").write_text(
    json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
)
PY
```

This command intentionally creates a **DRAFT**. Do not change it to FROZEN until persistent storage, independent backup, restore drill, daily scheduling, and the existing-six cohort handling are verified. The proposed Dec 3 start is not authorized by this document.

## Candidate runner command (blocked until manifest is frozen)

```bash
cd trading-lab
python prospective_candidate_runner.py \
  --manifest /path/to/forward_manifest.json \
  --registry research_registry.json \
  --data-dir /path/to/persistent/ashur-forward-research
```

The data directory must be a persistent host volume, not a GitHub Actions workspace or ephemeral container filesystem. The runner replays the complete candle series from the frozen observation start and refuses gaps, mixed providers, changed immutable daily records, and a start time that has not yet arrived.

## Existing six Paper snapshot command

Use a read-only copy or read-only mounted path to the existing worker database. The adapter itself opens it with `mode=ro`; do not point it at a writable path on an untrusted host.

```bash
cd trading-lab
python prospective_paper_snapshot_adapter.py \
  --paper-db-path /path/to/ashur_shadow.db \
  --daily-store-path /path/to/persistent/ashur-six-paper-daily.sqlite3 \
  --source-commit 6131938cec5642e49809bc7c045195dc03e66a43
```

A snapshot is rejected if the baseline ID or account set differs, a mark is missing/stale, or the SQLite DB fails integrity checks. Repeating the exact same UTC snapshot is idempotent; a conflicting same-day snapshot fails closed.

## CI evidence

The runner and adapter suites are exercised by GitHub Actions on this research branch. Successful tests establish code behavior against deterministic fixtures; they do not prove the live host's persistence, market-data availability, off-host backup, restore, or scheduler.

## Remaining B8 blockers

1. Verify a persistent, free storage location on the actual runtime host.
2. Implement and test independent off-host backup plus restore; SQLite WAL alone is not a backup.
3. Add a daily UTC scheduler, missed-run detection, retry policy, and health alerts.
4. Decide and test how the six-account cohort gets raw candle/provenance capture without modifying the worker. Until then its snapshots remain `INSUFFICIENT_EVIDENCE`.
5. Freeze the manifest only after all above gates pass.
6. Run a controlled preflight and verify all 48 candidates × 8 market streams, six Paper snapshots, database integrity, and backup restore before starting the 30-day clock.

## Safety

- No live exchange orders; no leverage.
- No changes to `ashur-live-shadow`, `live_shadow_worker.py`, or the current Paper ledger.
- No deploy or scheduler activation from this research branch.
- No strategy promotion.
- 30-day prospective clock: **NOT STARTED**.


## Backup bundle and restore drill

`prospective_backup.py` creates a consistent SQLite backup of all four isolated B8 stores using SQLite's backup API, then records per-file SHA-256, SQLite integrity, and table row counts in a manifest. It never deletes or modifies the source DBs.

Once all four stores exist on the persistent host:

```bash
cd trading-lab
python prospective_backup.py create \
  --source-dir /path/to/persistent/ashur-forward-research \
  --backup-dir /path/to/persistent/ashur-backups
```

Verify by restoring into a new, empty directory:

```bash
python prospective_backup.py verify \
  --bundle /path/to/persistent/ashur-backups/ashur-b8-backup-YYYYMMDDTHHMMSSZ.zip \
  --restore-dir /path/to/restore-drill/ashur-b8
```

The remote uploader targets an **already-created** S3-compatible bucket, such as an existing Cloudflare R2 bucket. It does not create a bucket and it does not contain credentials:

```bash
export ASHUR_R2_BUCKET="your-existing-bucket"
export AWS_ENDPOINT_URL="https://YOUR_ACCOUNT_ID.r2.cloudflarestorage.com"
export AWS_ACCESS_KEY_ID="YOUR_R2_ACCESS_KEY_ID"
export AWS_SECRET_ACCESS_KEY="YOUR_R2_SECRET_ACCESS_KEY"
python prospective_backup.py upload \
  --bundle /path/to/persistent/ashur-backups/ashur-b8-backup-YYYYMMDDTHHMMSSZ.zip \
  --key "ashur-b8/YYYYMMDD/backup.zip"
```

Remote upload requires the optional `boto3` package and valid R2 credentials. No upload has been attempted and no bucket/credentials have been configured or verified. A successful local restore is necessary but not sufficient: the off-host object must also be downloaded to a clean directory and pass the same restore verification before the backup gate can be marked complete.


The uploader now requires an HTTPS endpoint and checks the uploaded object's remote SHA-256 metadata and content length with `head_object`. That verifies the remote object metadata, not the bytes after a download; the independent download-and-restore drill is still mandatory.


## SillyDev free-host storage and scheduling decision

The current SillyDev documentation supports using the server's own filesystem for the primary research databases: its bot-data guide states that files persist across restarts, crashes, and redeploys. The current Terms of Service (updated 30 November 2026) list 1 GB of disk for each free server, while explicitly warning that provider-held backups are not guaranteed to be complete or restorable.

- Persistence guide: https://sillydev.co.uk/guides/bot-data-json-sqlite-or-database
- Current terms: https://sillydev.co.uk/terms

Use a dedicated directory inside the server's persistent project filesystem, separate from the Git checkout's tracked files and separate from the live Paper DB. Verify the actual server root and available free disk before choosing the final absolute path. Do not put SQLite files in the repository or in an ephemeral CI workspace.

SillyDev's Schedules API supports cron-timed commands and backup tasks. Its cron fields use the panel's timezone, not necessarily UTC. Verify the account's panel timezone before creating a daily UTC-equivalent schedule. No schedule has been created or activated.

- Schedules API: https://sillydev.co.uk/docs/panel/schedules

Provider-managed backups are not the independent backup gate. Keep the B8 bundle upload to an existing off-host bucket and the clean download/restore drill as required steps.
