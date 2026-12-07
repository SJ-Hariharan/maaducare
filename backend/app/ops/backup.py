"""Encrypted PostgreSQL + media backups, retention, and verified restores into an isolated target.

    python -m app.cli backup-create            # pg_dump -Fc + media archive, both encrypted, manifest
    python -m app.cli backup-verify  <dir>     # decrypt-and-hash every file without restoring
    python -m app.cli backup-prune             # retention (MC_BACKUP_RETENTION_DAYS, keeps >= 3)
    python -m app.cli restore-test   <dir> --target-db URL --target-storage DIR
                                               # restore into an EMPTY isolated database + directory, then
                                               # check schema revision, row counts, audit chain and every
                                               # media reference; writes last-restore-test.json

    python -m app.cli restore-apply  <dir> --confirm-empty-target [--media from-backup|keep-existing]
                                               # disaster recovery into the CONFIGURED (empty) database and
                                               # storage, then re-apply the current erasure ledger and verify

Media: with ``MC_STORAGE_BACKEND=local`` the storage directory is archived (``incoming/`` excluded). With
S3, objects are archived too when ``MC_BACKUP_INCLUDE_MEDIA=true``; otherwise media durability comes from
bucket versioning + replication at the provider. Every backup records an object inventory (keys and sizes —
UUIDs only) so a restore can be checked against it.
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


def _tool_major(tool: str) -> int | None:
    try:
        out = subprocess.run([tool, "--version"], capture_output=True, timeout=30).stdout.decode()
        return int(out.split(")")[-1].strip().split(".")[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def _server_major(url: str) -> int | None:
    eng = sa.create_engine(url)
    try:
        with eng.connect() as c:
            return int(c.execute(sa.text("SHOW server_version_num")).scalar()) // 10000
    except Exception:
        return None
    finally:
        eng.dispose()


def _check_restore_compatible(manifest: dict, target_url: str) -> None:
    """A dump made by pg_dump N may contain settings that an older server rejects (e.g. pg_dump 17 writes
    ``SET transaction_timeout``, unknown to PostgreSQL 16). Refuse up front with a clear message."""
    dumped_by, target = manifest.get("pg_dump_major"), _server_major(target_url)
    if dumped_by and target and target < dumped_by:
        raise BackupError(f"backup was written by pg_dump {dumped_by}; the target server is PostgreSQL {target}. "
                          f"Restore into PostgreSQL >= {dumped_by} (keep the db image and the tools' major version aligned)")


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
    manifest["pg_dump_major"], manifest["server_major"] = _tool_major("pg_dump"), _server_major(s.database_url)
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
        if s.storage_backend == "local" or s.backup_include_media:
            tar = Path(tmp) / "media.tar"
            archive_media(st, [k for k, _ in inventory], tar, Path(tmp))
            manifest["files"]["media.tar.enc"] = encrypt_file(tar, out / "media.tar.enc", key)
        else:
            manifest["media_note"] = "S3: media not copied (MC_BACKUP_INCLUDE_MEDIA=false); protected by bucket versioning/replication (deploy/s3/)"
    manifest["duration_s"] = round(time.time() - started, 1)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _marker("last-backup.json", {"dir": out.name, "finished_epoch": time.time(), "ok": True,
                                 "media_objects": manifest["media_objects"]})
    return out


def archive_media(storage, keys: list[str], tar_path: Path, scratch: Path) -> int:
    """Write the given storage objects into an (unencrypted, temporary) tar whose member names are the keys.
    Works for every storage backend; one object is materialised at a time."""
    n = 0
    with tarfile.open(tar_path, "w") as tf:
        for k in keys:
            if ".." in k.split("/") or k.startswith("/"):
                raise BackupError("unsafe storage key")
            tmpf = scratch / "obj.tmp"
            storage.download_to(k, tmpf)
            tf.add(tmpf, arcname=k, recursive=False)
            tmpf.unlink()
            n += 1
    return n


def upload_media(tar_path: Path, storage, scratch: Path, skip_existing_prefixes: tuple[str, ...] = ()) -> dict:
    """Put every regular file of a media tar into storage under its member name. Keys under
    ``skip_existing_prefixes`` that already exist are left untouched (the live erasure ledger must win)."""
    out = {"uploaded": 0, "kept_existing": 0}
    with tarfile.open(tar_path) as tf:
        for m in tf:
            if not m.isfile():
                continue
            name = m.name
            if name.startswith("/") or ".." in name.split("/") or not name.startswith(("objects/", "derived/", "ledger/")):
                raise BackupError("unsafe member in media archive")
            if name.startswith(skip_existing_prefixes) and storage.exists(name):
                out["kept_existing"] += 1
                continue
            f = tf.extractfile(m)
            tmpf = scratch / "obj.tmp"
            with open(tmpf, "wb") as w:
                shutil.copyfileobj(f, w)
            storage.put_file(name, tmpf, "application/json" if name.startswith("ledger/") else "application/octet-stream")
            tmpf.unlink()
            out["uploaded"] += 1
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
    _check_restore_compatible(manifest, target_db)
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
    if s.storage_backend == "s3" and "media.tar.enc" not in manifest["files"]:
        # media was not archived: verify references against the live bucket inventory instead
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


def _db_is_empty(url: str) -> bool:
    eng = sa.create_engine(url)
    try:
        return not sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()


def export_ledger(dest: Path) -> int:
    """Copy the erasure ledger (user UUIDs, request ids, timestamps — no other personal data) to a directory the
    operator then copies off-host. Run after every executed erasure, so a total loss of database AND bucket
    still cannot resurrect an erased person (``restore-apply --ledger-dir``)."""
    from app.services.privacy import read_ledger

    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for e in read_ledger():
        rid = str(e["request_id"])
        if not rid.replace("-", "").isalnum():
            continue
        (dest / f"{rid}.json").write_text(json.dumps(e))
        n += 1
    return n


def _ledger_from_dir(d: Path) -> dict:
    out = {}
    for f in sorted(d.glob("*.json")):
        try:
            e = json.loads(f.read_text())
            out[str(e["request_id"])] = e
        except (ValueError, KeyError):
            raise BackupError(f"unreadable ledger file {f.name}")
    return out


def restore_apply(bdir: Path, media: str = "from-backup", ledger_dir: Path | None = None) -> dict:
    """Disaster recovery: restore a backup into the CONFIGURED database and storage, which must be empty
    (a newly provisioned database; an empty bucket/directory — the erasure ledger may already be there).
    Then re-apply every erasure in the ledger (the live ledger plus the backup's), so a restore never brings
    back people who were erased after the backup, and verify the audit chain and media references.

    ``media="keep-existing"`` is for the case where the bucket survived and only the database is restored.
    Run ``alembic upgrade head`` afterwards if the backup predates the deployed code."""
    import uuid

    from app.core import audit
    from app.core.db import SessionLocal
    from app.core.storage import get_storage
    from app.services.privacy import erase_user, read_ledger
    from app.models import PrivacyRequest
    from app.models.privacy import PrivacyRequestStatus
    from app.services.storage_ops import reconcile

    if media not in ("from-backup", "keep-existing"):
        raise BackupError("media must be from-backup or keep-existing")
    s = get_settings()
    key = _key()
    started = time.time()
    manifest = json.loads((bdir / "manifest.json").read_text())
    if manifest.get("format") != FORMAT:
        raise BackupError("unknown backup format")
    if not _db_is_empty(s.database_url):
        raise BackupError("the configured database is not empty — restore-apply only restores into a new, empty database")
    _check_restore_compatible(manifest, s.database_url)
    st = get_storage()
    existing_media = next(iter(st.list_keys("objects/")), None) or next(iter(st.list_keys("derived/")), None)
    if media == "from-backup":
        if "media.tar.enc" not in manifest["files"]:
            raise BackupError("this backup has no media archive; use --media keep-existing (bucket survived) "
                              "or roll the bucket back to the backup time at the provider")
        if existing_media:
            raise BackupError("the configured storage already holds media — refusing to mix it with the backup")
    elif not existing_media:
        raise BackupError("--media keep-existing given, but the configured storage holds no media")
    live_ledger = {e["request_id"]: e for e in read_ledger()}  # before anything from the backup is written
    if ledger_dir is not None:
        live_ledger.update(_ledger_from_dir(ledger_dir))
    report: dict = {"backup": bdir.name, "media": media, "checks": {}}
    with tempfile.TemporaryDirectory(prefix="mc_ra_") as tmp:
        dump = Path(tmp) / "db.dump"
        if decrypt_file(bdir / "db.dump.enc", dump, key) != manifest["files"]["db.dump.enc"]["plain_sha256"]:
            raise BackupError("database dump hash mismatch")
        args, env = _pg_env(s.database_url)
        r = subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", *args, str(dump)],
                           env=env, capture_output=True, timeout=3600)
        if r.returncode != 0:
            raise BackupError(f"pg_restore failed: {r.stderr.decode(errors='replace')[-400:]}")
        report["checks"]["pg_restore"] = "ok"
        dump.unlink()
        if media == "from-backup":
            tar = Path(tmp) / "media.tar"
            if decrypt_file(bdir / "media.tar.enc", tar, key) != manifest["files"]["media.tar.enc"]["plain_sha256"]:
                raise BackupError("media archive hash mismatch")
            report["media_upload"] = upload_media(tar, st, Path(tmp), skip_existing_prefixes=("ledger/",))
            report["checks"]["media_upload"] = "ok"
    ledger = {e["request_id"]: e for e in read_ledger()}
    ledger.update(live_ledger)
    reapplied = []
    with SessionLocal() as db:
        for e in sorted(ledger.values(), key=lambda e: e.get("executed_at", "")):
            res = erase_user(db, uuid.UUID(e["user_id"]))
            db.commit()
            reapplied.append({"request_id": e["request_id"], "complete": bool(res.get("complete", True)),
                              "media_purged": res.get("media_purged", 0)})
            pr = db.get(PrivacyRequest, uuid.UUID(e["request_id"]))
            if pr is not None and pr.status != PrivacyRequestStatus.completed and e.get("complete"):
                # the backup predates the erasure: the request was open then, it is executed now
                pr.status = PrivacyRequestStatus.completed
                pr.completed_at = datetime.fromisoformat(e["executed_at"]) if e.get("executed_at") else datetime.now(timezone.utc)
                db.commit()
        audit.record(db, action="ops.restore_applied", entity_type="system", entity_id=None,
                     details={"backup": bdir.name, "media": media, "erasures_reapplied": len(reapplied)})
        db.commit()
        chain = audit.verify_chain(db)
        rec = reconcile(db)
    report["erasures_reapplied"] = reapplied
    for e in ledger.values():  # make the restored storage carry the complete ledger again
        if not st.exists(f"ledger/erasures/{e['request_id']}.json"):
            st.put_bytes(f"ledger/erasures/{e['request_id']}.json", json.dumps(e).encode(), "application/json")
    report["checks"]["erasures_reapplied"] = "ok"
    report["checks"]["audit_chain"] = "ok" if chain.get("valid") else "failed"
    report["checks"]["media_references"] = "ok" if rec.get("consistent") else "failed"
    report["storage"] = {k: (v if not isinstance(v, list) else len(v)) for k, v in rec.items()}
    report["counts"] = _counts(s.database_url)
    report["ok"] = all(v == "ok" for v in report["checks"].values())
    report["duration_s"] = round(time.time() - started, 1)
    _marker("last-restore-apply.json", {"backup": bdir.name, "ok": report["ok"], "finished_epoch": time.time()})
    return report
