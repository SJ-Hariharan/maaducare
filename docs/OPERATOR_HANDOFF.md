# Operator handoff

How to start, check, upgrade and troubleshoot a MaaduCare instance. For production hardening see DEPLOYMENT.md;
for what must be validated before a pilot see PILOT_VALIDATION.md.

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
docker compose exec db pg_dump -U maaducare maaducare > backup-$(date +%F).sql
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
| Heat advisory shows "demo" | `MC_WEATHER_PROVIDER=demo` or weather outage (last advisory kept) | Set provider; check outbound network |

## 6. Routine tasks
- Hourly heat advisories: `docker compose exec api python -m app.cli heat-sweep` (schedule with cron).
- Erasure requests: platform admins get an in-app notification with the account id; follow the organisation's
  approved procedure (not automated).
- Daily: export the audit head hash (`/admin/audit/verify`) to an external write-once location.

## 7. Stop / remove
`docker compose down` stops containers and keeps data volumes. `docker compose down -v` **deletes** the database,
Redis and media volumes — only for disposable instances.

## 8. Local development without Docker
See README "Quick start". Tests: README "Tests". PostgreSQL tests drop and recreate the `public` schema of the
database in `MC_TEST_DATABASE_URL` — point it only at a dedicated test database, never at development or demo data.
