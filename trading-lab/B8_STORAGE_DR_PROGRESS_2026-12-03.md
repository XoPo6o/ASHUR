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
