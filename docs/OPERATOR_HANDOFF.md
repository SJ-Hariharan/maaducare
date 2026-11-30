# Operator handoff

How to start, check, upgrade and troubleshoot a **local/demo** MaaduCare instance (`docker-compose.yml`).
Production: DEPLOYMENT.md (topology, configuration), OPERATIONS.md (monitoring, logs, secrets, audit anchoring,
upgrades/rollback), BACKUP_RESTORE.md, INCIDENT_RESPONSE.md, PRIVACY_OPERATIONS.md (rights requests and
erasure), RELEASE_CHECKLIST.md. Pilot gate: PILOT_VALIDATION.md. Status: PRODUCTION_READINESS.md.

## 1. Start (Docker Compose)
Requirements: Docker with Compose v2 and **at least 10 GB of free disk** (images, build cache and media). A build
interrupted by a full disk can leave cached layers with empty files; if the web app resets connections or nginx has no
site config, rebuild with `--no-cache` (see section 5).

```bash
echo "MC_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" > .env
```

```bash
docker compose up -d --build
```

```bash
docker compose ps
```

All five services should be `running`, with `db` and `api` `(healthy)`. The web app is on http://localhost:8080.
Demo data (clearly marked as demo in the app) is optional:

```bash
docker compose exec api python -m app.cli seed-demo
```

## 2. Health checks
- `curl http://localhost:8080/api/health` → `{"status":"ok"}` (process up).
- `curl http://localhost:8080/api/ready` → database and queue status.
- Admin UI (platform admin): **Jobs** lists failed / retrying / waiting jobs with a re-queue button; **Audit** verifies
  the hash chain.
- Worker log: `docker compose logs -f worker`. A healthy worker logs `Listening on recordings...`.

## 3. End-to-end smoke test
With the stack up, from `frontend/`:

```bash
E2E_BASE_URL=http://localhost:8080 npx playwright test
```

This registers test farmers (in the Compose database), uploads a real WebM recording, waits for the worker result,
checks cross-farmer isolation, edits farm/animal details and signs out everywhere. Run it only against a demo or
disposable instance — it creates accounts.

## 4. Upgrades
`docker compose up -d --build` rebuilds and the `api` container runs `alembic upgrade head` before it reports healthy.
Take a database backup first:

```bash
docker compose exec -T db pg_dump -U maaducare -Fc maaducare > backup-$(date +%F).dump   # demo profile only; production uses the encrypted `backup` service (BACKUP_RESTORE.md)
```

Migration `8576b0b7bfca` (2026-11-26) adds `farm_access_grants.can_add_health_records` (default false) and
`users.token_version`. After it, vets whose organisation only has a *view* health grant can no longer add records;
the farmer has to tick "Vet may add health records" in Settings → sharing. Tell participating vets before upgrading.

## 5. Troubleshooting
| Symptom | Likely cause | Action |
|---|---|---|
| `curl :8080` → connection reset; `nginx -T` shows no `server` block | Web image built from corrupted cache (disk filled during an earlier build) | `docker compose build --no-cache web && docker compose up -d web` |
| `apt-get install ffmpeg` fails during build with connection errors | Disk full or no network from Docker | Free disk; check Docker Desktop proxy settings |
| Recording stuck at "Received" | Worker down or Redis unavailable | `docker compose ps`, `logs worker`; the sweeper re-enqueues jobs within ~60 s after the worker returns; admin **Jobs** → re-queue |
| Recording FAILED after retries | Unreadable media or processing error | Admin **Jobs** shows `last_error`; farmer is told to record again |
| Users suddenly logged out | Someone used "Sign out everywhere" or changed password; or `MC_SECRET_KEY` changed | Expected; log in again |
| Recording FAILED with "could not be opened" / too short / too long | The media sandbox rejected the file (it is checked during processing, not at upload) | Ask the farmer to record again; admin **Jobs** shows the reason |
| Worker jobs stuck "running" after a container restart | Interrupted job | The sweeper marks it failed and re-queues after ~12 min; or **Jobs** → re-queue |
| Heat advisory shows "demo" | `MC_WEATHER_PROVIDER=demo` or weather outage (last advisory kept) | Set provider; check outbound network |

## 6. Routine tasks
- Hourly heat advisories: `docker compose exec api python -m app.cli heat-sweep` (schedule with cron).
- Privacy requests (access, correction, erasure, complaints): **Staff → Privacy requests**. Verify identity by the
  organisation's procedure first; erasure needs typing `ERASE`; see PRIVACY_OPERATIONS.md §4.
- Daily: `python -m app.cli audit-anchor` → store the output in a write-once location (OPERATIONS.md §5).
- Nightly: `backup-create`, `backup-prune`; monthly `restore-test` into an empty database (BACKUP_RESTORE.md).
- Weekly: `storage-reconcile` (read-only report).
- Incident: `revoke-sessions <user-uuid> [--deactivate]` signs one account out everywhere (audited).

## 7. Stop / remove
`docker compose down` stops containers and keeps data volumes. `docker compose down -v` **deletes** the database,
Redis and media volumes — only for disposable instances.

## 8. Local development without Docker
See README "Quick start". Tests: README "Tests". PostgreSQL tests drop and recreate the `public` schema of the
database in `MC_TEST_DATABASE_URL` — point it only at a dedicated test database, never at development or demo data.
