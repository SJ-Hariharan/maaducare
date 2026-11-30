"""Hash-linked append-only audit log helpers.

Each event stores ``hash = sha256(prev_hash || canonical_json(event))``. Modifying or deleting any row
breaks verification from that point on. This detects tampering by anyone who cannot also recompute the
remainder of the chain; a database superuser can still rewrite the whole chain. Periodically exporting
the latest hash to an external location (see docs/SECURITY_AND_PRIVACY.md) narrows that gap.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.system import AuditEvent

GENESIS = "0" * 64


def _canonical(ev: AuditEvent) -> str:
    occurred = ev.occurred_at
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    body = {
        "occurred_at": occurred.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "actor_id": str(ev.actor_id) if ev.actor_id else None,
        "actor_role": ev.actor_role,
        "action": ev.action,
        "entity_type": ev.entity_type,
        "entity_id": ev.entity_id,
        "farm_id": str(ev.farm_id) if ev.farm_id else None,
        "details": ev.details or {},
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)


def _digest(prev_hash: str, ev: AuditEvent) -> str:
    return hashlib.sha256((prev_hash + _canonical(ev)).encode()).hexdigest()


def record(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | str | None = None,
    actor=None,
    farm_id: uuid.UUID | None = None,
    details: dict | None = None,
) -> AuditEvent:
    """Append an audit event inside the caller's transaction."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # Serialise chain appends so two transactions cannot link to the same predecessor.
        db.execute(sa.text("SELECT pg_advisory_xact_lock(724001)"))
    prev = db.execute(sa.select(AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1)).scalar()
    ev = AuditEvent(
        occurred_at=datetime.now(timezone.utc),
        actor_id=getattr(actor, "id", None),
        actor_role=getattr(getattr(actor, "role", None), "value", None),
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        farm_id=farm_id,
        details=json.loads(json.dumps(details or {}, default=str)),
        prev_hash=prev or GENESIS,
    )
    ev.hash = _digest(ev.prev_hash, ev)
    db.add(ev)
    db.flush()
    return ev


def verify_chain(db: Session) -> dict:
    prev = GENESIS
    count = 0
    for ev in db.execute(sa.select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        count += 1
        if ev.prev_hash != prev:
            return {"valid": False, "checked": count, "broken_at_seq": ev.seq, "reason": "prev_hash mismatch"}
        if _digest(prev, ev) != ev.hash:
            return {"valid": False, "checked": count, "broken_at_seq": ev.seq, "reason": "content hash mismatch"}
        prev = ev.hash
    return {"valid": True, "checked": count, "head": prev}


def record_separately(*, action: str, entity_type: str, entity_id=None, actor_id=None, actor_role: str | None = None,
                      farm_id=None, details: dict | None = None) -> None:
    """Append an audit event in its own transaction (used for reads, which do not commit a session).
    Failures are logged, never raised to the caller, and never include the details payload."""
    import logging
    from types import SimpleNamespace

    from app.core.db import SessionLocal
    from app.models.enums import Role

    db = SessionLocal()
    try:
        actor = SimpleNamespace(id=actor_id, role=Role(actor_role)) if actor_id and actor_role else None
        record(db, action=action, entity_type=entity_type, entity_id=entity_id, actor=actor, farm_id=farm_id,
               details=details)
        db.commit()
    except Exception as e:
        db.rollback()
        logging.getLogger("maaducare.audit").error("audit write failed for %s: %s", action, e.__class__.__name__)
    finally:
        db.close()
