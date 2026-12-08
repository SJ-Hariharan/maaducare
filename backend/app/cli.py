"""Operational commands: ``python -m app.cli <command>``.

seed-demo   Create clearly labelled DEMONSTRATION accounts (is_demo=True) for presentations. No synthetic
            health results, recordings or analytics are created — those come only from real use of the app.
heat-sweep  Refresh the heat-stress advisory for every farm with a location (run from cron, e.g. hourly).
sweep       Run the job-recovery sweeper once.

Operations (docs/OPERATIONS.md, docs/BACKUP_RESTORE.md):
check-config        Validate configuration as production would (exit 1 with every problem listed).
ops-check           Print monitoring metrics as JSON (no personal data).
storage-reconcile   Compare database media rows with stored objects (read-only report).
audit-anchor        Print the audit-chain head (seq, hash) for external write-once anchoring.
backup-create | backup-verify DIR | backup-prune | restore-test DIR --target-db URL --target-storage DIR
verify-restored     (internal, used by restore-test) audit chain + reconcile on the configured target.
reapply-erasures    Re-run every erasure recorded in the erasure ledger (after restoring a backup).
revoke-sessions ID [--deactivate]  Sign a user out everywhere (incident response); optionally deactivate.
generate-backup-key Print a new random base64 backup key (store it in the secret manager, not with backups).
ledger-export DIR    Copy the erasure ledger to DIR (then off-host) after every executed erasure.
restore-apply DIR --confirm-empty-target [--media from-backup|keep-existing] [--ledger-dir DIR]
                    Disaster recovery into the configured EMPTY database/storage + erasure re-application.

Accounts (operator; every command is audited; the operating organisation verifies identity first):
create-organisation --name NAME --kind cooperative|insurer|veterinary|ngo   Print the new organisation id.
list-organisations  Print organisations (id, kind, name) as JSON.
create-staff --role vet|insurer|coop_admin|platform_admin --phone P --name N [--org-id ID]
                    Create a staff account; prints a one-time random password (deliver it out of band).
reset-password PHONE  Operator-assisted recovery: set a one-time random password and end all sessions.
"""
from __future__ import annotations

import sys

import sqlalchemy as sa

from app.core import audit
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models import Animal, AnimalIdentifier, Farm, FarmAccessGrant, Organisation, OwnershipEvent, User
from app.models.enums import IdentifierKind, IdentifierSource, OrgKind, Role, Sex, Species

def _demo_password() -> str:
    """Demo accounts get MC_DEMO_PASSWORD if set (disposable test stacks), otherwise a fresh random password that is
    printed once. No demo password is stored in the code or the docs."""
    import os
    import secrets

    return os.environ.get("MC_DEMO_PASSWORD") or secrets.token_urlsafe(12)

DEMO_USERS = [
    ("9000000001", "Demo Farmer Selvi", Role.farmer, None),
    ("9000000002", "Demo Vet Dr. Arun", Role.vet, ("Demo Veterinary Dispensary, Melur", OrgKind.veterinary)),
    ("9000000003", "Demo Insurance Reviewer Priya", Role.insurer, ("Demo Livestock Insurance Co.", OrgKind.insurer)),
    ("9000000004", "Demo Co-op Admin Kumar", Role.coop_admin, ("Demo Milk Producers' Co-operative", OrgKind.cooperative)),
    ("9000000005", "Demo Platform Admin", Role.platform_admin, None),
]


def seed_demo() -> None:
    from app.core.config import get_settings

    if get_settings().env == "production":
        sys.exit("seed-demo refuses to run with MC_ENV=production (demo accounts are for demonstrations only)")
    db = SessionLocal()
    if db.execute(sa.select(User).where(User.phone == DEMO_USERS[0][0])).scalar():
        print("demo data already present")
        return
    password = _demo_password()
    orgs: dict[str, Organisation] = {}
    users: dict[Role, User] = {}
    for phone, name, role, org in DEMO_USERS:
        org_row = None
        if org:
            org_row = Organisation(name=org[0], kind=org[1])
            db.add(org_row)
            db.flush()
            orgs[org[1].value] = org_row
        u = User(phone=phone, full_name=name, role=role, password_hash=hash_password(password),
                 organisation_id=org_row.id if org_row else None, preferred_language="ta" if role == Role.farmer else "en",
                 is_demo=True)
        db.add(u)
        db.flush()
        users[role] = u
    farmer = users[Role.farmer]
    farm = Farm(owner_id=farmer.id, name="Selvi Paal Pannai (DEMO)", village="Kottampatti", district="Madurai",
                state="Tamil Nadu", latitude=10.18, longitude=78.33, is_demo=True)
    db.add(farm)
    db.flush()
    animals = [
        ("A1", "Lakshmi", Species.cattle, "Jersey cross", 2020, "300000000011"),
        ("A2", "Kaveri", Species.cattle, "Kangayam", 2019, "300000000028"),
        ("B1", "Kali", Species.buffalo, "Murrah", 2018, "300000000035"),
    ]
    for local_id, name, sp, breed, year, tag in animals:
        a = Animal(farm_id=farm.id, local_id=local_id, name=name, species=sp, breed=breed, sex=Sex.female,
                   approx_birth_year=year, is_demo=True, notes="Demonstration animal")
        db.add(a)
        db.flush()
        db.add(AnimalIdentifier(animal_id=a.id, kind=IdentifierKind.pashu_aadhaar, value=tag,
                                source=IdentifierSource.farmer_entered, created_by_id=farmer.id))
        db.add(OwnershipEvent(animal_id=a.id, event="registered", to_farm_id=farm.id, event_date=a.registration_date,
                              recorded_by_id=farmer.id))
        from app.services import events

        events.timeline(db, a.id, event_type="registered", ref_type="animal", ref_id=a.id,
                        summary={"local_id": local_id}, actor_id=farmer.id)
    # The demo farmer shares different scopes with each institution (as a real farmer would choose).
    db.add(FarmAccessGrant(farm_id=farm.id, organisation_id=orgs["veterinary"].id, can_view_health=True, can_add_health_records=True,
                           can_view_media=True, granted_by_id=farmer.id))
    db.add(FarmAccessGrant(farm_id=farm.id, organisation_id=orgs["insurer"].id, can_view_media=True,
                           can_review_insurance=True, granted_by_id=farmer.id))
    db.add(FarmAccessGrant(farm_id=farm.id, organisation_id=orgs["cooperative"].id, can_view_health=True,
                           granted_by_id=farmer.id))
    audit.record(db, action="demo.seed", entity_type="farm", entity_id=farm.id, farm_id=farm.id,
                 details={"note": "demonstration accounts created"})
    db.commit()
    print("Demo accounts created (password, shown once: %s):" % password)
    for phone, name, role, _ in DEMO_USERS:
        print(f"  {role.value:15s} {phone}  {name}")


def heat_sweep() -> None:
    from app.services import weather

    db = SessionLocal()
    farms = db.execute(sa.select(Farm).where(Farm.latitude.is_not(None))).scalars().all()
    ok = failed = 0
    for f in farms:
        try:
            weather.assess_farm(db, f)
            db.commit()
            ok += 1
        except weather.WeatherUnavailable as e:
            db.rollback()
            failed += 1
            print(f"farm {f.id}: {e}")
    print(f"heat sweep: {ok} updated, {failed} unavailable")


def sweep() -> None:
    from app.worker.queue import sweep_stale

    print("requeued:", sweep_stale(SessionLocal()))


def _json(obj) -> None:
    import json

    print(json.dumps(obj, indent=2, default=str))


def check_config() -> None:
    from app.core.config import Settings, _load_file_secrets, production_errors

    errs = production_errors(Settings(**_load_file_secrets()))
    if errs:
        print("NOT production-safe:\n- " + "\n- ".join(errs))
        sys.exit(1)
    print("configuration passes the production checks (this does not verify the infrastructure itself)")


def ops_check() -> None:
    from app.core.metrics import collect

    _json(collect())


def storage_reconcile() -> None:
    from app.services.storage_ops import reconcile

    with SessionLocal() as db:
        r = reconcile(db)
    _json({k: (v if not isinstance(v, list) or len(v) < 50 else v[:50] + [f"... {len(v) - 50} more"])
           for k, v in r.items()})
    sys.exit(0 if r["consistent"] else 2)


def audit_anchor() -> None:
    from datetime import datetime, timezone

    from app.models import AuditEvent

    with SessionLocal() as db:
        row = db.execute(sa.select(AuditEvent.seq, AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1)).first()
        v = audit.verify_chain(db)
    _json({"anchored_at": datetime.now(timezone.utc).isoformat(), "head_seq": row[0] if row else 0,
           "head_hash": row[1] if row else audit.GENESIS, "chain_valid_at_export": v["valid"]})


def verify_restored() -> None:
    import json

    from app.services.storage_ops import reconcile

    with SessionLocal() as db:
        print(json.dumps({"audit": audit.verify_chain(db), "storage": reconcile(db)}, default=str))


def backup_create() -> None:
    from app.ops.backup import create_backup

    print("backup written to", create_backup())


def backup_verify() -> None:
    from pathlib import Path

    from app.ops.backup import verify_backup

    r = verify_backup(Path(sys.argv[2]))
    _json(r)
    sys.exit(0 if r["ok"] else 2)


def backup_prune() -> None:
    from app.core.config import get_settings
    from app.ops.backup import prune

    print("removed:", prune(get_settings().backup_retention_days))


def restore_test_cmd() -> None:
    import argparse
    from pathlib import Path

    from app.ops.backup import restore_test

    ap = argparse.ArgumentParser(prog="restore-test")
    ap.add_argument("backup_dir")
    ap.add_argument("--target-db", required=True)
    ap.add_argument("--target-storage", required=True)
    a = ap.parse_args(sys.argv[2:])
    r = restore_test(Path(a.backup_dir), a.target_db, Path(a.target_storage))
    _json(r)
    sys.exit(0 if r["ok"] else 2)


def restore_apply_cmd() -> None:
    import argparse
    from pathlib import Path

    from app.ops.backup import restore_apply

    ap = argparse.ArgumentParser(prog="restore-apply")
    ap.add_argument("backup_dir")
    ap.add_argument("--confirm-empty-target", action="store_true", required=True,
                    help="acknowledge that the configured database and storage are the NEW, empty restore target")
    ap.add_argument("--media", choices=["from-backup", "keep-existing"], default="from-backup")
    ap.add_argument("--ledger-dir", default=None, help="off-host copy made by ledger-export (merged with the live ledger)")
    a = ap.parse_args(sys.argv[2:])
    r = restore_apply(Path(a.backup_dir), media=a.media, ledger_dir=Path(a.ledger_dir) if a.ledger_dir else None)
    _json(r)
    sys.exit(0 if r["ok"] else 2)


def ledger_export() -> None:
    from pathlib import Path

    from app.ops.backup import export_ledger

    if len(sys.argv) < 3:
        sys.exit("usage: ledger-export <dir>")
    print(f"exported {export_ledger(Path(sys.argv[2]))} erasure ledger entries")


def reapply_erasures() -> None:
    import uuid

    from app.services.privacy import erase_user, read_ledger

    entries = read_ledger()
    with SessionLocal() as db:
        for e in entries:
            r = erase_user(db, uuid.UUID(e["user_id"]))
            db.commit()
            print(e["request_id"], "complete" if r.get("complete") else "partial (holds)", r.get("media_purged", 0))
    print(f"re-applied {len(entries)} erasure(s)")


def revoke_sessions() -> None:
    """Incident response: invalidate every token of one account (and optionally deactivate it). Audited."""
    import uuid

    if len(sys.argv) < 3:
        sys.exit("usage: revoke-sessions <user-uuid> [--deactivate]")
    with SessionLocal() as db:
        u = db.get(User, uuid.UUID(sys.argv[2]))
        if u is None:
            sys.exit("no such user")
        u.token_version += 1
        deactivate = "--deactivate" in sys.argv
        if deactivate:
            u.is_active = False
        audit.record(db, action="user.sessions_revoked_by_operator", entity_type="user", entity_id=u.id,
                     details={"deactivated": deactivate, "via": "cli"})
        db.commit()
    print("sessions revoked" + (" and account deactivated" if deactivate else ""))


def models_verify() -> None:
    """Check every enabled model's files (main + extra) against the registry SHA-256. Exit 1 if any is not ok.
    Usage: models-verify [--dir PATH]  (default MC_MODEL_DIR)."""
    from pathlib import Path

    from app.ml_registry import verify_files

    a = _parse("models-verify", [(("--dir",), {"default": None})])
    res = verify_files(Path(a.dir) if a.dir else None)
    _json(res)
    if any(v not in ("ok", "disabled") for v in res.values()):
        sys.exit(1)


def _parse(prog: str, spec: list[tuple]) -> "argparse.Namespace":
    import argparse

    ap = argparse.ArgumentParser(prog=prog)
    for args, kw in spec:
        ap.add_argument(*args, **kw)
    return ap.parse_args(sys.argv[2:])


def _one_time_password() -> str:
    import secrets

    return secrets.token_urlsafe(12)  # 16 characters, ~96 bits


def _norm_phone(raw: str) -> str:
    from app.schemas.common import PHONE_RE  # same rule as self-registration

    v = raw.replace(" ", "").replace("-", "")
    if not PHONE_RE.match(v):
        sys.exit("invalid phone number")
    return v


def create_organisation() -> None:
    a = _parse("create-organisation", [(("--name",), {"required": True}),
                                       (("--kind",), {"required": True, "choices": [k.value for k in OrgKind]})])
    name = a.name.strip()
    if not 2 <= len(name) <= 200:
        sys.exit("name must be 2-200 characters")
    with SessionLocal() as db:
        if db.execute(sa.select(Organisation).where(Organisation.name == name)).scalar():
            sys.exit("an organisation with this name already exists")
        org = Organisation(name=name, kind=OrgKind(a.kind))
        db.add(org)
        db.flush()
        audit.record(db, action="organisation.created", entity_type="organisation", entity_id=org.id,
                     details={"kind": a.kind, "via": "cli"})
        db.commit()
        _json({"id": str(org.id), "name": org.name, "kind": a.kind})


def list_organisations() -> None:
    with SessionLocal() as db:
        _json([{"id": str(o.id), "kind": o.kind.value, "name": o.name}
               for o in db.execute(sa.select(Organisation).order_by(Organisation.name)).scalars()])


STAFF_ORG_KIND = {Role.vet: (OrgKind.veterinary, OrgKind.ngo, OrgKind.cooperative), Role.insurer: (OrgKind.insurer,),
                  Role.coop_admin: (OrgKind.cooperative,), Role.platform_admin: ()}


def create_staff() -> None:
    import uuid

    a = _parse("create-staff", [(("--role",), {"required": True, "choices": [r.value for r in STAFF_ORG_KIND]}),
                                (("--phone",), {"required": True}), (("--name",), {"required": True}),
                                (("--org-id",), {"default": None})])
    role = Role(a.role)
    phone = _norm_phone(a.phone)
    name = a.name.strip()
    if not 2 <= len(name) <= 120:
        sys.exit("name must be 2-120 characters")
    with SessionLocal() as db:
        org = None
        if role == Role.platform_admin:
            if a.org_id:
                sys.exit("platform_admin accounts do not belong to an organisation")
        else:
            if not a.org_id:
                sys.exit(f"--org-id is required for {role.value} (see list-organisations)")
            org = db.get(Organisation, uuid.UUID(a.org_id))
            if org is None:
                sys.exit("no such organisation")
            if org.kind not in STAFF_ORG_KIND[role]:
                sys.exit(f"a {role.value} cannot belong to a {org.kind.value} organisation")
        if db.execute(sa.select(User.id).where(User.phone == phone)).first():
            sys.exit("this phone number already has an account")
        pw = _one_time_password()
        u = User(phone=phone, full_name=name, role=role, password_hash=hash_password(pw),
                 organisation_id=org.id if org else None, preferred_language="en")
        db.add(u)
        db.flush()
        audit.record(db, action="user.staff_created", entity_type="user", entity_id=u.id,
                     details={"role": role.value, "organisation_id": str(org.id) if org else None, "via": "cli"})
        db.commit()
        _json({"id": str(u.id), "role": role.value, "organisation": org.name if org else None,
               "one_time_password": pw, "note": "deliver out of band; ask the person to change it at first sign-in"})


def reset_password() -> None:
    if len(sys.argv) < 3:
        sys.exit("usage: reset-password <phone>")
    phone = _norm_phone(sys.argv[2])
    with SessionLocal() as db:
        u = db.execute(sa.select(User).where(User.phone == phone)).scalar()
        if u is None or not u.is_active:
            sys.exit("no active account with this phone number")
        pw = _one_time_password()
        u.password_hash = hash_password(pw)
        u.token_version += 1
        audit.record(db, action="user.password_reset_by_operator", entity_type="user", entity_id=u.id,
                     details={"via": "cli"})
        db.commit()
    _json({"one_time_password": pw, "sessions_revoked": True,
           "note": "verify identity first (docs/OPERATIONS.md); deliver out of band; the person must change it"})


def generate_backup_key() -> None:
    from app.ops.crypto import new_key

    print(new_key())


COMMANDS = {"seed-demo": seed_demo, "heat-sweep": heat_sweep, "sweep": sweep, "check-config": check_config,
            "ops-check": ops_check, "storage-reconcile": storage_reconcile, "audit-anchor": audit_anchor,
            "verify-restored": verify_restored, "backup-create": backup_create, "backup-verify": backup_verify,
            "backup-prune": backup_prune, "restore-test": restore_test_cmd, "restore-apply": restore_apply_cmd, "ledger-export": ledger_export, "reapply-erasures": reapply_erasures, "revoke-sessions": revoke_sessions,
            "generate-backup-key": generate_backup_key, "create-organisation": create_organisation,
            "list-organisations": list_organisations, "create-staff": create_staff, "reset-password": reset_password,
            "models-verify": models_verify}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    COMMANDS.get(cmd, lambda: print(__doc__))()
