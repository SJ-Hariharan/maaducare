"""Data-principal requests, self-service export, legal holds and operator-executed erasure.

Farmers: create and track their own requests; download a copy of their data.
Platform admins (the operator's privacy staff): triage requests, place/release legal holds, execute erasure
after the organisation's identity check. Every action is audited. Deadlines and identity-check rules are
operator/counsel decisions (docs/PRIVACY_OPERATIONS.md).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import get_current_user, require_roles
from app.models import LegalHold, PrivacyRequest, User
from app.models.enums import Role
from app.models.privacy import OPEN_STATUSES, LegalHoldScope, PrivacyRequestKind, PrivacyRequestStatus
from app.schemas.common import (ErasureConfirmIn, LegalHoldIn, LegalHoldOut, PrivacyRequestAdminOut,
                                PrivacyRequestIn, PrivacyRequestOut, PrivacyRequestPatch)
from app.services import events
from app.services import privacy as svc

router = APIRouter(tags=["privacy"])
admin_only = require_roles(Role.platform_admin)
MAX_OPEN_PER_USER = 10


def create_request(db: Session, user: User, kind: PrivacyRequestKind, details: str | None) -> PrivacyRequest:
    open_count = db.execute(sa.select(sa.func.count(PrivacyRequest.id)).where(
        PrivacyRequest.user_id == user.id, PrivacyRequest.status.in_(OPEN_STATUSES))).scalar() or 0
    if open_count >= MAX_OPEN_PER_USER:
        raise HTTPException(429, "too_many_open_requests")
    now = datetime.now(timezone.utc)
    req = PrivacyRequest(user_id=user.id, kind=kind, details=(details or "").strip() or None,
                         due_at=now + timedelta(days=get_settings().privacy_request_due_days))
    db.add(req)
    db.flush()
    audit.record(db, action="privacy.request_created", entity_type="privacy_request", entity_id=req.id, actor=user,
                 details={"kind": kind.value})  # the free text is not copied into the audit log
    for admin_id in db.execute(sa.select(User.id).where(User.role == Role.platform_admin,
                                                        User.is_active.is_(True))).scalars():
        events.notify(db, admin_id, kind="privacy_request",
                      title="notif.erasure_request" if kind == PrivacyRequestKind.erasure else "notif.privacy_request",
                      params={"kind": kind.value, "request_id": str(req.id), "user_id": str(user.id)},
                      link="/staff/privacy")  # ids only: no phone number or name in notifications
    return req


@router.get("/privacy/notice")
def privacy_notice():
    """Public: notice version, purposes and the operator's published contact (empty until supplied)."""
    from app.api.auth import NOTICE_VERSION

    s = get_settings()
    return {"notice_version": NOTICE_VERSION, "reviewed": s.privacy_notice_reviewed,
            "data_fiduciary": s.data_fiduciary_name or None,
            "contact": {"name": s.grievance_contact_name or None, "phone": s.grievance_contact_phone or None,
                        "email": s.grievance_contact_email or None},
            "purposes": [{"id": "data_storage", "required": True}, {"id": "research_use", "required": False},
                         {"id": "location", "required": False}, {"id": "institutional_sharing", "required": False}]}


@router.post("/privacy/requests", response_model=PrivacyRequestOut, status_code=201)
def new_request(body: PrivacyRequestIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    req = create_request(db, user, PrivacyRequestKind(body.kind), body.details)
    db.commit()
    db.refresh(req)
    return req


@router.get("/privacy/requests", response_model=list[PrivacyRequestOut])
def my_requests(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.execute(sa.select(PrivacyRequest).where(PrivacyRequest.user_id == user.id)
                      .order_by(PrivacyRequest.created_at.desc())).scalars().all()


@router.get("/privacy/export")
def my_data_export(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A copy of the caller's own records as JSON (media listed by id and hash, not embedded)."""
    out = svc.data_export(db, user)
    audit.record(db, action="privacy.self_export", entity_type="user", entity_id=user.id, actor=user)
    db.commit()
    return out


# ---------------- operator ----------------
def _admin_out(db: Session, r: PrivacyRequest) -> PrivacyRequestAdminOut:
    out = PrivacyRequestAdminOut.model_validate(r)
    requester = db.get(User, r.user_id)
    out.requester_role = requester.role.value if requester else None
    due = r.due_at if r.due_at.tzinfo else r.due_at.replace(tzinfo=timezone.utc)
    out.overdue = r.status in OPEN_STATUSES and due < datetime.now(timezone.utc)
    out.active_holds = svc.holds_for_user(db, r.user_id)
    return out


@router.get("/admin/privacy/requests", response_model=list[PrivacyRequestAdminOut])
def list_requests(status: PrivacyRequestStatus | None = None, limit: int = Query(200, ge=1, le=500),
                  offset: int = Query(0, ge=0), user: User = Depends(admin_only),
                  db: Session = Depends(get_db)):
    q = sa.select(PrivacyRequest)
    q = q.where(PrivacyRequest.status == status) if status else q
    return [_admin_out(db, r) for r in db.execute(q.order_by(PrivacyRequest.due_at)
                                                  .limit(limit).offset(offset)).scalars()]


@router.patch("/admin/privacy/requests/{req_id}", response_model=PrivacyRequestAdminOut)
def update_request(req_id: uuid.UUID, body: PrivacyRequestPatch, user: User = Depends(admin_only),
                   db: Session = Depends(get_db)):
    r = db.get(PrivacyRequest, req_id)
    if r is None:
        raise HTTPException(404, "request_not_found")
    new = PrivacyRequestStatus(body.status)
    if r.status in (PrivacyRequestStatus.completed, PrivacyRequestStatus.rejected):
        raise HTTPException(409, "request_already_closed")
    if new == PrivacyRequestStatus.rejected and not (body.response_note or "").strip():
        raise HTTPException(422, "rejection_needs_reason")
    if new == PrivacyRequestStatus.completed and r.kind == PrivacyRequestKind.erasure and not r.erasure_report:
        raise HTTPException(409, "execute_erasure_first")
    old = r.status
    r.status, r.handled_by_id = new, user.id
    if body.response_note is not None:
        r.response_note = body.response_note.strip() or None
    if new in (PrivacyRequestStatus.completed, PrivacyRequestStatus.rejected):
        r.completed_at = datetime.now(timezone.utc)
    audit.record(db, action="privacy.request_status", entity_type="privacy_request", entity_id=r.id, actor=user,
                 details={"from": old.value, "to": new.value})
    events.notify(db, r.user_id, kind="privacy_request", title="notif.privacy_request_updated",
                  params={"kind": r.kind.value, "status": new.value}, link="/settings")
    db.commit()
    return _admin_out(db, r)


@router.post("/admin/privacy/requests/{req_id}/erase", response_model=PrivacyRequestAdminOut)
def execute_erasure(req_id: uuid.UUID, body: ErasureConfirmIn, user: User = Depends(admin_only),
                    db: Session = Depends(get_db)):
    """Irreversible. Requires ``{"confirm": "ERASE"}``. Held data is kept and reported; re-run after release."""
    r = db.get(PrivacyRequest, req_id)
    if r is None:
        raise HTTPException(404, "request_not_found")
    if r.kind != PrivacyRequestKind.erasure:
        raise HTTPException(409, "not_an_erasure_request")
    if r.status in (PrivacyRequestStatus.completed, PrivacyRequestStatus.rejected):
        raise HTTPException(409, "request_already_closed")
    target = db.get(User, r.user_id)
    if target is None or target.role == Role.platform_admin:
        raise HTTPException(409, "cannot_erase_this_account")  # staff accounts are handled by their organisation
    report = svc.erase_user(db, r.user_id, actor=user)
    r = db.get(PrivacyRequest, req_id)
    r.erasure_report = report
    r.handled_by_id = user.id
    if report.get("complete"):
        r.status, r.completed_at = PrivacyRequestStatus.completed, datetime.now(timezone.utc)
    else:
        r.status = PrivacyRequestStatus.on_hold
    db.commit()
    try:
        svc.write_ledger(r.id, r.user_id, bool(report.get("complete")))
    except Exception:
        audit.record(db, action="privacy.ledger_write_failed", entity_type="privacy_request", entity_id=r.id, actor=user)
        db.commit()
    return _admin_out(db, r)


@router.get("/admin/legal-holds", response_model=list[LegalHoldOut])
def list_holds(include_released: bool = False, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = sa.select(LegalHold)
    if not include_released:
        q = q.where(LegalHold.released_at.is_(None))
    return db.execute(q.order_by(LegalHold.created_at.desc())).scalars().all()


@router.post("/admin/legal-holds", response_model=LegalHoldOut, status_code=201)
def place_hold(body: LegalHoldIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    from app.models import Animal, Farm, InsuranceCase

    model = {"user": User, "farm": Farm, "animal": Animal, "insurance_case": InsuranceCase}[body.scope]
    if db.get(model, body.scope_id) is None:
        raise HTTPException(404, "hold_target_not_found")
    h = LegalHold(scope=LegalHoldScope(body.scope), scope_id=body.scope_id, reason=body.reason.strip(),
                  reference=body.reference, created_by_id=user.id)
    db.add(h)
    db.flush()
    audit.record(db, action="privacy.hold_placed", entity_type="legal_hold", entity_id=h.id, actor=user,
                 details={"scope": body.scope, "scope_id": str(body.scope_id)})
    db.commit()
    db.refresh(h)
    return h


@router.post("/admin/legal-holds/{hold_id}/release", response_model=LegalHoldOut)
def release_hold(hold_id: uuid.UUID, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    h = db.get(LegalHold, hold_id)
    if h is None:
        raise HTTPException(404, "hold_not_found")
    if h.released_at is None:
        h.released_at, h.released_by_id = datetime.now(timezone.utc), user.id
        audit.record(db, action="privacy.hold_released", entity_type="legal_hold", entity_id=h.id, actor=user,
                     details={"scope": h.scope.value, "scope_id": str(h.scope_id)})
        db.commit()
    return h
