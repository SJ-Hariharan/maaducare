# Deployment

Two profiles. Nothing in this repository creates cloud resources or deploys anything by itself.

| | `docker-compose.yml` | `deploy/compose.prod.yml` |
|---|---|---|
| Purpose | Local development / classroom demo | Provider-neutral production topology on one VM |
| `MC_ENV` | `development` (production checks skipped) | `production` (fails closed) |
| TLS | none (localhost only, port 8080 bound to 127.0.0.1) | Caddy automatic HTTPS + HSTS |
| Secrets | `.env` with a random `MC_SECRET_KEY`; default DB password | files in `${MC_SECRETS_DIR}` → `/run/secrets/*` |
| Media | local volume | private S3-compatible bucket |
| Media parsing | analyzer child process inside the worker | separate `media-sandbox` container, no network |
| Status | Verified end to end on 2026-11-27 (Playwright 8/8) | Files validated (`docker compose config`, `caddy validate`); **never run against a real bucket/domain** |

## Production topology
```
internet ─443─▶ edge (Caddy: TLS, HSTS, log redaction) ─▶ web (nginx :8080, unprivileged, CSP) ─▶ api ×2 workers
                                                                                       │      │
                          data network (internal: true, no egress) ◀──────────────────┘      │
                          ├─ db (PostgreSQL 16, scram-sha-256, data checksums)                │ egress network
                          ├─ redis (7.4, ACL user + password, protected mode, noeviction)      ├─▶ object storage
                          └─ worker ──spool volume──▶ media-sandbox (network_mode: none)       └─▶ weather API (licensed)
migrate (one-shot alembic upgrade) runs before api/worker; backup (profile "ops") runs from cron.
```
Every service: `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges`, `init: true`, restart policy, log
rotation; only `edge` publishes ports (80/443). The database is on the internal network without TLS
(`MC_DATABASE_REQUIRE_TLS=false`) — acceptable only because it is on the same host's private network; a
managed database must use `sslmode=verify-full` with `MC_DATABASE_REQUIRE_TLS=true`.

| Port | Service | Exposure |
|---|---|---|
| 443/80 | edge | public (80 redirects to 443) |
| 8080 | web | edge network only |
| 8000 | api | app network (web) + metrics scraping on the private network |
| 5432 | db | data network only |
| 6379 | redis | data network only |
| — | media-sandbox | no network |

Health: `edge` → `web` → `api` (`/api/health` health check, `/api/ready` for external monitoring). Worker
lifecycle: `migrate` must complete; worker restarts automatically; `stop_grace_period: 120s` lets a running
job finish; the sweeper (separate spawned process) re-enqueues anything interrupted and retries purges.

## Configuration reference (production)
`python -m app.cli check-config` lists every problem; startup refuses to run while any remains. Required:
- `MC_SECRET_KEY(_FILE)` ≥ 32 random chars; optional `MC_SECRET_KEY_PREVIOUS(_FILE)` during rotation.
- `MC_DATABASE_URL(_FILE)`: PostgreSQL with a strong password (not a default), `sslmode=verify-full` unless `MC_DATABASE_REQUIRE_TLS=false`.
- `MC_REDIS_URL(_FILE)` with a strong password; `rediss://` when `MC_REDIS_REQUIRE_TLS=true`; `MC_JOBS_INLINE=false`; `MC_RATE_LIMIT_BACKEND=redis`.
- `MC_CORS_ORIGINS`: explicit `https://` origins; `MC_TRUSTED_PROXIES`: the proxy networks (no wildcard).
- `MC_STORAGE_BACKEND=s3`, `MC_S3_BUCKET`, `MC_S3_REGION`, `MC_S3_SSE` (`AES256` or `aws:kms` + key id), https endpoint if S3-compatible.
- `MC_MEDIA_SANDBOX=spool`.
- `MC_WEATHER_PROVIDER=open-meteo-customer` (+ `MC_WEATHER_API_KEY`) or `disabled`. The free Open-Meteo API and demo data are refused.
- `MC_API_DOCS_ENABLED=false`, `MC_LOG_FORMAT=json`, media links 30–600 s, tokens ≤ 24 h, `MC_METRICS_TOKEN` ≥ 32 chars if set.
- `MC_DATA_FIDUCIARY_NAME`, `MC_GRIEVANCE_CONTACT_PHONE` or `_EMAIL`, and `MC_PRIVACY_NOTICE_REVIEWED=true` (only after counsel approves the notice) — **organisational inputs, never defaulted**.

## Reproducible deployment procedure (once the decisions in PRODUCTION_READINESS.md are made)
1. Build images in CI from a tagged commit; CI runs tests, scans and produces an SBOM. Push to the
   organisation's registry; record the **digests**.
2. Provision: one VM (proposal: 2 vCPU / 4–8 GB / 80 GB disk, Indian region), Docker Engine with Compose v2,
   host firewall allowing 80/443 (+ SSH from admin addresses only), NTP to NIC/NPL servers, automatic OS updates.
3. Storage: create the bucket per `deploy/s3/README.md` (Block Public Access, SSE, versioning, lifecycle, least-privilege credential).
4. Secrets: create `${MC_SECRETS_DIR}` per `deploy/secrets.example.md` on the server.
5. `cp deploy/prod.env.example deploy/prod.env`; fill domain, image digests, bucket, region, contacts, weather provider.
6. DNS A/AAAA record → VM. `docker compose -f deploy/compose.prod.yml --env-file deploy/prod.env up -d`.
7. Check: `https://<domain>/api/ready` 200; `docker compose … ps` all healthy; `check-config` passes inside `api`.
   Create the first operator and the institutional accounts (there are no demo accounts in production):
   `docker compose … exec api python -m app.cli create-organisation --name "<org>" --kind veterinary|insurer|cooperative|ngo`,
   then `create-staff --role vet|insurer|coop_admin|platform_admin --phone … --name … [--org-id …]`. Each prints a
   one-time password to hand over out of band; `reset-password <phone>` is operator-assisted recovery (verify identity first).
8. Install `deploy/cron.example` (heat sweep, backups, audit anchor, reconcile) and log shipping; start monitoring
   (`--profile monitoring`: Prometheus scraping the API with `deploy/monitoring/alerts.yml`) and connect alert routing.
9. Run a restore drill into a separate empty database (BACKUP_RESTORE.md) before admitting real farmers.

## Rehearsal of this topology on one machine
`deploy/rehearsal/run.sh` builds the images and runs `compose.prod.yml` unchanged plus `deploy/rehearsal/compose.rehearsal.yml`
(edge on 127.0.0.1:8443 with Caddy's internal CA; a SeaweedFS S3 endpoint with TLS from a throwaway CA and SSE-S3
standing in for the bucket; throwaway secrets). It then checks, through the TLS edge only: production config
refusal, `check-config` inside the api, headers, farmer upload → worker → isolated sandbox → encrypted objects,
cross-farmer 404, signed range reads, Prometheus scraping and rule health, operator creation by CLI, encrypted
backup + verify, isolated `restore-test`, erasure + `ledger-export`, and disaster recovery with `restore-apply` into a
new database and a new bucket, after which the restored stack serves farmer 1's data and keeps farmer 2 erased.
`deploy/rehearsal/run.sh down` removes everything. Results: progress.md.

## Provider-specific choices still needed (operator)
Hosting provider and region; VM size; managed PostgreSQL vs container (managed recommended for PITR and
TLS); managed Redis or container; object-storage provider + region + KMS; registry; DNS; log store and its
location; uptime monitor; off-host backup location; weather provider plan; budget owner. Costs must be quoted
by the providers at the time — this repository contains no prices.

## Who pays (farmer cost stays ₹0)
Farmers use their existing phone and a few MB of data per recording; no paid SMS/OTP is used. Hosting,
storage, backups, the weather licence, support staff and veterinary review time are carried by the sponsoring
organisation (co-operative, insurer, NGO, government programme or university) — to be agreed.
