# B8 runner operations — 2026-12-02

## What is implemented

Research-only code on `profit-engineering/prospective-walk-forward`:

- `prospective_candidate_runner.py`: orchestration for all 48 registered candidates (6 hypotheses × 4 assets × 2 timeframes).
- `prospective_market_capture.py`: paginated Binance public candle backfill, closed-candle checks, immutable SQLite storage, hash verification, and read-only OHLCV retrieval.
- `prospective_paper_snapshot_adapter.py`: six-account ASHUR Paper snapshot reader. Opens the existing Paper DB in SQLite `mode=ro` and `query_only=ON`; it does not import or execute the worker.
- Separate stores for research candles, daily candidate records, simulated trades, and the six-account Paper snapshots.
- Tests cover deterministic 48-candidate replay, idempotent retries, immutable records, stale marks, baseline mismatch, and read-only Paper DB behavior.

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
