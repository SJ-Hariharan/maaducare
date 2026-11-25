"""Small helpers that write notifications and animal timeline entries."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Notification, TimelineEvent


def notify(db: Session, user_id: uuid.UUID, *, kind: str, title: str, params: dict | None = None,
           link: str | None = None) -> Notification:
    n = Notification(user_id=user_id, kind=kind, title=title, params=params or {}, link=link)
    db.add(n)
    return n


def timeline(db: Session, animal_id: uuid.UUID, *, event_type: str, ref_type: str, ref_id: uuid.UUID,
             summary: dict | None = None, actor_id: uuid.UUID | None = None,
             occurred_at: datetime | None = None) -> TimelineEvent:
    ev = TimelineEvent(animal_id=animal_id, event_type=event_type, ref_type=ref_type, ref_id=ref_id,
                       summary=summary or {}, actor_id=actor_id)
    if occurred_at is not None:
        ev.occurred_at = occurred_at
    db.add(ev)
    return ev
