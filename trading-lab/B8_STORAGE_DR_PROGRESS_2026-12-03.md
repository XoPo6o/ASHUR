# B8.1 Storage & Disaster Recovery — progress report (2026-12-03)

## Scope and safety

This work is isolated in `profit-engineering/b8-storage-dr`, stacked on B8 integration PR #30. It does not modify `ashur-live-shadow`, the live Paper Worker, ledger, or the `ashur-paper-30d-2026-11-25-v2` baseline. No deploy, restart, schedule, database write, remote backup upload, or restore was performed.

## Live SillyDev read-only audit

Source: GitHub Actions run #9, exact audit commit `5fca0373d860971c0285e8dbc4679ee0573f44cc`.

- Server: `ASHUR-PAPER-TRADING`, identifier `fa52962a`, UUID `fa52962a-6b4e-4b44-bb26-847c56f5afc1`.
- Plan: Free; `is_paid=false`.
- Disk quota: 1024 MiB.
- Disk use at audit: 180,733,055 bytes (~172.3 MiB); approximate free capacity: ~851.7 MiB.
- Memory quota: 256 MiB; usage at audit: 96,194,560 bytes (~91.7 MiB).
- Native backup slots: 0.
- Existing schedules: none.
- Git deployment: repository `XoPo6o/ASHUR`, branch `ashur-live-shadow`, deploy directory `/`, auto-deploy disabled, restart-on-deploy enabled. Last deployment reported by panel: 2026-11-29T15:52:12Z.
- Current worker data directory `/.local/share/ashur` is present and contains `ashur_shadow.db` (9,822,208 bytes), `ashur_shadow.pre_ashur-paper-30d-2026-11-25-v2.sqlite3` (2,605,056 bytes), plus the corresponding status JSON files.
- Parent `/.local/share` listed only the existing `ashur` directory.
- Listing `/.local/share/ashur-b8` returned HTTP 500 from the SillyDev node. This is **unavailable/unknown**, not proof that the directory is absent.
- The audit used GET only. It did not write/delete files, restart the server, or open the worker DB.

## Changes in this PR

- `.gitignore` now excludes `.local/` so runtime data cannot become a tracked Git change.
- Storage preflight permits only the explicit `.local/share/ashur-b8` subtree inside the SillyDev checkout when `.local/` is ignored. Other in-checkout paths fail closed.
- Symlink components are rejected before path resolution.
- `sillydev_persistence_probe.py` implements a two-phase arm/verify marker with server/path identity and SHA-256. It refuses to overwrite a marker and never opens Paper databases.
- Both S3-compatible backup URL validators now hard-reject Cloudflare R2 endpoints.
- `sillydev_storage_audit.py` performs a read-only audit of server plan/quota/resources, file metadata, Git deploy settings and schedules.
- Owner-only GitHub Actions workflow runs the live audit using existing GitHub secrets/variables and GET-only SillyDev API calls.
- Python 3.12 B8 CI includes the new tools and tests.

## Verification

- GitHub Actions run #205: PASS.
- Python 3.12 compile: PASS.
- Full B8 regression suite: 136 tests passed.
- Exact tested branch head: `138b86509fc89bcf03ff9d5b519b8a88e7f9f33d`.
- Live read-only SillyDev audit: run #9 PASS (the audit data above).

## Independent backup destination research

GitHub Releases is a viable zero-additional-billing candidate for encrypted off-host backups:
- GitHub's official documentation allows up to 1000 assets per release, each file under 2 GiB, with no total release-size or bandwidth limit: https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
- The ASHUR repository is public. Therefore every backup payload and manifest must be encrypted client-side before upload; release tags/asset sizes remain public metadata.
- Encryption key must be held outside SillyDev (e.g. a GitHub Actions secret), never stored only beside the source databases.
- This destination is separate from SillyDev infrastructure but shares the same GitHub account/repository failure domain. It is not an account-independent second copy.
- No release has been created and no backup has been uploaded.

Cloudflare R2 remains rejected. Backblaze B2 is not approved because usage beyond its free allowance can be billable. GitHub Actions artifacts are not a durable backup target (Free storage allowance is 500 MB and artifacts expire by default).

## Open gates

1. Live branch has not been changed. The `.gitignore` update in this PR is not deployed to SillyDev.
2. B8 data directory has not been created. Its API listing currently returns a node HTTP 500.
3. Persistence marker has not been armed or verified across a restart/redeploy. A restart is intentionally not performed because it would interrupt the live Paper Worker.
4. No independent backup destination is configured yet. GitHub Releases requires a separate external encryption key and a backup workflow; neither has been activated.
5. No remote read-back or restore drill has been performed.
6. No 30-day experiment has been started.

## Next safe action

After explicit approval of the GitHub Releases encrypted-backup design and a separately held encryption key, implement the release transport and read-back/restore verifier. Only after that can a controlled, isolated B8 data directory be provisioned and tested. Do not restart or deploy the live Paper server as part of this stage.


## B8.2 — encrypted GitHub Releases transport (implementation in progress)

Work is isolated in `profit-engineering/b8-github-release-backup`, based on B8.1 storage/DR. No changes to `ashur-live-shadow`, no SillyDev API calls, no database reads/writes, no deploy/restart, no backup upload, and no release publication were performed.

Implemented:
- `prospective_github_release_backup.py` adapts the existing authenticated B8 backup/restore pipeline to GitHub Release assets.
- Every asset is encrypted client-side with AES-256-GCM, including the manifest. The logical object key is authenticated as associated data.
- Release tags are constrained to a timestamped, unique B8 backup format.
- Releases are created as drafts. Asset names are deterministic and append-only; overwrites are refused.
- Each uploaded asset is downloaded through the GitHub Releases asset API and decrypted during the existing backup read-back stage.
- The existing B8 restore pipeline verifies manifest HMAC, all four database identities, SQLite integrity and immutable experiment identity in a temporary isolated directory.
- Only after the restore drill succeeds does the client request publication of the release. Any earlier failure leaves the release as a draft.
- A dedicated pull-request/push CI workflow compiles the adapter and runs its transport tests.

Important boundaries:
- This implementation does not yet fetch databases from SillyDev. It accepts explicit local paths and is not wired to the live Paper Worker.
- The external key is expected in `ASHUR_BACKUP_ENCRYPTION_KEY`; it has not been created or provisioned. It must never be stored on SillyDev or committed.
- No backup workflow is enabled or scheduled. No real GitHub Release has been created.
- GitHub remains a separate infrastructure destination but shares the GitHub account/repository failure domain.
- Live B8 storage provisioning, SillyDev signed-download integration, key provisioning, real read-back and restore drill remain gated.

Next verification:
1. Run CI for the isolated transport branch.
2. Fix any test findings and have the independent reviewers inspect encryption, release publication order, and API download semantics.
3. Only then implement the read-only SillyDev signed-download bridge; keep it manual-dispatch and fail-closed until key provisioning and the B8 data path are explicitly approved.


### B8.2 verification update

- Draft PR: https://github.com/XoPo6o/ASHUR/pull/32
- Latest tested branch commit: `79ace7f02a5f828456f704ea260b80106bf496fd`.
- GitHub Actions run #5: PASS — Python 3.12 compile and 31/31 backup transport + existing encrypted backup tests.
- Added a publication guard: the release client refuses to publish until the integrated backup-and-restore flow has marked the isolated restore drill successful.
- The PR remains Draft and unmerged. No real release, upload, key, SillyDev action, or live worker change.


## B8.3 — read-only SillyDev signed-download bridge

Implemented in the same isolated branch; this is code only and has not been run against the live server.

- `sillydev_signed_backup_download.py` uses the existing SillyDev client API to request a short-lived signed download URL, then downloads the bytes without forwarding the panel API key.
- Before requesting any file URL, it lists `/.local/share/ashur-b8` and requires all four requested entries to be regular files with `is_file=true`, `is_symlink=false`, and a reported size within limits.
- Remote paths are restricted to immediate children of `/.local/share/ashur-b8`; the live worker directory `/.local/share/ashur` cannot be selected.
- Actual downloaded byte counts must match the panel listing. Downloads are capped at 512 MiB per database / 2 GiB total, SHA-256 hashed, SQLite integrity-checked, and validated against each store's B8 registry/baseline identity.
- Files are staged locally and published to a new destination directory atomically. Symlink components and existing destinations are rejected.
- Any directory listing error (including the previously observed HTTP 500), missing metadata, symlink, size mismatch, invalid SQLite file, or identity mismatch stops the process before the backup step.
- The bridge uses GET only. It does not write/delete SillyDev files, restart the server, or access the Paper Worker/ledger.

### B8.2/B8.3 verification update

- GitHub Actions run #18: PASS.
- Python 3.12 compile: PASS.
- 38/38 tests passed across encrypted backup/restore, GitHub Release transport, and SillyDev signed-download validation.
- The tests include an end-to-end fake GitHub Release cycle (upload, remote read-back, restore all four databases, then publish) and verify that a symlinked remote DB is rejected before any signed download.
- Latest tested commit: `692d53328b075cb9777c8a5c9fb122d8408ac7fe`.

### Three-role review

- **Security reviewer:** encryption covers every public release asset; AES-GCM binds ciphertext to its logical object key; the manifest is encrypted and HMAC-authenticated; the panel API key is not sent to signed node URLs; symlinked remote database entries fail closed.
- **SRE / disaster-recovery reviewer:** each object is read back after upload; the full set is restored into a new temporary directory and verified before publication; failed runs leave the release in draft state. The current live server remains untouched.
- **QA reviewer:** CI covers the adapter and downloader, including the full backup/restore/publish flow, API-key isolation, path restrictions, remote symlink rejection, size checks, and corrupt SQLite rejection.

### Remaining gates

1. The bridge has not been run against SillyDev. The B8 directory listing previously returned HTTP 500; if that remains true, the bridge will stop safely.
2. The exact four remote database paths must be confirmed from a successful B8 directory listing; no path is guessed or read from the live worker directory.
3. External GitHub Actions secrets still need provisioning: `ASHUR_BACKUP_ENCRYPTION_KEY` and `SILLYDEV_API_KEY`. No secret was created or read.
4. The workflow is not yet configured for manual dispatch; no backup schedule or live server action exists.
5. No real release, remote backup, restore drill, deployment, restart, or 30-day experiment has been performed.


## B8.4 — owner-confirmed manual backup workflow

Added `.github/workflows/b8-manual-encrypted-backup.yml` and `trading-lab/b8_manual_backup.py`.

- Workflow is `workflow_dispatch` only: no push trigger, cron, scheduler, or automatic run.
- Job runs only for repository owner `XoPo6o` and only when the operator types the exact confirmation `BACKUP-B8`.
- Required external secrets: `ASHUR_BACKUP_ENCRYPTION_KEY`, `SILLYDEV_API_KEY`. Required repository variables: `SILLYDEV_SERVER_ID` and the four exact paths `SILLYDEV_B8_MARKET_CAPTURE_PATH`, `SILLYDEV_B8_PROSPECTIVE_SHADOW_PATH`, `SILLYDEV_B8_PROSPECTIVE_TRADES_PATH`, `SILLYDEV_B8_PAPER_OBSERVER_PATH`.
- The orchestrator validates every required secret/variable, base64 key length, server ID, source commit, and all four paths before any network request. Paths must be immediate children of `/.local/share/ashur-b8`.
- Then it performs SillyDev GET-only download, validates all four DB identities, creates an encrypted draft GitHub Release, reads every asset back, restores all four databases in an isolated temporary directory, and publishes only if every check succeeds.
- Plaintext downloads are held only in the ephemeral GitHub-hosted runner's temporary directory and removed when the run exits. No DB artifacts are uploaded to Actions.
- The workflow has `contents: write` only for creating/publishing the encrypted release. No SillyDev write permissions or calls are used.
- Confirmation and owner checks are in the workflow job condition; a missing secret/variable or invalid path causes a fail-closed stop.

### B8.4 CI update

- GitHub Actions run #30: PASS (42/42 tests).
- A subsequent cleanup commit exposed a missing `re` import in the manual orchestrator (run #32 failed); the import was corrected.
- Final GitHub Actions run #35: PASS.
- Python 3.12 compile: PASS.
- 42/42 tests passed on the final tested code, including missing-secret, malformed-key, path-escape, and download-then-release sequencing tests.
- Final tested commit: `2cafda51be4cf2c09e99f2de2164b501e385e9f5`.
- One earlier CI run #28 exposed a test harness issue (the mocked downloader bypassed path validation). The production orchestrator was strengthened to validate all four remote paths itself before any network call; run #30 passed after the fix.

### Remaining blockers

1. B8 directory listing on SillyDev previously returned HTTP 500. No real download was attempted.
2. The four exact B8 database paths are not yet confirmed; do not fill repository variables by guessing.
3. No GitHub secrets or repository variables have been created/modified/read in this work.
4. No workflow dispatch was started; no GitHub Release exists yet.
5. No server write, restart, deploy, schedule, worker/ledger access, or 30-day experiment.

## B8.5 — repeated live read-only storage audit (2026-12-03)

A second owner-only GitHub Actions audit was run from the isolated backup branch after updating the audit workflow trigger. This was GET-only; no live file or server mutation was performed.

- Run #10: https://github.com/XoPo6o/ASHUR/actions/runs/47093275456 — PASS.
- The SillyDev API documentation confirms that `files/list` proxies requests to the node and that HTTP 500/502 means a node-side error, while 404 means a missing/inaccessible resource. The documented endpoint and query parameter match the implementation; there is no alternate endpoint to fix in our client.
- Root listing confirms `.local` exists. `/.local/share` lists only `ashur`; it does not list `ashur-b8`.
- `/.local/share/ashur-b8` again returns node HTTP 500, request ID `e3a3b507-c9f5-445d-9a1e-f17904badd5c`. This remains unavailable, not a successful empty listing.
- The live branch `ashur-live-shadow` has no root `.gitignore` (GitHub Contents API returned 404). The `.gitignore` protecting `.local/` exists only in the isolated B8 storage branch and has not been deployed to the live server.
- The live worker DB changed from 9,822,208 bytes at the previous audit to 9,887,744 bytes in run #10, consistent with ongoing worker activity. It was not downloaded or opened.

### B8.5 conclusion / safety gate

The blocker is now better isolated: the B8 directory is not listed in its parent, and the direct child listing produces a node-side 500. The documented API path is correct; this is not a client-side endpoint typo. Do not retry downloads against the worker DB and do not create the B8 directory yet.

Creating `/.local/share/ashur-b8` inside the Git checkout before the live branch ignores `.local/` risks leaving runtime DB files visible as untracked repository content. Deploying a new `.gitignore` through the current SillyDev Git deployment is not an acceptable workaround at this stage because `restart_on_deploy=true` and it would interrupt/restart the live Paper Worker. A separate persistent storage location outside the checkout has not been established by the panel API.

Next safe gate: identify a supported persistent directory outside the Git working tree, or schedule an explicitly approved maintenance window to deploy only the ignore rule and provision the isolated B8 directory. Until then, no B8 database paths or GitHub repository variables can be truthfully configured. No secret values were read or modified.
## B8.6 — account-level database alternative audit (2026-12-03)

Official SillyDev database documentation was reviewed. The service offers account-level MariaDB/Postgres databases independent of a server, but the free tier is capped at 2 databases per account, 50 MiB each, and writes fail at the hard quota. The feature can also be disabled and return 404. This is not SQLite-compatible: adopting it would require a deliberate storage adapter/migration, not just changing a path.

Added a read-only `/databases` inventory to `sillydev_storage_audit.py`. It deliberately redacts database passwords, usernames, connection strings and all credential-bearing fields. Only quota, owned count, engine, status, size and version metadata can appear in logs. Added tests for credential redaction and missing scope.

- Read-only audit run #13: https://github.com/XoPo6o/ASHUR/actions/runs/47094474731 — PASS.
- Storage audit unit tests: 7/7 PASS.
- The live API answered HTTP 403: the existing `SILLYDEV_API_KEY` does not have the `databases.read` scope. No account database inventory could be retrieved. No database was created, modified, moved, or deleted.
- This is a precise permissions blocker, not proof that the account has no databases or that the feature is disabled.

### Next gate

To inspect the account's existing free database allowance without changing any database, the existing SillyDev API key needs the read-only `databases.read` permission. Once the owner updates that key's scope in the SillyDev panel (Account → API keys), the same secret in GitHub Actions can be used; if the key itself is replaced, the GitHub secret must be updated too. Do not grant `databases.write` for this inventory stage.

Even if free DBs are available, their 2 × 50 MiB hard limits and MariaDB/Postgres engines mean they are only a candidate after a storage-size forecast and SQLite adapter review. They are not yet approved as the B8 database backend. No paid plan is proposed.

### Permission recheck requested (2026-12-03)

A new owner-requested read-only SillyDev account database inventory check is being triggered after the API key scope update. This note records the verification attempt only; it does not assert that the scope is active or that any database inventory has been retrieved.
