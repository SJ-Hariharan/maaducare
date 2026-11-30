"""Encrypted PostgreSQL + media backups, retention, and verified restores into an isolated target.

    python -m app.cli backup-create            # pg_dump -Fc + media archive, both encrypted, manifest
    python -m app.cli backup-verify  <dir>     # decrypt-and-hash every file without restoring
    python -m app.cli backup-prune             # retention (MC_BACKUP_RETENTION_DAYS, keeps >= 3)
    python -m app.cli restore-test   <dir> --target-db URL --target-storage DIR
                                               # restore into an EMPTY isolated database + directory, then
                                               # check schema revision, row counts, audit chain and every
                                               # media reference; writes last-restore-test.json

Media: with ``MC_STORAGE_BACKEND=local`` the storage directory is archived (``incoming/`` excluded). With
S3, media durability comes from bucket versioning + replication/lifecycle at the provider; the backup
records an object inventory (keys and sizes — UUIDs only) so a restore can be checked against it.
Passwords are passed to pg_dump/pg_restore through the environment, never on the command line.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.ops.crypto import BackupCryptoError, decrypt_file, encrypt_file, load_key

FORMAT = "maaducare-backup-1"
COUNT_TABLES = ("users", "farms", "animals", "media_assets", "recording_sessions", "insurance_cases",
                "evidence_items", "audit_events", "consents", "privacy_requests")


class BackupError(Exception):
    pass


def _pg_env(url: str) -> tuple[list[str], dict]:
    u = make_url(url)
    if not u.drivername.startswith("postgresql"):
        raise BackupError("backups support PostgreSQL only")
    args = ["-h", u.host or "localhost", "-p", str(u.port or 5432), "-U", u.username or "postgres"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("MC_")}  # no app secrets to child tools
    if u.password:
        env["PGPASSWORD"] = u.password
    sslmode = u.query.get("sslmode")
    if sslmode:
        env["PGSSLMODE"] = sslmode if isinstance(sslmode, str) else sslmode[0]
    return args + ["-d", u.database or ""], env


def _key() -> bytes:
    s = get_settings()
    if not s.backup_key:
        raise BackupError("MC_BACKUP_KEY (or MC_BACKUP_KEY_FILE) is not set")
    return load_key(s.backup_key)


def _counts(url: str) -> dict:
    eng = sa.create_engine(url)
    out = {}
    try:
        with eng.connect() as c:
            for t in COUNT_TABLES:
                try:
                    out[t] = c.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar()  # fixed table names only
                except Exception:
                    c.rollback()
                    out[t] = None
            try:
                out["alembic_revision"] = c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            except Exception:
                c.rollback()
                out["alembic_revision"] = None
    finally:
        eng.dispose()
    return out


def create_backup(dest_root: Path | None = None) -> Path:
    s = get_settings()
    key = _key()
    root = (dest_root or s.backup_dir).resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / stamp
    out.mkdir(parents=True, mode=0o700)
    started = time.time()
    manifest: dict = {"format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(), "files": {},
                      "storage_backend": s.storage_backend}
    manifest["source_counts"] = _counts(s.database_url)  # before the dump: a lower bound for verification
    with tempfile.TemporaryDirectory(prefix="mc_bk_") as tmp:
        dump = Path(tmp) / "db.dump"
        args, env = _pg_env(s.database_url)
        r = subprocess.run(["pg_dump", "-Fc", "--no-owner", "--no-privileges", "-f", str(dump), *args],
                           env=env, capture_output=True, timeout=3600)
        if r.returncode != 0:
            shutil.rmtree(out, ignore_errors=True)
            raise BackupError(f"pg_dump failed: {r.stderr.decode(errors='replace')[-300:]}")
        manifest["files"]["db.dump.enc"] = encrypt_file(dump, out / "db.dump.enc", key)
        from app.core.storage import get_storage

        st = get_storage()
        inventory = []
        for prefix in ("objects/", "derived/", "ledger/"):
            for k in st.list_keys(prefix):
                inventory.append([k, st.object_size(k)])
        inv = Path(tmp) / "inventory.json"
        inv.write_text(json.dumps(inventory))
        manifest["files"]["inventory.json.enc"] = encrypt_file(inv, out / "inventory.json.enc", key)
        manifest["media_objects"] = len(inventory)
        if s.storage_backend == "local":
            tar = Path(tmp) / "media.tar"
            with tarfile.open(tar, "w") as tf:
                for sub in ("objects", "derived", "ledger"):
                    p = s.storage_root / sub
                    if p.exists():
                        tf.add(p, arcname=sub)
            manifest["files"]["media.tar.enc"] = encrypt_file(tar, out / "media.tar.enc", key)
        else:
            manifest["media_note"] = "S3: media protected by bucket versioning/replication (deploy/s3/)"
    manifest["duration_s"] = round(time.time() - started, 1)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _marker("last-backup.json", {"dir": out.name, "finished_epoch": time.time(), "ok": True,
                                 "media_objects": manifest["media_objects"]})
    return out


def _marker(name: str, data: dict) -> None:
    d = get_settings().backup_dir
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{name}.tmp"
    tmp.write_text(json.dumps(data))
    os.replace(tmp, d / name)


def verify_backup(bdir: Path) -> dict:
    key = _key()
    manifest = json.loads((bdir / "manifest.json").read_text())
    if manifest.get("format") != FORMAT:
        raise BackupError("unknown backup format")
    res = {}
    for name, meta in manifest["files"].items():
        try:
            plain = decrypt_file(bdir / name, None, key)
            res[name] = "ok" if plain == meta["plain_sha256"] else "plaintext hash mismatch"
        except (BackupCryptoError, OSError) as e:
            res[name] = f"failed: {e}"
    return {"backup": bdir.name, "files": res, "ok": all(v == "ok" for v in res.values())}


def prune(retention_days: int, keep_min: int = 3) -> list[str]:
    root = get_settings().backup_dir
    dirs = sorted([d for d in root.iterdir() if d.is_dir() and (d / "manifest.json").exists()], reverse=True)
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = []
    for d in dirs[keep_min:]:
        created = datetime.fromisoformat(json.loads((d / "manifest.json").read_text())["created_at"])
        if created < cutoff:
            shutil.rmtree(d)
            removed.append(d.name)
    return removed


def restore_test(bdir: Path, target_db: str, target_storage: Path) -> dict:
    """Restore into an isolated, EMPTY database and storage directory and verify it. Never touches the
    configured database or storage (refuses if the target equals them)."""
    s = get_settings()
    key = _key()
    started = time.time()
    if make_url(target_db).render_as_string(hide_password=True) == \
            make_url(s.database_url).render_as_string(hide_password=True):
        raise BackupError("target database is the configured application database — refusing")
    target_storage = target_storage.resolve()
    if s.storage_backend == "local" and target_storage == s.storage_root.resolve():
        raise BackupError("target storage is the configured storage root — refusing")
    if target_storage.exists() and any(target_storage.iterdir()):
        raise BackupError("target storage directory must be empty")
    eng = sa.create_engine(target_db)
    try:
        with eng.connect() as c:
            n = c.execute(sa.text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")).scalar()
    finally:
        eng.dispose()
    if n:
        raise BackupError("target database must be empty (no tables in schema public)")
    manifest = json.loads((bdir / "manifest.json").read_text())
    report: dict = {"backup": bdir.name, "checks": {}}
    with tempfile.TemporaryDirectory(prefix="mc_rs_") as tmp:
        dump = Path(tmp) / "db.dump"
        if decrypt_file(bdir / "db.dump.enc", dump, key) != manifest["files"]["db.dump.enc"]["plain_sha256"]:
            raise BackupError("database dump hash mismatch")
        args, env = _pg_env(target_db)
        r = subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", *args, str(dump)],
                           env=env, capture_output=True, timeout=3600)
        report["checks"]["pg_restore"] = "ok" if r.returncode == 0 else r.stderr.decode(errors="replace")[-400:]
        target_storage.mkdir(parents=True, exist_ok=True)
        if "media.tar.enc" in manifest["files"]:
            tar = Path(tmp) / "media.tar"
            decrypt_file(bdir / "media.tar.enc", tar, key)
            with tarfile.open(tar) as tf:
                tf.extractall(target_storage, filter="data")  # rejects absolute paths, links outside, devices
            report["checks"]["media_extract"] = "ok"
    counts = _counts(target_db)
    src = manifest.get("source_counts", {})
    report["counts"] = counts
    report["checks"]["alembic_revision"] = "ok" if counts.get("alembic_revision") == src.get("alembic_revision") \
        else f"mismatch {counts.get('alembic_revision')} != {src.get('alembic_revision')}"
    short = [t for t in COUNT_TABLES if src.get(t) is not None and (counts.get(t) or 0) < src[t]]
    report["checks"]["row_counts"] = "ok" if not short else f"fewer rows than source in {short}"
    # Audit chain + media references, evaluated against the restored copy in a child process with an
    # environment pointing only at the isolated target.
    env = {k: v for k, v in os.environ.items() if not k.startswith("MC_")}
    env.update({"MC_ENV": "development", "MC_DATABASE_URL": target_db, "MC_STORAGE_BACKEND": "local",
                "MC_STORAGE_ROOT": str(target_storage), "MC_JOBS_INLINE": "true",
                "MC_UPLOAD_STAGING_DIR": str(target_storage / ".staging")})
    if s.storage_backend == "s3":  # verify references against the live bucket inventory instead
        env.update({"MC_STORAGE_BACKEND": "s3", "MC_S3_BUCKET": s.s3_bucket, "MC_S3_REGION": s.s3_region,
                    "MC_S3_ENDPOINT_URL": s.s3_endpoint_url, "MC_S3_PREFIX": s.s3_prefix})
    r = subprocess.run([sys.executable, "-m", "app.cli", "verify-restored"], env=env, capture_output=True,
                       timeout=1800, cwd=str(Path(__file__).resolve().parents[2]))
    try:
        verified = json.loads(r.stdout.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        verified = {"error": r.stderr.decode(errors="replace")[-400:]}
    report["audit_chain"] = verified.get("audit")
    report["storage"] = {k: (v if not isinstance(v, list) else len(v)) for k, v in (verified.get("storage") or {}).items()}
    report["checks"]["audit_chain"] = "ok" if (verified.get("audit") or {}).get("valid") else "failed"
    report["checks"]["media_references"] = "ok" if (verified.get("storage") or {}).get("consistent") else "failed"
    report["ok"] = all(v == "ok" for v in report["checks"].values())
    report["duration_s"] = round(time.time() - started, 1)
    _marker("last-restore-test.json", {"backup": bdir.name, "ok": report["ok"], "finished_epoch": time.time(),
                                       "checks": report["checks"]})
    return report
