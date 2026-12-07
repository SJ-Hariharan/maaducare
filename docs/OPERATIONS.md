# Operations: monitoring, alerting, logging, secrets, audit anchoring, upgrades

Ownership placeholders (operator to fill): **Service owner** _TBD_ · **On-call** _TBD_ · **Security contact /
CERT-In PoC** _TBD_ · **Privacy officer** _TBD_. See INCIDENT_RESPONSE.md for the contact table.

## 1. Health and metrics
| Endpoint | Use |
|---|---|
| `GET /api/health` | Liveness (process answers). Container health checks. |
| `GET /api/ready` | Readiness: database, queue (Redis), storage. **503** when any is down — use for load balancers and uptime checks. |
| `GET /api/internal/metrics` | Prometheus text. Requires `Authorization: Bearer <MC_METRICS_TOKEN>`; 404 when the token is unset or wrong; nginx blocks `/api/internal/` from the internet, so scrape the API on the private network. |
| `python -m app.cli ops-check` | Same metrics as JSON for cron/scripts. |

Metrics (counts and ages only, no personal data): `database_up`, `database_size_bytes`,
`database_connections`, `redis_up`, `redis_used_memory_bytes`, `queue_depth`, `queue_failed_registry`,
`jobs_<status>`, `oldest_queued_job_age_s`, `jobs_failed_24h`, `media_stored`, `media_pending_purge`,
`privacy_requests_open`, `privacy_requests_overdue`, `storage_free_bytes` (local storage),
`sandbox_spool_pending`, `sandbox_heartbeat_age_s`, `backup_last_success_age_s`,
`restore_test_last_success_age_s`, `restore_test_last_ok`.

## 2. Proposed alert rules (operator to accept and tune)
Implemented as Prometheus rules in `deploy/monitoring/alerts.yml` (validated with `promtool`; scraped by the
`prometheus` service, profile `monitoring`). Routing to people (Alertmanager, pager, e-mail) is an operator choice
and is not configured. The table is the intent; the file is authoritative for thresholds.
| Alert | Condition | Severity |
|---|---|---|
| API not ready | `/api/ready` ≠ 200 for 3 min (external uptime check) | SEV2 |
| Database down / near full | `database_up == 0`; disk (host or managed) > 80 % | SEV2 |
| Storage near full | `storage_free_bytes` < 15 % of total (local) / provider quota alarm (S3) | SEV2 |
| Queue backlog | `oldest_queued_job_age_s` > 900 or `queue_depth` > 200 | SEV2 |
| Failing jobs | `jobs_failed_24h` > 10 or rising `queue_failed_registry` | SEV3 |
| Media sandbox down | `sandbox_heartbeat_age_s` > 120 or −1 | SEV2 |
| Backups | `backup_last_success_age_s` > 26 h or −1 | SEV2 |
| Restore drill | `restore_test_last_success_age_s` > 35 days or `restore_test_last_ok == 0` | SEV3 |
| Privacy requests overdue | `privacy_requests_overdue` > 0 | SEV3 (privacy officer) |
| Purges stuck | `media_pending_purge` > 0 for 24 h | SEV3 |
| Audit chain | daily `audit-anchor` reports `chain_valid_at_export: false` | SEV1 |

Proposed availability target for a first deployment: 99.0 % monthly for `/api/ready` during 06:00–22:00 IST,
best effort overnight (single VM, single operator). This is an operator decision.

## 2a. Accounts administered by the operator
`create-organisation`, `list-organisations`, `create-staff`, `reset-password`, `revoke-sessions [--deactivate]`
(`python -m app.cli …` inside the api container). All are audited (`organisation.created`, `user.staff_created`,
`user.password_reset_by_operator`, `user.sessions_revoked_by_operator`). One-time passwords are printed once and
must be delivered out of band. Identity verification before a reset is an operating-organisation procedure
(owner: Op) — there is no self-service reset (no SMS/OTP provider decided).

## 3. Logging
- Format: JSON lines (`MC_LOG_FORMAT=json`): time (UTC), level, logger, message, request id, method, **path
  without query string**, status, duration, client IP (from `MC_TRUSTED_PROXIES` only).
- Never logged: passwords, `Authorization` headers, signed-URL signatures (query strings), request/response
  bodies, media. A redaction filter additionally masks bearer tokens, `sig=`/`token=`/`apikey=` values,
  connection-string passwords, JWT-shaped strings and Indian mobile numbers. Uvicorn's access log is off;
  nginx logs `$uri` (no query); Caddy's log filter redacts `sig`/`u` and drops `Authorization`/`Cookie`.
- Retention and location (decision): CERT-In Directions require ICT logs for a rolling 180 days "within the
  Indian jurisdiction" (FAQ Q35 allows storage abroad if producible); DPDP Rule 6(e)/8(3) mention one year.
  Ship container logs to a log store in an Indian region with ≥ 1-year retention unless counsel advises
  otherwise. The Compose `json-file` driver (20 MB × 10) is only a local buffer.
- Clock: containers use the host clock — sync the host with NTP to `samay1.nic.in`, `samay2.nic.in` or
  `time.nplindia.org` (CERT-In clause i; FAQ Q43). Logs are in UTC with the offset recorded (FAQ Q40).

## 4. Secrets and rotation
All secrets are files under `${MC_SECRETS_DIR}` mounted by Compose (`deploy/secrets.example.md`); the app
reads `MC_<NAME>_FILE`. Proposed rotation: on staff change or suspicion immediately; otherwise yearly.
- `mc_secret_key`: put the current value into `MC_SECRET_KEY_PREVIOUS` (file `mc_secret_key_previous`,
  wire it as `MC_SECRET_KEY_PREVIOUS_FILE`), write the new key, restart api; remove the previous key after
  12 h (token lifetime). For a *leaked* key, skip the grace period (everyone signs in again).
- DB / Redis passwords: change in the server first (`ALTER ROLE`, ACL file), then the URL secret files, restart.
- `mc_backup_key`: new backups use the new key; keep old keys until the backups they encrypted expire.

## 5. Audit-chain anchoring (tamper evidence against database administrators)
Daily: `python -m app.cli audit-anchor` prints `{anchored_at, head_seq, head_hash, chain_valid_at_export}`.
Store it where database administrators cannot rewrite it — e.g. an S3 bucket with **Object Lock in compliance
mode** written only by the anchoring job, or signed email to the co-operative. Verification: compare the
stored `head_hash` for `head_seq` with the live chain (`/admin/audit/verify` plus the row at that seq). A
mismatch means history before that point was rewritten. Between anchors the chain is only tamper-evident
under the assumption that the attacker cannot recompute it — it is **not** tamper-proof.

## 6. Upgrades, migrations and rollback
1. Read the release notes and migration docstrings (each states whether it rewrites data and what downgrade loses).
2. `backup-create` + `backup-verify` immediately before.
3. Deploy new image digests in `deploy/prod.env`; `docker compose … up -d` runs the one-shot `migrate` service
   before `api`/`worker` start.
4. Smoke test: `/api/ready`, sign in with a test account, one synthetic upload on a non-production instance.
5. **Rollback**: if the migration is additive (as `242f068826f6` is), roll back by redeploying the previous
   image digests — the old code ignores the new columns/tables. If a downgrade is required, run
   `alembic downgrade <rev>` from the new image *first* (it drops `privacy_requests` and `legal_holds` — export
   them before), then redeploy old images. If data was damaged, restore (BACKUP_RESTORE.md).
6. Upgrade path tested on 2026-11-27: database created by the previous release (`8576b0b7bfca`) with real
   API-created data → upgrade to `242f068826f6` → old data readable through the new API, legacy media served,
   audit chain valid, downgrade and re-upgrade clean, `alembic check` shows no drift.

## 7. Weather provider (estimates — operator to confirm with the provider)
| Item | Estimate |
|---|---|
| Calls | ≤ 1 per farm per hour (hourly `heat-sweep`, 60-minute cache) → 24 × farms per day; 500 farms ≈ 12,000/day ≈ 360,000/month. Farms in the same ~1 km cell are not yet de-duplicated |
| Free Open-Meteo API | Non-commercial only; under 10,000 calls/day — **refused in production by the configuration check** |
| Paid Open-Meteo (`open-meteo-customer`) | API Standard: 1M calls/month (price not shown on the page fetched 2026-11-27 — get a quote) |
| Alternatives | OpenWeather (ODbL, commercial use allowed, visible attribution required); Tomorrow.io (order needed, storage restrictions); IMD API gateway (terms not found) |
| Attribution | Stored with every observation and shown in the app ("Weather data: Open-Meteo.com (CC BY 4.0)") |
| Outage behaviour | 10 s timeout; last stored advisory kept and shown with its age; `disabled` provider shows "unavailable" |
