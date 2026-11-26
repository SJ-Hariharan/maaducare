"""Operational commands: ``python -m app.cli <command>``.

seed-demo   Create clearly labelled DEMONSTRATION accounts (is_demo=True) for presentations. No synthetic
            health results, recordings or analytics are created — those come only from real use of the app.
heat-sweep  Refresh the heat-stress advisory for every farm with a location (run from cron, e.g. hourly).
sweep       Run the job-recovery sweeper once.
"""
from __future__ import annotations

import sys

import sqlalchemy as sa

from app.core import audit
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models import Animal, AnimalIdentifier, Farm, FarmAccessGrant, Organisation, OwnershipEvent, User
from app.models.enums import IdentifierKind, IdentifierSource, OrgKind, Role, Sex, Species

DEMO_PASSWORD = "demo-pass-2026"  # documented in docs/DEMO_GUIDE.md; demo accounts only

DEMO_USERS = [
    ("9000000001", "Demo Farmer Selvi", Role.farmer, None),
    ("9000000002", "Demo Vet Dr. Arun", Role.vet, ("Demo Veterinary Dispensary, Melur", OrgKind.veterinary)),
    ("9000000003", "Demo Insurance Reviewer Priya", Role.insurer, ("Demo Livestock Insurance Co.", OrgKind.insurer)),
    ("9000000004", "Demo Co-op Admin Kumar", Role.coop_admin, ("Demo Milk Producers' Co-operative", OrgKind.cooperative)),
    ("9000000005", "Demo Platform Admin", Role.platform_admin, None),
]


def seed_demo() -> None:
    db = SessionLocal()
    if db.execute(sa.select(User).where(User.phone == DEMO_USERS[0][0])).scalar():
        print("demo data already present")
        return
    orgs: dict[str, Organisation] = {}
    users: dict[Role, User] = {}
    for phone, name, role, org in DEMO_USERS:
        org_row = None
        if org:
            org_row = Organisation(name=org[0], kind=org[1])
            db.add(org_row)
            db.flush()
            orgs[org[1].value] = org_row
        u = User(phone=phone, full_name=name, role=role, password_hash=hash_password(DEMO_PASSWORD),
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
    print("Demo accounts created (password: %s):" % DEMO_PASSWORD)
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


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"seed-demo": seed_demo, "heat-sweep": heat_sweep, "sweep": sweep}.get(cmd, lambda: print(__doc__))()
