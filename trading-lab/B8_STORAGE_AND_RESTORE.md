# B8 independent storage and restore gate

This is an operational runbook, not an instruction to start the experiment. Do not schedule
B8 or start the 30-day clock until the storage and restore gates below are complete.

## Storage target

Use a **private Cloudflare R2 bucket in Standard storage**. The current official R2 free
allowance is 10 GB-month of Standard storage, 1 million Class A operations and 10 million
Class B operations per month; internet egress is free. Infrequent Access is not included in
the free tier. Usage above the allowance is billable, so this is a free-tier target, not a
hard spending cap. Check current limits before enabling automated backups:

- https://developers.cloudflare.com/r2/pricing/

Do not enable public bucket access. Do not add a lifecycle rule that deletes backups before
a successful restore drill and an agreed retention policy.

## Credentials

Create an R2 S3 API token scoped to this one bucket with object read/write permissions only.
Do not use an account-wide administrator token. Keep the encryption key in a password manager
and in the CI secret store; losing it makes encrypted backups unrecoverable.

Required environment variables / CI secrets:

- `R2_ENDPOINT_URL`: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`
- `R2_BUCKET`: private bucket name
- `R2_ACCESS_KEY_ID`: scoped R2 access key
- `R2_SECRET_ACCESS_KEY`: scoped R2 secret
- `ASHUR_BACKUP_ENCRYPTION_KEY`: base64-encoded 32-byte AES-256 key

Generate a new encryption key locally:

```bash
python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Never put the generated key, R2 credentials, database files, or backup manifests containing
private operational details into this public repository.

## Required database set

The backup utility refuses partial backup sets. Supply all four isolated databases:

- `market-capture`
- `prospective-shadow`
- `prospective-trades`
- `paper-observer`

The SQLite online-backup API is used to create a consistent snapshot. Every database is
integrity-checked, encrypted with AES-256-GCM, and uploaded as a unique immutable object.
The manifest is authenticated with HMAC-SHA256; every database has a SHA-256 digest.
The manifest is written last, so a partial upload is not considered a completed backup.

## Manual backup command

Run only after the four database paths exist on a persistent host and the bucket/credentials
have been verified. Replace the example paths with the actual private paths on that host:

```bash
python prospective_backup.py backup \
  --db market-capture=/secure/ashur/market-capture.sqlite3 \
  --db prospective-shadow=/secure/ashur/prospective-shadow.sqlite3 \
  --db prospective-trades=/secure/ashur/prospective-trades.sqlite3 \
  --db paper-observer=/secure/ashur/paper-observer.sqlite3
```

The command prints the manifest object key. Save that key with the backup inventory.

## Restore drill

Restore to a separate empty directory; never restore over the live Paper worker or its ledger:

```bash
python prospective_backup.py restore \
  --manifest-key "ashur-b8/<BACKUP_ID>/manifest.json" \
  --destination /secure/ashur-restore-drill
```

A restore is accepted only when manifest authentication, AES-GCM authentication, SHA-256
checks, and SQLite integrity checks all pass. Then compare row counts and metadata against
the source stores. Record the backup ID, restore time, and result in the operational audit.

## Current status

- Utility and offline round-trip tests: implemented in the B8 PR.
- R2 bucket and scoped credentials: not configured/verified by this code change.
- Persistent host volume: not selected/verified.
- Actual off-host upload: not run.
- Actual restore drill: not run.
- Daily scheduler: intentionally not enabled.

The 30-day prospective observation must remain **NOT STARTED** until all these gates pass.
