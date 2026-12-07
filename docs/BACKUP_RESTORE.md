# Backups and restore

## What is backed up
| Item | How | Encryption |
|---|---|---|
| PostgreSQL | `pg_dump -Fc --no-owner --no-privileges` (consistent snapshot while running) | AES-256-GCM, 1 MiB chunks, authenticated final-chunk marker (`app/ops/crypto.py`) |
| Media, `MC_STORAGE_BACKEND=local` | tar of `objects/`, `derived/`, `ledger/` (partial uploads excluded) | same |
| Media, `MC_STORAGE_BACKEND=s3`, `MC_BACKUP_INCLUDE_MEDIA=true` | every object under `objects/`, `derived/`, `ledger/` downloaded one at a time into the archive (needs backup disk ≈ media size) | same |
| Media, `MC_STORAGE_BACKEND=s3`, default | Not copied: bucket **versioning + optional replication** at the provider (`deploy/s3/`). The backup stores an encrypted object inventory (keys + sizes, UUIDs only) to check restores against | provider SSE + encrypted inventory |
| Erasure ledger (off-host) | `python -m app.cli ledger-export DIR` after every executed erasure, then copy DIR off-host. Request ids, user UUIDs and times only | operator's off-host store |
| Manifest | `manifest.json`: format, time, source row counts, Alembic revision, per-file plaintext/ciphertext SHA-256 | plain (counts and hashes only) |

Key: `MC_BACKUP_KEY` / `MC_BACKUP_KEY_FILE` (32 random bytes, base64; `python -m app.cli generate-backup-key`).
It is never written next to the backups. **Losing it makes every backup unreadable** — keep two copies in the
organisation's secret manager under separate custody.

## Commands
```bash
python -m app.cli backup-create
```
```bash
python -m app.cli backup-verify /backups/20261127T075829Z
```
```bash
python -m app.cli backup-prune
```
```bash
python -m app.cli restore-test /backups/20261127T075829Z --target-db postgresql+psycopg://USER@HOST:5432/EMPTY_DB --target-storage /restore/empty-dir
```
Production schedule (example in `deploy/cron.example`): nightly `backup` service run, then copy the backup
directory off-host (operator's storage, ideally another region/provider; encrypted already).

`restore-test` refuses to run when the target is the configured application database or storage, and
requires an **empty** target database and directory. It decrypts and checks hashes, runs `pg_restore`,
extracts media (Python `tarfile` `data` filter: no absolute paths, no links outside, no devices), then in an
isolated child process checks: Alembic revision equals the source, no table has fewer rows than the source,
the **audit hash chain verifies**, and **every stored media row has its object** (orphans and missing
originals reported). It writes `last-restore-test.json`, which the metrics expose.

## Restoring production (after an incident) — `restore-apply`
`restore-apply` is the executable form of the procedure below. It restores into the **configured** database
and storage, which must be **new and empty** (it refuses otherwise), so it is run with the secrets/settings of the
replacement database and bucket:
```bash
python -m app.cli restore-apply /backups/20261207T101500Z --confirm-empty-target --ledger-dir /offhost/ledger
```
1. Reads the live erasure ledger of the target storage and merges the off-host copy (`--ledger-dir`).
2. Decrypts and hash-checks the dump, `pg_restore`s it; uploads the media archive (`--media from-backup`,
   default) without overwriting ledger entries — or `--media keep-existing` when the bucket survived.
3. Re-applies every ledger erasure (people erased after the backup stay erased; their open requests are closed),
   writes the merged ledger back, records `ops.restore_applied` in the audit log, verifies the audit chain and
   every media reference, and prints a JSON report (exit 2 if any check fails).
4. Then: `alembic upgrade head` (the `migrate` service) if the backup predates the deployed code, point the stack
   at the restored database/bucket, start services, compare the audit head with the last external anchor.
Exercised end to end by `deploy/rehearsal/run.sh` (step 12–13). The manual procedure follows for reference.

### Manual procedure
1. Stop `api`, `worker`, `media-sandbox` (keep `db` up). Take a fresh backup of the current state for forensics.
2. Restore into a **new** empty database and check it with `restore-test` first.
3. Point `mc_database_url` at the restored database (or rename databases), restore media (local) or roll the
   bucket back to the needed versions (S3).
4. **Before reopening**: copy the *current* erasure ledger (`ledger/erasures/`) aside if the media restore
   would overwrite it, then run `python -m app.cli reapply-erasures` with the current ledger, so a restore never
   brings back erased people. Then `storage-reconcile`, `GET /admin/audit/verify`, and compare the audit head
   with the last external anchor (OPERATIONS.md).
5. Start services; run the smoke test (OPERATOR_HANDOFF.md section 3) against the instance only if it is not
   holding real data, otherwise do a manual check with a test account.

## Verified so far (2026-11-27, development Mac, synthetic data only)
- Source: disposable database `maaducare_upgrade_test` (PostgreSQL 14.20, local) created by the *previous*
  code version and upgraded, holding 1 farmer, 3 animals, 2 processed videos (one deleted), 1 insurance case,
  16 audit events; local media directory.
- `backup-create` → 3 encrypted files + manifest; `backup-verify` → all `ok`.
- `restore-test` into the empty database `maaducare_restore_test` and an empty directory → **all six checks ok**
  (pg_restore, media extract, revision `242f068826f6`, row counts, audit chain 16/16 valid, media references:
  0 missing originals, 0 orphans). One `pending_purge` row was expected: the migration downgrade/upgrade
  cycle in the same test reset `purged_at` on an already-deleted asset.
- Refusal checks: restore over the configured database refused; wrong key → "authentication failed at chunk 0".
- Unit tests: tampered byte, truncated final chunk, wrong key all rejected (`test_backup_crypto_roundtrip_and_tamper_detection`).
- **Not verified**: a restore of a production-sized database, S3 version rollback on a real bucket, an
  off-host copy, a timed full recovery (so RTO is unmeasured), point-in-time recovery (WAL archiving is not set up).

## Proposed targets (operator decision — not accepted yet)
| Target | Proposal for a small first deployment | Achieved by |
|---|---|---|
| RPO (data loss) | ≤ 24 h for the database; ≤ 24 h for media | nightly `pg_dump`; bucket versioning. For ≤ 15 min, add WAL archiving / managed PITR |
| RTO (time to restore) | ≤ 8 h, working hours, single operator | Runbook above; to be measured in a drill |
| Restore drill | Monthly `restore-test` of the latest backup; quarterly full drill | cron + alert on `restore_test_last_success_age_s` |
| Backup retention | 35 daily (proposal), plus monthly for 6 months if counsel agrees | `MC_BACKUP_RETENTION_DAYS`; off-host lifecycle |
