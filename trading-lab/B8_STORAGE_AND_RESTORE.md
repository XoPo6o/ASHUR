# B8 independent storage and restore gate

This is an operational runbook, not an instruction to start the experiment. Do not schedule
B8 or start the 30-day clock until the storage and restore gates below are complete.

## Storage decision

**Cloudflare R2 is rejected for ASHUR. Do not create a bucket, API token, billing
configuration, payment method, or subscription.** Its free allowance is usage-based rather
than a hard spending cap; overages can be billed. This conflicts with the project's
no-new-paid-services constraint.

No alternative external storage provider is approved or configured. Do not substitute
another cloud service or ask the user to create a new account as part of this stage.

## Current safe operating mode

- The backup utility may be exercised locally against disposable test databases.
- Local backup files are not an independent off-host backup.
- Do not treat an ephemeral CI artifact or a copy on the same host as disaster recovery.
- Do not enable a scheduler or begin the 30-day prospective observation while independent
  backup and verified restore remain unresolved.
- Preserve the existing PAPER baseline and all live Paper history unchanged.

## Required database set

The backup utility refuses partial backup sets. It expects all four isolated databases:

- `market-capture`
- `prospective-shadow`
- `prospective-trades`
- `paper-observer`

The SQLite online-backup API creates consistent snapshots. Every database is integrity
checked, encrypted with AES-256-GCM, and assigned a SHA-256 digest. The manifest is
authenticated with HMAC-SHA256 and written last, so a partial backup set is not considered
complete.

## Local backup / restore validation

Use disposable database copies only. Never restore over the live Paper worker or its ledger.
The offline tests cover encryption/authentication, manifest validation, SQLite snapshot
integrity, refusal to overwrite any existing restore destination, and atomic publication:
all four restored databases are staged first and exposed together by one directory rename.
Database files and directory entries are fsynced around publication for crash durability.
A failed staging/publish must leave no partial destination behind.

The utility's S3-compatible transport is dormant until a genuinely no-cost, already-approved
destination exists. Do not add credentials or enable network upload as part of this stage.

Before every replay, the orchestrator performs a read-only preflight audit of all three
existing research stores: market-capture hashes/SQLite integrity, simulated-trade hashes/
SQLite integrity, and prospective-shadow SQLite integrity. If any pre-existing store is
damaged, the run stops before appending new daily records or simulated trades. This avoids
discovering historical corruption only after immutable results have already been written.

## Transport security guard — 2026-12-02

The dormant S3-compatible client validates its endpoint before importing or invoking the
SDK: HTTPS is mandatory; malformed URLs, embedded username/password, query strings and
fragments are rejected. This prevents backup credentials from being sent to a plaintext HTTP
endpoint or accidentally embedded in a URL. The endpoint validator is covered by dedicated
regression tests, including a check that an HTTP endpoint is refused before the SDK is loaded.
This is a code-level guard only: it does not configure a destination, prove provider-side
encryption/retention, or authorize network upload.

## Readiness status

- Backup utility and offline round-trip tests: implemented.
- Cloudflare R2: explicitly rejected; no bucket, credentials, payment method, or subscription.
- Other external destination: not approved or configured.
- Persistent host volume: not selected/verified.
- Actual off-host upload: not run.
- Independent restore drill: not run.
- Daily scheduler: intentionally not enabled.
- 30-day prospective observation: **NOT STARTED**.

Trade-journal validation is fail-closed: timestamps must be UTC and chronological, metrics
must be finite, and zero-fee simulations remain valid. Regression tests cover these cases.

Before replay, the orchestrator now audits all existing research stores. Market-capture audit
checks SQLite integrity, pinned metadata, row hashes, OHLCV semantics, timeframe alignment,
closed-candle status, and continuity. The prospective-shadow audit verifies SQLite integrity,
store identity, each record hash, record schema, and row identity. The simulated-trade audit
verifies SQLite integrity, store identity, each trade hash, schema, UTC chronology, and finite
metrics. Any failure stops replay before new immutable records are appended.

The read-only Paper observer rejects boolean/non-finite financial values and invalid trade
counts in the live status payload. Its separate observer database audit verifies metadata,
row hashes, and payload identities. Metadata identity rows are protected by immutable
triggers in the capture, trade, and observer stores.
The orchestrator repeats the semantic audit after replay and refuses a successful result if
any of the three research stores has become invalid during the run. Candidate replay also
prevents a same-candle retroactive re-entry: if a position exits on an intrabar stop/target,
the engine cannot reuse that candle's already-passed open for a new entry.

These are hard release gates, not paperwork. Keep B8 in isolated research-only mode until
an independent backup/restore path is available without violating the no-new-paid-services
constraint.


## Additional replay and backup integrity checks — 2026-12-01

- Backup preflight now validates the identity of each database, not merely SQLite integrity and table presence. It checks the exact B8 registry and frozen baseline; the shadow store must also carry the exact cohort `B8-PROSPECTIVE-48-RESEARCH-ONLY` and schema version 1.
- A detailed review found and corrected a cohort-label mismatch that would have rejected the real orchestrator shadow database at backup time. Regression coverage now verifies both a valid frozen cohort and rejection of a substituted cohort.
- The trade journal now follows the same completed-UTC-day boundary as daily records. Trades whose exit timestamp falls on the current incomplete UTC day are not persisted yet; they are replayed and journaled after that day closes. Naive or non-UTC exit timestamps fail closed.
- Candidate replay uses explicit pandas timedelta units to avoid a NumPy deprecation warning.
- Restore now repeats the exact database-identity check after decrypting each object, before any restore destination is created. This rejects a valid but mislabelled SQLite file even if its encrypted object and authenticated manifest are internally consistent. A regression test re-signs a deliberately substituted object and verifies restore fails before publishing anything.

- Latest B8 Actions run #46644466761: Python 3.12 compile PASS, 73/73 tests PASS; no candidate-engine timedelta deprecation warnings.


## SillyDev host-path preflight

The branch includes `sillydev_storage_preflight.py`. Run it from the ASHUR server console only
after creating/choosing an existing dedicated B8 directory outside the Git checkout. The
script refuses to create a missing directory and refuses a path inside the checkout. It
reports filesystem capacity and tests disposable SQLite create/integrity/online-backup/restore
plus same-directory atomic rename. Its temporary files are removed on exit.

Example only — replace both paths with the actual paths shown by the SillyDev server file
manager/console; do not copy guessed paths:

```bash
python trading-lab/sillydev_storage_preflight.py \
  --data-dir "/absolute/path/to/dedicated/ashur-b8-data" \
  --project-root "/absolute/path/to/ASHUR"
```

A successful result proves only that this process can use the selected path now. It does not
prove the path survives restart/redeploy, and it does not prove an off-host backup. Do not
restart or redeploy the live Paper server merely to test persistence. The host's documented
persistence behavior is supporting evidence; actual account path and available capacity must
still be observed before use.

## Existing GitHub account as a possible off-host target — not approved

The existing ASHUR repository is public. GitHub Release assets are therefore public downloads,
even if an uploaded archive is encrypted. GitHub documents a maximum of 2 GiB per asset and no
aggregate release-size or bandwidth limit. This makes a release asset technically possible,
but it exposes ciphertext and backup metadata (asset names, timestamps, sizes and release
notes) publicly. It is not enabled. Do not upload backups until the user explicitly approves
public encrypted backup storage and an independent copy of the decryption key is retained
outside both SillyDev and GitHub.

GitHub Actions artifacts are not a durable substitute: the current GitHub Free allowance is
500 MB shared with Packages, and public-repository artifacts have a maximum retention of
90 days. Do not use Actions artifacts as the only disaster-recovery copy.

References:
- https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
- https://docs.github.com/en/actions/reference/limits
- https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-a-repository/managing-github-actions-settings-for-a-repository
