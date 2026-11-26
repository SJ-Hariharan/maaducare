# Deployment and operating costs

## Topology
One small VM (2 vCPU / 4 GB) is sufficient for a pilot of a few hundred farmers: `web` (nginx + static PWA),
`api` (uvicorn), `worker` (RQ), PostgreSQL, Redis, and a media volume — exactly `docker-compose.yml`.

```bash
echo "MC_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" >> .env
```

```bash
docker compose up -d --build && docker compose exec api python -m app.cli seed-demo
```

Start order is enforced by health checks: `db` healthy → `api` runs `alembic upgrade head` and becomes healthy only when
`/api/health` answers → `worker` and `web` start. All services use `restart: unless-stopped`. Operator runbook:
[OPERATOR_HANDOFF.md](OPERATOR_HANDOFF.md).

## Production checklist
- TLS in front of `web` (e.g. Caddy/Traefik/managed load balancer). The PWA camera API requires HTTPS.
- `MC_ENV=production`, strong `MC_SECRET_KEY`, strong `POSTGRES_PASSWORD`, Redis password and no public Redis/Postgres ports.
- Media on an S3-compatible bucket: implement the `Storage` protocol in `app/core/storage.py` (methods: append_part, part_size,
  finalize, open, local_path, put_bytes, exists, delete). The worker needs local paths for ffmpeg — download to a temp file.
- Nightly PostgreSQL backups + media backups; export the audit-chain head hash daily to an external write-once location.
- Cron: `python -m app.cli heat-sweep` hourly (weather advisories for all farms), sweeper runs inside the worker.
- Log retention, uptime monitoring of `/api/ready`, alerting on failed jobs (`/admin/jobs`).
- Weather licence: Open-Meteo free API is non-commercial. A commercial operator must buy an Open-Meteo plan
  (customer API host) or another licensed provider; switch via `MC_OPEN_METEO_BASE_URL`.
- Complete the DPDP items in SECURITY_AND_PRIVACY.md (grievance officer, breach runbook, retention schedule, DPIA).

## Who pays (farmer cost stays ₹0)
The farmer uses an existing phone and the app's data use (a 10 s, ~1.5 Mbps recording ≈ 2 MB). Platform running costs —
hosting, storage, backups, weather API (if commercial), support staff, veterinary review time — are borne by a sponsor:
milk co-operative / FPO (herd health, fewer losses), insurer (lower verification cost, fewer disputed claims), NGO or
government livestock programme. Rough order of magnitude for a pilot: one small cloud VM + ~50–100 GB storage per year
for a few hundred farmers; exact prices depend on provider and must be quoted at deployment time. Optional SMS/WhatsApp
alerts would add per-message provider charges and are therefore not enabled by default.
