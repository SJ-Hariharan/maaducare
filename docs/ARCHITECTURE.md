# Architecture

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
  R --> W[Worker: ffmpeg + OpenCV pipeline]
  W --> FS
  W --> PG
  API -- bounded HTTPS --> OM[Open-Meteo]
```

## Decisions (and why)
| Decision | Reason |
|---|---|
| Modular monolith + one worker process | Four-person team, one deployable; modules map to owners (see TEAM_RESPONSIBILITIES). Microservices add ops cost with no current benefit. |
| PostgreSQL is the job source of truth; RQ only delivers | A Redis outage or lost message must not lose a farmer's submission. `sweep_stale` re-pushes queued jobs that never reached Redis, recovers jobs whose worker died, and re-pushes lost retries. |
| Resumable chunked upload (own protocol) instead of tus/multipart | Small, auditable code; the server's byte count on disk is the resume point; works on any browser with `fetch`. |
| Original evidence kept byte-for-byte; derivatives separate | SHA-256 of the original is the evidence fingerprint. H.264 preview + thumbnail live under `derived/{asset}` for playback (Safari cannot play all WebM). |
| ffprobe at upload completion, everything else in the worker | Immediate feedback for "too long / not a video" while keeping heavy decoding out of the API. |
| Enums as VARCHAR+CHECK, `sa.Uuid`, `sa.JSON` | Same models run on PostgreSQL (prod) and SQLite (fast tests). |
| HMAC-signed short-lived media URLs | `<img>/<video>` cannot send Authorization headers; links expire in 10 min and are re-authorised on every request (a revoked grant takes effect immediately). |
| Hash-linked audit log without FKs | Detects edits/deletions; FKs with `SET NULL` would silently rewrite hashed content. |
| Rule-based triage, no LLM | Transparent, testable, reviewable by vets; avoids invented diagnoses. |
| Open-Meteo for weather | Only open API with documented limits; IMD API needs whitelisting. Free tier is non-commercial — see DEPLOYMENT. |
| ML optional and isolated (`app/ml`) | The product must work when models are absent or fail; results are tagged `experimental`. |

## Backend layout
```
backend/app/
  core/      config, db, security (Argon2id, JWT, signed URLs), storage, deps (authZ), audit chain
  models/    accounts, animals, media, health, evidence, system (weather, alerts, notifications, audit)
  schemas/   request/response contracts (mirrored in frontend/src/api/types.ts)
  api/       auth, farms, animals(+health), recordings(+upload), media, insurance, environment, notifications, institution
  services/  triage, thi, weather, media (sniff/probe/frames/quality/pHash), evidence_checks, events
  worker/    queue (enqueue/sweeper), tasks (pipeline), run (RQ worker + sweeper thread)
  ml/        detector (optional torchvision SSDLite "cow" detector)
  cli.py     seed-demo, heat-sweep, sweep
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

## Processing pipeline (worker/tasks.py)
1. Lock job row; mark `running`, recording `PROCESSING`.
2. Per asset: ffprobe (reuse stored info), extract ≤12 frames at 640 px (ffmpeg), quality per frame (brightness, contrast,
   Laplacian sharpness), motion between frames, pHash of a key frame, thumbnail, H.264 preview.
3. Purpose suitability checks (e.g. walking: video ≥5 s, ≥60 % usable frames, movement p75 ≥ 2.0).
4. Evidence checks (SHA-256 / pHash duplicates, timestamps, location) → flags.
5. Optional detector (`not_run` when unavailable); gait screening reported `not_run` (no validated model).
6. Attach triage of the linked observation.
7. COMPLETED if suitable, else INCONCLUSIVE with retake guidance; notify + timeline + audit.
Errors: `PermanentError` (corrupt media) → FAILED immediately; others → RETRYABLE with RQ retries (15 s, 60 s) → FAILED.
Results are stored per job, so re-runs keep history.
