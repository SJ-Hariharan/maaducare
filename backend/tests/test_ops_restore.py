"""Backup media archive for any storage backend, and the restore-apply refusals. The full pg_dump → restore-apply
path needs PostgreSQL and is exercised by deploy/rehearsal/run.sh."""
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.core import storage as stmod
from app.ops import backup


@pytest.fixture
def s3(monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3

    with moto.mock_aws():
        c = boto3.client("s3", region_name="ap-south-1")
        for b in ("src", "dst"):
            c.create_bucket(Bucket=b, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        yield (stmod.S3Storage("src", client=c, sse="AES256", prefix="p"),
               stmod.S3Storage("dst", client=c, sse="AES256", prefix="p"))


def test_media_archive_roundtrip_between_buckets_keeps_live_ledger(s3, tmp_path):
    src, dst = s3
    src.put_bytes("objects/2026/12/a", b"A" * 1000)
    src.put_bytes("derived/a/frame.jpg", b"J" * 10)
    src.put_bytes("ledger/erasures/r1.json", b'{"old": true}')
    keys = [k for p in ("objects/", "derived/", "ledger/") for k in src.list_keys(p)]
    tar = tmp_path / "m.tar"
    assert backup.archive_media(src, keys, tar, tmp_path) == 3
    dst.put_bytes("ledger/erasures/r1.json", b'{"live": true}')  # the live ledger must win
    out = backup.upload_media(tar, dst, tmp_path, skip_existing_prefixes=("ledger/",))
    assert out == {"uploaded": 2, "kept_existing": 1}
    assert b"".join(dst.iter_range("objects/2026/12/a", 0, 999)) == b"A" * 1000
    assert b"".join(dst.iter_range("ledger/erasures/r1.json", 0, 13)) == b'{"live": true}'


def test_media_archive_local_backend(tmp_path):
    st = stmod.LocalStorage(tmp_path / "root")
    st.put_bytes("objects/x", b"x" * 5)
    tar = tmp_path / "m.tar"
    backup.archive_media(st, ["objects/x"], tar, tmp_path)
    st2 = stmod.LocalStorage(tmp_path / "root2")
    assert backup.upload_media(tar, st2, tmp_path)["uploaded"] == 1 and st2.object_size("objects/x") == 5


def test_upload_media_rejects_unsafe_members(tmp_path):
    import io
    import tarfile

    tar = tmp_path / "bad.tar"
    with tarfile.open(tar, "w") as tf:
        info = tarfile.TarInfo("objects/../../etc/passwd")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(backup.BackupError):
        backup.upload_media(tar, stmod.LocalStorage(tmp_path / "r"), tmp_path)


def test_restore_apply_refuses_non_empty_database(client, tmp_path, monkeypatch):
    from app.ops.crypto import new_key

    monkeypatch.setenv("MC_BACKUP_KEY", new_key())
    from app.core.config import get_settings

    get_settings.cache_clear()
    bdir = tmp_path / "b"
    bdir.mkdir()
    (bdir / "manifest.json").write_text('{"format": "%s", "files": {}}' % backup.FORMAT)
    try:
        with pytest.raises(backup.BackupError, match="not empty"):
            backup.restore_apply(Path(bdir))
    finally:
        get_settings.cache_clear()


# ---------------- operator account administration (production has no seed-demo) ----------------
def _run(monkeypatch, capsys, *argv):
    import json

    from app import cli

    monkeypatch.setattr("sys.argv", ["app.cli", *argv])
    cli.COMMANDS[argv[0]]()
    return json.loads(capsys.readouterr().out)


def test_operator_creates_org_and_staff_who_can_sign_in(client, monkeypatch, capsys):
    org = _run(monkeypatch, capsys, "create-organisation", "--name", "Test Vet Hospital", "--kind", "veterinary")
    staff = _run(monkeypatch, capsys, "create-staff", "--role", "vet", "--phone", "9811111111", "--name", "Dr Test",
                 "--org-id", org["id"])
    r = client.post("/api/v1/auth/login", json={"phone": "9811111111", "password": staff["one_time_password"]})
    assert r.status_code == 200 and r.json()["user"]["role"] == "vet"
    # role/organisation kind mismatch and duplicates are refused
    with pytest.raises(SystemExit):
        _run(monkeypatch, capsys, "create-staff", "--role", "insurer", "--phone", "9811111112", "--name", "X Y",
             "--org-id", org["id"])
    with pytest.raises(SystemExit):
        _run(monkeypatch, capsys, "create-staff", "--role", "vet", "--phone", "9811111111", "--name", "Dup",
             "--org-id", org["id"])
    admin = _run(monkeypatch, capsys, "create-staff", "--role", "platform_admin", "--phone", "9811111113",
                 "--name", "Operator One")
    assert client.post("/api/v1/auth/login", json={"phone": "9811111113",
                                                   "password": admin["one_time_password"]}).status_code == 200
    from app.core.db import SessionLocal
    from app.models import AuditEvent

    with SessionLocal() as db:
        actions = {a for (a,) in db.execute(sa.select(AuditEvent.action))}
    assert {"organisation.created", "user.staff_created"} <= actions


def test_operator_password_reset_ends_sessions(client, make_farmer, monkeypatch, capsys):
    f = make_farmer()
    me = client.get("/api/v1/auth/me", headers=f["headers"])
    assert me.status_code == 200
    out = _run(monkeypatch, capsys, "reset-password", me.json()["phone"])
    assert client.get("/api/v1/auth/me", headers=f["headers"]).status_code == 401  # old token revoked
    assert client.post("/api/v1/auth/login", json={"phone": me.json()["phone"],
                                                   "password": out["one_time_password"]}).status_code == 200


def test_ledger_export_roundtrip(client, tmp_path):
    from app.services.privacy import write_ledger
    import uuid

    rid, uid = uuid.uuid4(), uuid.uuid4()
    write_ledger(rid, uid, True)
    assert backup.export_ledger(tmp_path / "l") == 1
    led = backup._ledger_from_dir(tmp_path / "l")
    assert led[str(rid)]["user_id"] == str(uid)


def test_restore_refuses_dump_from_newer_pg_dump(monkeypatch):
    monkeypatch.setattr(backup, "_server_major", lambda url: 16)
    with pytest.raises(backup.BackupError, match="pg_dump 17"):
        backup._check_restore_compatible({"pg_dump_major": 17}, "postgresql://x/y")
    monkeypatch.setattr(backup, "_server_major", lambda url: 17)
    backup._check_restore_compatible({"pg_dump_major": 17}, "postgresql://x/y")  # same major: fine
    backup._check_restore_compatible({}, "postgresql://x/y")  # older manifests without the field: no check
