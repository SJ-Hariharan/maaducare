# Architecture

## System overview

```mermaid
flowchart LR
  subgraph Phone["Farmer phone (PWA)"]
    UI[React UI] --> IDB[(IndexedDB drafts)]
    UI --> SW[Service worker: app shell cache]
  end
  Staff[Institutional browser] --> API
  UI -- "JSON + chunked PUT" --> API[FastAPI API]
  API --> PG[(PostgreSQL)]
  API --> FS[(Private media storage)]
  API -- enqueue job id --> R[(Redis / RQ)]
  R --> W[Worker: pipeline orchestration]
  W -- "spool (file hand-off)" --> SB[Media sandbox: no network]
  W --> FS
  W --> PG
  API -- bounded HTTPS --> OM[Open-Meteo]
```

The production topology, with networks and containers, is in [Production topology](#production-topology).

## Decisions (and why)
| Decision | Reason |
|---|---|
| Modular monolith + one worker process | Four-person team, one deployable; modules map to owners (see TEAM_RESPONSIBILITIES). Microservices add ops cost with no current benefit. |
| PostgreSQL is the job source of truth; RQ only delivers | A Redis outage or lost message must not lose a farmer's submission. `sweep_stale` re-pushes queued jobs that never reached Redis, recovers jobs whose worker died, and re-pushes lost retries. |
| Resumable chunked upload (own protocol) instead of tus/multipart | Small, auditable code; the stored byte count is the resume point (a local file, or staged chunk objects on S3); works on any browser with `fetch`. |
| Original evidence kept byte-for-byte; derivatives separate | SHA-256 of the original is the evidence fingerprint. H.264 preview + thumbnail live under `derived/{asset}` for playback (Safari cannot play all WebM). |
| The API never parses media; the worker never parses media | Every parser of untrusted bytes (ffprobe, ffmpeg, OpenCV) runs in the media sandbox, a container with no network, no secrets and a read-only root. A bug in a parser cannot reach the database or the API. The API checks only the magic bytes at upload completion. |
| Enums as VARCHAR+CHECK, `sa.Uuid`, `sa.JSON` | Same models run on PostgreSQL (prod) and SQLite (fast tests). |
| HMAC-signed short-lived media URLs, bytes streamed by the API | `<img>/<video>` cannot send Authorization headers; links expire in 10 min and are re-authorised on every request (a revoked grant takes effect immediately). The API streams the bytes, so no bucket URL is ever handed to a client. |
| Hash-linked audit log without FKs | Detects edits/deletions; FKs with `SET NULL` would silently rewrite hashed content. |
| Erasure anonymises rows instead of deleting them | Foreign keys, the audit chain and other people's records (case reviews, identifiers' creators) must stay valid. Personal content is removed; structural rows become tombstones (see DATA_MODEL). |
| Rule-based triage, no LLM | Transparent, testable, reviewable by vets; avoids invented diagnoses. |
| Open-Meteo for weather | Only open API with documented limits; IMD API needs whitelisting. Free tier is non-commercial — see DEPLOYMENT. |
| ML optional and isolated (`app/ml`) | The product must work when models are absent or fail; results are tagged `experimental`. |
| Per-process database engine; the sweeper is a spawned process | RQ forks a work-horse per job. A forked child must not reuse pooled connections from its parent, and a thread holding a lock at fork time can deadlock the child. See [Database engine and the sweeper process](#database-engine-and-the-sweeper-process). |

## Backend layout
```
backend/app/
  core/      config, db (per-process engine), security (Argon2id, JWT, signed URLs), storage (adapters),
             ratelimit (Redis-backed), metrics, logging, deps (authZ), audit chain
  models/    accounts, animals, media, health, evidence, system (weather, alerts, notifications, audit),
             privacy (privacy requests, legal holds)
  schemas/   request/response contracts (mirrored in frontend/src/api/types.ts)
  api/       auth, farms, animals(+health), recordings(+upload), media (streamed, range), insurance,
             environment, notifications, institution, privacy (requests, export, admin erasure and holds)
  services/  triage, thi, weather, media (sniff, probe, frames, quality, pHash: run inside the sandbox),
             evidence_checks, events, privacy (erasure, legal-hold checks, ledger, self export),
             storage_ops (asset purge, storage reconciliation)
  sandbox/   server (media-sandbox service), runner (worker-side hand-off, spool or subprocess),
             limits (analyzer launcher with rlimits and timeout), analyze (analyzer child process)
  worker/    queue (enqueue/sweeper), tasks (pipeline), run (RQ worker + spawned sweeper)
  ops/       backup (encrypted backups, verified restore), crypto (AES-256-GCM streaming)
  ml/        detector (optional torchvision SSDLite "cow" detector)
  cli.py     seed-demo, heat-sweep, sweep, check-config, ops-check, storage-reconcile, audit-anchor,
             backup-create/verify/prune, restore-test, verify-restored, reapply-erasures, generate-backup-key
```

## Frontend layout
```
frontend/src/
  api/        client (fetch wrapper), types, upload (resumable uploader)
  lib/        auth, drafts (IndexedDB), submitDraft (idempotent multi-step submit), format
  i18n/       en.ts (source), ta.ts (Tamil), provider
  components/ ui kit, layouts, CameraRecorder, ObservationForm, StatusTracker
  pages/farmer, pages/staff
```

## Production topology

The production topology is `deploy/compose.prod.yml`, a provider-neutral, single-VM layout. It is a template: nothing
in it is deployed automatically, and `docs/DEPLOYMENT.md` describes the steps. `docker-compose.yml` is the **local
development and demo profile only**. It forces `MC_ENV=development`, uses a default database password, has no TLS, keeps
media on a local volume and runs the sandbox as a subprocess. The production configuration checks
(`python -m app.cli check-config`) reject those defaults.

```mermaid
flowchart LR
  Internet((Clients)) -- "443 TLS" --> Edge[edge: Caddy]
  subgraph edgenet["edge network 172.30.0.0/24"]
    Edge --> Web[web: nginx, static PWA]
  end
  subgraph appnet["app network 172.30.1.0/24"]
    Web --> API[api: uvicorn, 2 workers]
  end
  subgraph datanet["data network (internal, no egress)"]
    API --> DB[(db: PostgreSQL 17)]
    API --> RD[(redis 7, ACL)]
    Worker[worker: RQ + sweeper] --> DB
    Worker --> RD
    Worker <-- "spool volume" --> Sandbox[media-sandbox: network none]
  end
  subgraph egressnet["egress network"]
    API --> S3[(private object storage)]
    Worker --> S3
    API --> OM[Open-Meteo]
  end
  Ops[backup container, profile ops] --> DB
  Ops --> S3
```

| Container | Role | Hardening (all services unless noted) |
|---|---|---|
| `edge` | Caddy, TLS termination, ACME certificates | Read-only root, `cap_drop: ALL` (adds only `NET_BIND_SERVICE`) |
| `web` | nginx serving the PWA and proxying `/api` to `api` | Read-only root, `no-new-privileges`, `cap_drop: ALL` |
| `migrate` | One-shot `alembic upgrade head`; `api` and `worker` start only after it succeeds | Same, `restart: "no"` |
| `api` | FastAPI behind uvicorn (2 workers) | Memory and PID limits; healthcheck on `/api/health` |
| `worker` | RQ worker plus the spawned sweeper. Never parses media | Memory and PID limits; `stop_grace_period` 120 s so a running job can finish |
| `media-sandbox` | Runs `app.sandbox.server` on the spool volume | `network_mode: none`, no secrets, no capabilities, read-only root, 2 GiB memory, 1.5 CPUs, 128 PIDs, `nofile` 512 |
| `db` | PostgreSQL 17 with data checksums, SCRAM auth | Internal network only |
| `redis` | Queue and shared rate-limit counters, ACL file from secrets, `noeviction` | Internal network only |
| `backup` | Profile `ops`, run from host cron: `backup-create` then `backup-prune` | Egress needed for object storage |

Rules the topology enforces:

- **Networks.** `data` is an internal network. The database and Redis have no route out. `api` and `worker` reach
  the database and Redis on it, and reach object storage and the weather API on `egress`. `media-sandbox` has no
  network at all. Only `edge` publishes ports (80 and 443).
- **Secrets.** Secrets are files in `MC_SECRETS_DIR`, outside the repository, with mode 0400 and owned by root. Compose
  mounts them at `/run/secrets/*`, and the application reads them through `*_FILE` settings. They never appear in
  environment variables, images or `docker inspect` output.
- **Configuration.** `MC_ENV` is production, `MC_STORAGE_BACKEND=s3`, `MC_MEDIA_SANDBOX=spool`,
  `MC_RATE_LIMIT_BACKEND=redis` and `MC_JOBS_INLINE=false`. `/docs` and `/openapi.json` are off. The database
  TLS requirement (`MC_DATABASE_REQUIRE_TLS`) defaults to false in this file because the database is on the internal
  network. Set it to true where the database is reached over a routed network.
- **Logs.** Docker `json-file` with rotation. Logs are meant to be shipped to a central store (see `docs/OPERATIONS.md`).

## Media-processing boundary

Media parsing is split into three roles:

| Role | What it does | What it must never do |
|---|---|---|
| API (`api/recordings.py`, `api/media.py`) | Checks size, magic bytes and `kind` at upload completion. Streams stored bytes for signed links. | Run ffprobe, ffmpeg, OpenCV, or decode frames. |
| Worker (`worker/tasks.py`) | Orchestrates the pipeline: locks the job, hands each file to the sandbox, records the JSON result, writes flags, timeline, notifications and audit rows. | Open a media file with a parser. |
| Media sandbox (`sandbox/`) | Parses and analyses the file: ffprobe checks (duration, resolution), frame extraction, quality, motion, pHash, thumbnail, H.264 preview, optional detector. | Access the network, the database, storage or any secret. |

### Analyzer child

The sandbox service runs one analyzer child per file: `python -I -m app.sandbox.analyze <workdir>`, with these limits.

- **Environment.** Only PATH, LANG, HOME and TMPDIR (inside the job directory), thread counts set to 1, and optional
  `TORCH_HOME`. The parent's environment, including database URLs and keys, is not inherited.
- **Process limits** from the request, where the OS supports them: CPU seconds, file size (512 MB), open files (256),
  core dumps off, and address space. macOS does not enforce address-space limits; the child reports the limits that
  were refused.
- **Wall clock.** The parent kills the whole process group (SIGKILL) at the timeout (240 s by default).
- **Result.** The child writes `out/result.json` through a temporary file and an atomic rename. A missing or malformed
  result is an error, and the caller does not trust any partial output. The result carries `ok`, `reason`, a
  `transient` flag where relevant, and the analysis data.
- **Failure classes.** `MemoryError` gives the permanent reason `sandbox_memory_limit`. Other exceptions give
  `sandbox_internal_error` with `transient: true`. Timeouts, crashes and malformed results are transient to the
  worker (see the status table in [API.md](API.md#processing-failures-status_detail)).

### Spool protocol

The worker and the sandbox share a `spool` volume. Every hand-off uses renames on that one filesystem, which are
atomic, so a half-written job is never visible to the other side.

```
worker                                   media-sandbox
------                                   -------------
incoming/<job>/  (input, request.json)
   | os.replace                          
   v                                     
queue/<job>/ -----------------------------> claim: os.replace queue/<job> -> work/<job>
                                             (losing replica gets OSError and skips)
                                           run analyzer child (timeout, rlimits)
                                           write out/result.json, delete input
                                           os.replace work/<job> -> done/<job>
poll done/<job>/out/result.json  <-------- publish
copy out/, remove done/<job>, validate result
(timeout + 60 s, else withdraw queue/<job>
 and raise transient sandbox_unavailable_or_timeout)
```

- **Heartbeat.** The sandbox rewrites `heartbeat` (a Unix timestamp) on every loop, so monitoring can alert when it stops.
- **Restart recovery.** On start, the sandbox publishes any `work/<job>` left by a previous run as a transient
  `sandbox_restarted` result, so the worker retries it.
- **Abandoned results.** `done/` entries older than 900 s are removed. They are results the worker never collected,
  for example because the worker died.
- **Result checks.** The worker rejects a result that is a symlink, is over 2 MiB, is not a JSON object, or has no
  boolean `ok`. Output files are accepted only when they are plain files inside `out/`, not symlinks, and within
  their size limit (thumbnail 2 MiB, preview 80 MiB).

## Storage adapters

`app/core/storage.py` defines a `Storage` protocol, with two implementations selected by `MC_STORAGE_BACKEND`.

- **`LocalStorage`** (`local`, development and tests). Objects are files under `MC_STORAGE_ROOT`. Chunks append to
  `incoming/<upload>.part`, and `finalize` moves the file into `objects/` and computes SHA-256.
- **`S3Storage`** (`s3`, production). Any S3-compatible private bucket. The bucket is expected to have Block Public
  Access, default encryption, versioning and lifecycle rules set by the operator (`deploy/s3/`). The client also
  requests server-side encryption on every write: `AES256` by default, or SSE-KMS when a key ID is set. No ACLs and no
  presigned URLs are handed to clients. Each accepted chunk is its own object, `incoming/<upload>/<offset>`, so any API
  instance can accept the next chunk. `finalize` reads the chunks in order into a local temporary file, computes SHA-256
  as it goes, uploads the result to `objects/` and then deletes the staging objects.

Both implement the same operations: append and size of a part, head read (magic bytes), finalize, exists, object size,
put file or bytes, ranged read (`iter_range`, used for media streaming), delete, prefix delete, list, and a health check
(used by `/api/ready`). `materialize()` makes a private temporary local copy for the sandbox and removes it afterwards.

Storage is reconciled against the database by `python -m app.cli storage-reconcile`. It is read-only: it reports
missing originals, orphan objects, derived objects without a live row, pending purges and stale staging objects.

## Database engine and the sweeper process

- **Per-process engine.** `app/core/db.py` creates the SQLAlchemy engine lazily, and records the process ID that created
  it. If a process finds an engine from a different PID (inherited through `fork`), it drops the reference without
  using or disposing the inherited pool. Each RQ work-horse therefore opens its own connections.
- **Why.** Two connections interleaved on one socket corrupt the protocol ("prepared statement already exists",
  "server closed the connection"). A lock held by another thread at fork time can also deadlock the child.
- **Sweeper as a spawned process.** `app/worker/run.py` starts the sweeper with the `spawn` start method. The RQ
  parent process therefore stays single-threaded and never opens a database connection, so the forked work-horses
  inherit no locks and no sockets. The sweeper runs `sweep_stale` every 60 seconds: it re-pushes lost jobs, fails and
  re-queues jobs stuck in `running` past the job timeout, re-pushes retries that stalled, removes stale multipart
  staging after 48 hours, and retries pending media purges.
- **Platform note.** On macOS the worker uses `SimpleWorker` (no fork), because forking after Objective-C initialisation
  is unsafe there. Linux containers use the forking `Worker`.

## Privacy operations flow

Implemented in `app/api/privacy.py`, `app/services/privacy.py` and `app/services/storage_ops.py`. The platform
records, tracks and executes. It does not decide the legal basis or verify identity; the operator does that under
`docs/PRIVACY_OPERATIONS.md`.

```
Requester                       Platform (API, audit log)               Platform admin (operator staff)
---------                       -------------------------               -------------------------------
POST /privacy/requests  ----->  request row: status received,
(or /auth/me/erasure-request)   due_at = now + 30 days,
                                admins notified (ids only)  --------->  GET /admin/privacy/requests
                                                                          (overdue flag, active holds)
                                                                        identity and scope check
                                                                        (outside the platform)
                                PATCH status (in_progress,  <---------  waiting_for_requester, on_hold,
                                waiting_for_requester, ...)             rejected (needs response_note)
                                POST /admin/legal-holds  <------------  hold on user, farm, animal or case
                                POST .../erase {"confirm":"ERASE"} <--  erase_user: tombstones, counts report
                                  erased and complete   -> completed
                                  held or evidence kept -> on_hold (re-run after release)
                                ledger entry (UUIDs only), audit row
GET /privacy/requests  <-----   status and response_note visible
GET /privacy/export    <-----   JSON copy of own records (access)
```

- **Holds first.** Erasure skips every record under an active hold and reports how many were skipped. Insurance
  evidence (media linked to an evidence item) is also kept and reported.
- **Bytes after commit.** Database changes are committed first. Object deletion follows. A failed deletion leaves
  `purged_at` NULL, and the sweeper retries it.
- **Restores.** The erasure ledger lets `reapply-erasures` run after a restore, so erased data does not come back.

## Backup and restore flow

Implemented in `app/ops/backup.py` and `app/ops/crypto.py`.

1. **Create** (`backup-create`, from host cron through the `backup` profile). `pg_dump -Fc` writes the database dump.
   The dump is encrypted with AES-256-GCM in 1 MiB chunks, and each chunk's associated data binds its index and the
   final-chunk flag, so truncation and reordering are detected. The object inventory (`objects/`, `derived/`,
   `ledger/`) is encrypted too. With local storage, those directories are tarred and encrypted. With S3 the manifest
   records that media is protected by bucket versioning and replication instead of being copied. `manifest.json` holds
   the source row counts and the plaintext SHA-256 of each file.
2. **Verify** (`backup-verify DIR`). Decrypts and checks the hashes without restoring.
3. **Prune** (`backup-prune`). Removes backups older than `MC_BACKUP_RETENTION_DAYS` (default 35), always keeping at
   least three.
4. **Restore test** (`restore-test DIR --target-db URL --target-storage DIR`). Restores into a database and a storage
   directory that must both be empty, and refuses if either equals the configured ones. It runs `pg_restore
   --exit-on-error`, then `verify-restored` (audit-chain verification and storage reconciliation on the restored
   target).
5. **Reapply erasures** (`reapply-erasures`). Re-runs every erasure in the ledger against the restored data.

The backup key is read from `MC_BACKUP_KEY_FILE`. `generate-backup-key` prints a new key. Store it in a secret manager,
not next to the backups. Without it the backups cannot be decrypted. The restore procedure is in `docs/BACKUP_RESTORE.md`.

## Observability

- **Liveness.** `GET /api/health` answers without touching any dependency. The API container healthcheck uses it.
- **Readiness.** `GET /api/ready` checks the database (`SELECT 1`), the queue (Redis `PING`, or `inline` when jobs run
  inline) and storage (`healthy()`). Each check reports `ok` or `error`. It returns 200 with `"status": "ok"` when all
  pass and **503** with `"status": "degraded"` otherwise, so a load balancer can take the instance out of service.
- **Metrics.** `GET /api/internal/metrics` returns Prometheus text. It requires `Authorization: Bearer` with
  `MC_METRICS_TOKEN`, and returns 404 when the token is unset or does not match, so it is not discoverable. The metrics
  include `up`, `database_up`, `database_size_bytes` and `database_connections` (PostgreSQL), job counts by status,
  `oldest_queued_job_age_s`, `jobs_failed_24h`, `media_stored`, `media_pending_purge` and `privacy_requests_open`.
  `python -m app.cli ops-check` prints the same figures as JSON, without personal data.
- **Request logs.** One structured line per request (JSON in production). It records method, path, status, duration,
  client address and an `X-Request-ID`. Query strings are left out, because signed media links carry signatures there.
  Request bodies and headers are not logged.
- **Audit of admin reads.** Every successful platform-admin GET writes an `admin.read` audit row. Media reads also write
  `admin.media_read`. See [API.md](API.md#conventions).
- **Security headers.** Every response carries the CSP, `X-Frame-Options`, `X-Content-Type-Options`,
  `Referrer-Policy`, `Cross-Origin-Resource-Policy` and `Permissions-Policy` headers. `/api/v1` responses also send
  `Cache-Control: no-store`, except media content.
- **Sandbox heartbeat.** The `heartbeat` file written by the media sandbox is the signal for "sandbox down" alerts (see
  the spool protocol above).

## Processing pipeline (worker/tasks.py)
1. Lock job row; mark `running`, recording `PROCESSING`.
2. Per asset: hand the stored file to the media sandbox (spool). The sandbox runs ffprobe, checks duration and
   resolution, extracts ≤12 frames at 640 px, scores quality per frame (brightness, contrast, Laplacian sharpness),
   measures motion between frames, computes a pHash of a key frame, and writes a thumbnail and an H.264 preview. The
   worker records the result. It does not parse the file itself.
3. Purpose suitability checks (e.g. walking: video ≥5 s, ≥60 % usable frames, movement p75 ≥ 2.0).
4. Evidence checks (SHA-256 / pHash duplicates, timestamps, location) → flags.
5. Optional detector (`not_run` when unavailable); gait screening reported `not_run` (no validated model).
6. Attach triage of the linked observation.
7. COMPLETED if suitable, else INCONCLUSIVE with retake guidance; notify + timeline + audit.

Errors: a permanent error (a sandbox result that is not transient, such as `video_too_short` or `no_frames_decoded`)
marks the asset `rejected` and the recording `FAILED` immediately, with the reason in `status_detail`. Transient errors
(sandbox timeout, restart or unavailability, or an exception in the worker) make the recording `RETRYABLE` with RQ retries
(15 s, then 60 s) and then `FAILED` with `processing_error_after_retries`. The full list of values is in
[API.md](API.md#processing-failures-status_detail). Results are stored per job, so re-runs keep history.
