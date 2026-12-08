"""Insurance cases, evidence and human review. The platform never decides a claim by itself."""
from __future__ import annotations

import html
import secrets
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.serial import animal_out, media_out
from app.core import audit
from app.core.db import get_db
from app.core.deps import accessible_farm_ids_query, can_access_farm, get_animal_or_404, get_current_user
from app.models import (
    Animal,
    EvidenceFlag,
    EvidenceItem,
    Farm,
    InsuranceCase,
    InsurancePolicy,
    MediaAsset,
    ReviewAction,
    TimelineEvent,
    User,
)
from app.models.enums import CaseStatus, Decision, FlagStatus, ReviewActionKind, Role, UploadStatus
from app.schemas.common import (
    CaseDetailOut,
    CaseIn,
    CaseOut,
    EvidenceAttachIn,
    EvidenceItemOut,
    FlagOut,
    FlagPatch,
    PolicyOut,
    ReviewActionIn,
    ReviewActionOut,
    TimelineOut,
)
from app.services import evidence_checks, events

router = APIRouter(tags=["insurance"])

REF_KEYS = ("other_asset_id", "other_animal_id", "other_farm_id", "other_case_id", "other_case_reference")


def flag_out(db: Session, user: User, f: EvidenceFlag) -> FlagOut:
    """Hide identifiers of records on farms the caller cannot see (e.g. another farmer's animal).
    The reviewer still learns THAT a match exists; a platform admin can follow it up."""
    out = FlagOut.model_validate(f)
    d = dict(f.details or {})
    farm_ids = set()
    if d.get("other_farm_id"):
        farm_ids.add(d["other_farm_id"])
    if d.get("other_asset_id"):
        a = db.get(MediaAsset, uuid.UUID(d["other_asset_id"]))
        if a:
            farm_ids.add(str(a.farm_id))
    if d.get("other_case_id"):
        c = db.get(InsuranceCase, uuid.UUID(d["other_case_id"]))
        if c:
            farm_ids.add(str(c.farm_id))
    scope = "write" if user.role == Role.farmer else "insurance"
    visible = all(can_access_farm(db, user, db.get(Farm, uuid.UUID(fid)), scope) for fid in farm_ids if db.get(Farm, uuid.UUID(fid)))
    if not visible:
        for k in REF_KEYS:
            d.pop(k, None)
        d["other_record"] = "outside_your_access"
        out.explanation = out.explanation.split(" in case ")[0].rstrip(".") + "." if "in case" in out.explanation else out.explanation
    out.details = d
    return out



def _case_scope(user: User) -> str:
    return "write" if user.role == Role.farmer else "insurance"


def _get_case(db: Session, user: User, case_id: uuid.UUID) -> InsuranceCase:
    case = db.get(InsuranceCase, case_id)
    if case is None or not can_access_farm(db, user, db.get(Farm, case.farm_id), _case_scope(user)):  # type: ignore[arg-type]
        raise HTTPException(404, "case_not_found")
    return case


def _case_out(db: Session, case: InsuranceCase, cls=CaseOut, **extra):
    a = db.get(Animal, case.animal_id)
    f = db.get(Farm, case.farm_id)
    base = CaseOut.model_validate(case).model_dump()
    base.update(animal_label=f"{a.name or ''} ({a.local_id})".strip(), farm_name=f.name,
                open_flags=db.execute(sa.select(sa.func.count(EvidenceFlag.id)).where(
                    sa.or_(EvidenceFlag.case_id == case.id, EvidenceFlag.animal_id == case.animal_id),
                    EvidenceFlag.status == FlagStatus.open)).scalar() or 0)
    base.update(extra)
    return cls(**base)


@router.post("/insurance/cases", response_model=CaseOut, status_code=201)
def open_case(body: CaseIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role != Role.farmer:
        raise HTTPException(403, "only_farmer_opens_case")
    animal = get_animal_or_404(db, user, body.animal_id, "write")
    if body.policy_id:
        p = db.get(InsurancePolicy, body.policy_id)
        if p is None or p.animal_id != animal.id:
            raise HTTPException(422, "policy_must_belong_to_animal")
    ref = f"MC-{datetime.now(timezone.utc):%y%m}-{secrets.token_hex(3).upper()}"
    case = InsuranceCase(animal_id=animal.id, farm_id=animal.farm_id, opened_by_id=user.id, reference=ref,
                         **body.model_dump(exclude={"animal_id"}))
    db.add(case)
    db.flush()
    events.timeline(db, animal.id, event_type="insurance_case", ref_type="insurance_case", ref_id=case.id,
                    summary={"reference": ref, "case_type": body.case_type.value}, actor_id=user.id)
    audit.record(db, action="case.open", entity_type="insurance_case", entity_id=case.id, actor=user,
                 farm_id=animal.farm_id, details={"reference": ref, "case_type": body.case_type.value})
    db.commit()
    return _case_out(db, case)


@router.get("/insurance/cases", response_model=list[CaseOut])
def list_cases(status: CaseStatus | None = None, animal_id: uuid.UUID | None = None,
               limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = sa.select(InsuranceCase).where(InsuranceCase.farm_id.in_(accessible_farm_ids_query(user, _case_scope(user))))
    if status:
        q = q.where(InsuranceCase.status == status)
    if animal_id:
        q = q.where(InsuranceCase.animal_id == animal_id)
    return [_case_out(db, c) for c in db.execute(q.order_by(InsuranceCase.updated_at.desc())
                                                 .limit(limit).offset(offset)).scalars()]


def _actions_out(db: Session, case: InsuranceCase) -> list[ReviewActionOut]:
    out = []
    for a in db.execute(sa.select(ReviewAction).where(ReviewAction.case_id == case.id)
                        .order_by(ReviewAction.created_at)).scalars():
        u = db.get(User, a.actor_id)
        r = ReviewActionOut.model_validate(a)
        r.actor_name, r.actor_role = (u.full_name, u.role.value) if u else (None, None)
        out.append(r)
    return out


@router.get("/insurance/cases/{case_id}", response_model=CaseDetailOut)
def case_detail(case_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = _get_case(db, user, case_id)
    animal = db.get(Animal, case.animal_id)
    evidence_asset_ids = [e.media_asset_id for e in case.evidence]
    flags = db.execute(sa.select(EvidenceFlag).where(
        sa.or_(EvidenceFlag.case_id == case.id, EvidenceFlag.animal_id == case.animal_id,
               EvidenceFlag.media_asset_id.in_(evidence_asset_ids)))
        .order_by(EvidenceFlag.created_at.desc())).scalars().all()
    reg_media = db.execute(sa.select(MediaAsset).where(
        MediaAsset.animal_id == animal.id, MediaAsset.upload_status == UploadStatus.stored,
        MediaAsset.deleted_at.is_(None)).order_by(MediaAsset.created_at)).scalars().all()
    tl = db.execute(sa.select(TimelineEvent).where(TimelineEvent.animal_id == animal.id)
                    .order_by(TimelineEvent.occurred_at)).scalars().all()
    if user.role != Role.farmer:
        audit.record(db, action="case.view", entity_type="insurance_case", entity_id=case.id, actor=user,
                     farm_id=case.farm_id)
        db.commit()
    health_ok = can_access_farm(db, user, db.get(Farm, case.farm_id), "health")
    from app.models import ModelRun, IdentityQuery, RecordingSession
    from app.services.model_results import serialize
    runs_q = sa.select(ModelRun).join(RecordingSession, ModelRun.recording_id == RecordingSession.id).where(
        RecordingSession.animal_id == case.animal_id, RecordingSession.insurance_case_id.is_not(None))
    runs = db.execute(runs_q.order_by(ModelRun.created_at.desc())).scalars().all()
    return _case_out(
        db, case, CaseDetailOut,
        animal=animal_out(db, animal, user, include_health=health_ok),
        policy=PolicyOut.model_validate(db.get(InsurancePolicy, case.policy_id)) if case.policy_id else None,
        evidence=[EvidenceItemOut(id=e.id, role=e.role.value, note=e.note, added_at=e.added_at,
                                  media=media_out(db.get(MediaAsset, e.media_asset_id), user)) for e in case.evidence],
        flags=[flag_out(db, user, f) for f in flags],
        actions=_actions_out(db, case),
        checklist=evidence_checks.case_checklist(db, case),
        registration_media=[media_out(m, user) for m in reg_media],
        timeline=[TimelineOut.model_validate(t) for t in tl
                  if health_ok or t.event_type in ("registered", "status_change", "insurance_case", "recording_submitted")],
        model_runs=[serialize(db, r, user) for r in runs],
        identity_queries=[serialize(db, r, user).identity for r in runs if r.task == "muzzle_embed" and serialize(db, r, user).identity],
    )


@router.post("/insurance/cases/{case_id}/evidence", response_model=EvidenceItemOut, status_code=201)
def attach_evidence(case_id: uuid.UUID, body: EvidenceAttachIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if user.role != Role.farmer:
        raise HTTPException(403, "only_farmer_adds_evidence")
    case = _get_case(db, user, case_id)
    asset = db.get(MediaAsset, body.media_asset_id)
    if (asset is None or asset.farm_id != case.farm_id or asset.animal_id != case.animal_id
            or asset.upload_status != UploadStatus.stored or asset.deleted_at is not None):
        raise HTTPException(422, "media_not_available")
    if case.status in (CaseStatus.verified, CaseStatus.not_verified, CaseStatus.closed):
        raise HTTPException(409, "case_already_decided")
    if db.execute(sa.select(EvidenceItem.id).where(EvidenceItem.case_id == case.id,
                                                   EvidenceItem.media_asset_id == asset.id)).first():
        raise HTTPException(409, "already_attached")
    item = EvidenceItem(case_id=case.id, media_asset_id=asset.id, role=body.role, note=body.note, added_by_id=user.id)
    db.add(item)
    db.flush()
    evidence_checks.check_case_reuse(db, item)
    if case.status == CaseStatus.evidence_requested:
        case.status = CaseStatus.under_review
    audit.record(db, action="case.evidence_add", entity_type="insurance_case", entity_id=case.id, actor=user,
                 farm_id=case.farm_id, details={"media_asset_id": str(asset.id), "role": body.role.value,
                                                "sha256": asset.sha256})
    db.commit()
    return EvidenceItemOut(id=item.id, role=item.role.value, note=item.note, added_at=item.added_at,
                           media=media_out(asset, user))


@router.post("/insurance/cases/{case_id}/actions", response_model=ReviewActionOut, status_code=201)
def review_action(case_id: uuid.UUID, body: ReviewActionIn, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    if user.role not in (Role.insurer, Role.platform_admin):
        raise HTTPException(403, "only_reviewer")
    case = _get_case(db, user, case_id)
    decided = (CaseStatus.verified, CaseStatus.not_verified, CaseStatus.closed)
    if body.kind in ("request_evidence", "decision") and case.status in decided:
        raise HTTPException(409, "case_already_decided_reopen_first")
    kind = ReviewActionKind(body.kind)
    act = ReviewAction(case_id=case.id, actor_id=user.id, kind=kind, note=body.note)
    farmer_note = None
    if kind == ReviewActionKind.request_evidence:
        if not body.requested_roles and not body.note:
            raise HTTPException(422, "describe_requested_evidence")
        act.requested_roles = [r.value for r in (body.requested_roles or [])]
        case.status = CaseStatus.evidence_requested
        farmer_note = "notif.evidence_requested"
    elif kind == ReviewActionKind.decision:
        if body.decision is None or not body.note:
            raise HTTPException(422, "decision_requires_reason")
        act.decision = body.decision
        case.decision, case.decided_at = body.decision, datetime.now(timezone.utc)
        case.status = {Decision.verified: CaseStatus.verified, Decision.not_verified: CaseStatus.not_verified,
                       Decision.needs_more_information: CaseStatus.evidence_requested}[body.decision]
        case.assigned_reviewer_id = user.id
        farmer_note = "notif.case_decision"
    elif kind == ReviewActionKind.status_change:
        if body.status not in (CaseStatus.under_review, CaseStatus.closed):
            raise HTTPException(422, "use_decision_for_outcomes")
        if not body.note:
            raise HTTPException(422, "status_change_requires_reason")
        if body.status == CaseStatus.under_review and case.status in decided:
            case.decision, case.decided_at = None, None  # reopened: previous decision stays in review history
        case.status = body.status
    db.add(act)
    db.flush()
    if farmer_note:
        events.notify(db, case.opened_by_id, kind="insurance_case", title=farmer_note,
                      params={"reference": case.reference, "decision": body.decision.value if body.decision else None,
                              "roles": act.requested_roles, "note": body.note},
                      link=f"/insurance/{case.id}")
    events.timeline(db, case.animal_id, event_type="insurance_review", ref_type="insurance_case", ref_id=case.id,
                    summary={"kind": kind.value, "decision": body.decision.value if body.decision else None,
                             "reference": case.reference}, actor_id=user.id)
    audit.record(db, action=f"case.{kind.value}", entity_type="insurance_case", entity_id=case.id, actor=user,
                 farm_id=case.farm_id, details=body.model_dump(mode="json"))
    db.commit()
    out = ReviewActionOut.model_validate(act)
    out.actor_name, out.actor_role = user.full_name, user.role.value
    return out


@router.get("/evidence-flags", response_model=list[FlagOut])
def list_flags(status: FlagStatus | None = FlagStatus.open, limit: int = Query(100, ge=1, le=500),
               offset: int = Query(0, ge=0),
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = "write" if user.role == Role.farmer else "insurance"
    q = sa.select(EvidenceFlag).where(EvidenceFlag.farm_id.in_(accessible_farm_ids_query(user, scope)))
    if status:
        q = q.where(EvidenceFlag.status == status)
    return [flag_out(db, user, f) for f in db.execute(q.order_by(EvidenceFlag.created_at.desc())
                                                      .limit(limit).offset(offset)).scalars()]


@router.patch("/evidence-flags/{flag_id}", response_model=FlagOut)
def resolve_flag(flag_id: uuid.UUID, body: FlagPatch, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    if user.role not in (Role.insurer, Role.platform_admin):
        raise HTTPException(403, "only_reviewer")
    f = db.get(EvidenceFlag, flag_id)
    if f is None or not can_access_farm(db, user, db.get(Farm, f.farm_id), "insurance"):
        raise HTTPException(404, "flag_not_found")
    f.status, f.resolution_note = body.status, body.note
    f.resolved_by_id, f.resolved_at = user.id, datetime.now(timezone.utc)
    audit.record(db, action="flag.resolve", entity_type="evidence_flag", entity_id=f.id, actor=user,
                 farm_id=f.farm_id, details={"status": body.status.value, "note": body.note})
    db.commit()
    return flag_out(db, user, f)


@router.get("/insurance/cases/{case_id}/report", response_class=HTMLResponse)
def case_report(case_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    detail = case_detail(case_id, user, db)
    e = html.escape
    ev = "".join(
        f"<tr><td>{e(i.role)}</td><td>{i.added_at:%Y-%m-%d %H:%M}</td><td>{e(i.media.kind.value)}</td>"
        f"<td><code>{e(i.media.sha256 or '')}</code></td><td>{e(str(i.media.client_captured_at or ''))}</td>"
        f"<td>{e(i.media.capture_source or '')}</td></tr>" for i in detail.evidence)
    fl = "".join(f"<tr><td>{e(f.flag_type)}</td><td>{e(f.severity)}</td><td>{e(f.status)}</td>"
                 f"<td>{e(f.explanation)}</td><td>{e(f.resolution_note or '')}</td></tr>" for f in detail.flags)
    ac = "".join(f"<tr><td>{a.created_at:%Y-%m-%d %H:%M}</td><td>{e(a.actor_name or '')} ({e(a.actor_role or '')})</td>"
                 f"<td>{e(a.kind)}</td><td>{e(a.decision or '')}</td><td>{e(a.note or '')}</td></tr>" for a in detail.actions)
    modelrows = "".join(_model_row(r, e) for r in detail.model_runs)
    ids = "".join(f"<li>{e(i.kind.value)} {e(i.value)} — {e(i.verification_status)}</li>" for i in detail.animal.identifiers)
    ck = detail.checklist
    audit.record(db, action="case.export", entity_type="insurance_case", entity_id=case_id, actor=user,
                 farm_id=detail.farm_id)
    db.commit()
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><title>Evidence report {e(detail.reference)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;color:#1c2b20}}table{{border-collapse:collapse;width:100%;margin:8px 0 20px}}
td,th{{border:1px solid #c8d2c9;padding:6px;font-size:12px;text-align:left;vertical-align:top}}th{{background:#eef3ee}}
code{{font-size:10px;word-break:break-all}}.note{{background:#fff8e6;border:1px solid #e8d49a;padding:8px;font-size:12px}}</style></head><body>
<h1>Evidence report — case {e(detail.reference)}</h1>
<p>Type: {e(detail.case_type.value)} · Status: {e(detail.status.value)} · Decision: {e(detail.decision or 'none')} ·
Incident date: {detail.incident_date or '—'} · Farm: {e(detail.farm_name or '')} · Animal: {e(detail.animal_label or '')}
({e(detail.animal.species.value)}, {e(detail.animal.breed or '')})</p>
<ul>{ids or '<li>No identifiers recorded</li>'}</ul>
<p class="note">Anomaly flags are automated observations for human review. They are not findings of fraud.
Identifiers marked "unverified" were entered by the farmer and have not been checked against any government system.
Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.</p>
<h2>Evidence checklist</h2><p>Required: {e(', '.join(ck['required_roles']) or '—')} · Missing: {e(', '.join(ck['missing_roles']) or 'none')}
· Notes: {e(', '.join(ck['consistency_notes']) or 'none')}</p>
<h2>Evidence items (SHA-256 fingerprints)</h2><table><tr><th>Role</th><th>Added</th><th>Kind</th><th>SHA-256</th><th>Captured (phone clock)</th><th>Source</th></tr>{ev or '<tr><td colspan=6>None</td></tr>'}</table>
<h2>Anomaly flags</h2><table><tr><th>Type</th><th>Severity</th><th>Status</th><th>Explanation</th><th>Reviewer note</th></tr>{fl or '<tr><td colspan=5>None</td></tr>'}</table>
<h2>Review history</h2><table><tr><th>When</th><th>Who</th><th>Action</th><th>Decision</th><th>Note</th></tr>{ac or '<tr><td colspan=5>None</td></tr>'}</table>
<h2>Model outputs (decision support only)</h2><p>Model outputs never decide this case. They are shown so a person can weigh them with the evidence above.</p><table><tr><th>Recording / time</th><th>Model</th><th>Status</th><th>Output</th><th>Input quality</th><th>Uncertainty</th><th>Human review</th><th>Limitations</th></tr>{modelrows or '<tr><td colspan=8>None</td></tr>'}</table>
</body></html>""")


_LIMIT_TEXT = {
    "limit.model_decision_support_only": "Decision support only; does not decide a claim or diagnose disease.",
    "limit.lameness_small_training_set": "Lameness model trained on 30 cows; few severe cases.",
    "limit.bcs_domain_gap_parlour_camera": "BCS model trained on parlour-camera images, not phone photos.",
    "limit.muzzle_similarity_not_probability": "Similarity is not a probability and does not establish identity or ownership.",
}


def _model_row(r, e) -> str:
    """One auditable row per model run. Never includes embeddings."""
    model = f"{r.model.name} {r.model.version}<br><small>sha256 {r.model.sha256[:16]}…</small>" if r.model else "n/a"
    o = r.output or {}
    if r.task == "lameness" and "gait_score" in o:
        out = f"gait score {o['gait_score']} / 5 ({e(str(o.get('category')))})<br><small>{e(str(o.get('scale', '')))}</small>"
    elif r.task == "bcs" and "bcs" in o:
        out = f"BCS {o['bcs']} / 5<br><small>{e(str(o.get('scale', '')))}</small>"
    elif r.task == "muzzle_embed":
        out = "muzzle embedding (not shown)"
    else:
        out = e(r.failure_reason or "no value produced")
    q = r.quality or {}
    flat = []
    for c in q.get("checks", []) or []:  # BCS nests per-image checks: {"image": i, "checks": [...]}
        if isinstance(c, dict) and isinstance(c.get("checks"), list):
            flat += [dict(x, name=f"image{c.get('image')}.{x.get('name')}") for x in c["checks"] if isinstance(x, dict)]
        elif isinstance(c, dict):
            flat.append(c)
    checks = "; ".join(f"{c.get('name')}={c.get('value')}{'' if c.get('passed') else ' ✗'}" for c in flat)
    quality = f"{e(str(q.get('decision', 'n/a')))}{(' — ' + e(str(q['reason']))) if q.get('reason') else ''}<br><small>{e(checks)}</small>"
    u = r.uncertainty or {}
    unc = e(f"80% interval {u['interval_80'][0]}–{u['interval_80'][1]}") if isinstance(u.get("interval_80"), list) else e(str(u.get("note", "")))
    review = "".join(f"vet correction: {e(str(c.value))} — {e(str(getattr(c, 'note', '') or ''))}<br>" for c in (r.corrections or []))
    if r.identity:
        i = r.identity
        review += (f"identity: {e(i.status)}, {len(i.candidates)} candidate(s) shown for review; human decision: "
                   f"{e(i.decision)}{(' — ' + e(i.decision_note)) if i.decision_note else ''}")
    lim = "<br>".join(e(_LIMIT_TEXT.get(x, x)) for x in r.limitations)
    return (f"<tr><td>{e(str(r.recording_id))[:8]}<br><small>{r.created_at:%Y-%m-%d %H:%M}</small></td><td>{model}</td>"
            f"<td>{e(r.status)}</td><td>{out}</td><td>{quality}</td><td>{unc}</td><td>{review or 'none'}</td><td>{lim}</td></tr>")
