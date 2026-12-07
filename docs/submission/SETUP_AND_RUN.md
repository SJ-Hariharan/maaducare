# Setup and run (local, end to end with real models)

Tested on macOS (Apple silicon), Python 3.12, Node 22, PostgreSQL 14 (local dev) / 17 (CI, Compose), Redis 7, ffmpeg.
For production topology see `docs/DEPLOYMENT.md`. Nothing below needs a cloud service.

## 1. Backend
```bash
cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e '.[dev]'   # includes onnxruntime
cp ../.env.example .env         # set MC_SECRET_KEY, MC_ENV=development, DB/Redis URLs; never commit .env
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli seed-demo     # demo staff accounts on a disposable database only
```

## 2. Models
Put the artifacts in `backend/var/models` (or set `MC_MODEL_DIR`). See `ml/README.md` for copying or rebuilding them.
```bash
.venv/bin/python -m app.cli models-verify   # lameness, muzzle_embed and bcs must all print "ok"
```
If a file is missing, that model reports `not_run`, and the website says so instead of inventing a value.

## 3. Run
```bash
# terminal 1: API
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# terminal 2: worker (macOS needs the fork-safety variable for the RQ work-horse)
OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES .venv/bin/python -m app.worker.run
# terminal 3: web
cd ../frontend && npm ci && npm run dev -- --host 127.0.0.1 --port 5173
```
Open http://127.0.0.1:5173.
- **Farmer:** register, add a farm and an animal, then go to Record. Choose "Walking video (lameness)", "Muzzle
  photo" (Enrol / Find a match) or "Body condition photo".
- **Vet / insurer:** sign in with a demo staff account printed by `seed-demo`. The password is printed once there.
  It is `MC_DEMO_PASSWORD` if set, otherwise random, and is for the disposable demo database only.

## 4. Sample media
Build the real cattle media used by the demo with `ml/tools/make_e2e_media.sh` (see `SAMPLE_MEDIA.md`). The files
are not in the repository or this package.

## 5. Tests
```bash
cd backend && .venv/bin/python -m pytest                                            # SQLite
MC_TEST_DATABASE_URL=postgresql+psycopg://USER@127.0.0.1:5433/maaducare_test .venv/bin/python -m pytest   # dedicated test DB only
cd ../frontend && npx tsc -b && npm test && npm run build
# Full stack (API + worker + web running against a disposable database, models installed):
MC_DEMO_PASSWORD=<the seed-demo password> MC_E2E_MEDIA_DIR=/path/to/e2e_media npx playwright test            # E2E_VIDEO=1 records videos
```
Without `MC_E2E_MEDIA_DIR`, the four model journeys are reported as **skipped**, never passed.
