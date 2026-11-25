from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, get_farm_or_404
from app.models import EnvironmentalAlert, User, WeatherObservation
from app.schemas.common import AlertOut, EnvironmentOut, WeatherOut
from app.services import thi, weather

router = APIRouter(tags=["environment"])

DISCLAIMERS = ["heat.disclaimer.regional_not_shed", "heat.disclaimer.not_body_temperature",
               "heat.disclaimer.thresholds_vary", "heat.disclaimer.no_disease_prediction"]


def _env_out(farm_id, obs, alerts, error=None) -> EnvironmentOut:
    forecast = []
    age = None
    if obs is not None:
        now = datetime.now(timezone.utc)
        fetched = obs.fetched_at if obs.fetched_at.tzinfo else obs.fetched_at.replace(tzinfo=timezone.utc)
        age = round((now - fetched).total_seconds() / 60, 1)
        for f in obs.forecast:
            t = datetime.fromisoformat(f["time"].replace("Z", "+00:00"))
            if t >= now.replace(minute=0, second=0, microsecond=0):
                forecast.append({"time": f["time"], "temperature_c": f["temperature_c"],
                                 "relative_humidity": f["relative_humidity"],
                                 "thi": thi.thi_nrc1971(f["temperature_c"], f["relative_humidity"])})
        forecast = forecast[:24]
    return EnvironmentOut(
        farm_id=farm_id, weather=WeatherOut.model_validate(obs) if obs else None,
        alerts=[AlertOut.model_validate(a) for a in alerts], forecast_thi=forecast, data_age_minutes=age,
        thresholds={k: {"id": v.id, "elevated": v.elevated, "high": v.high, "severe": v.severe,
                        "source": v.source, "note": v.note} for k, v in thi.THRESHOLDS.items()},
        disclaimer_keys=DISCLAIMERS, error=error,
    )


@router.get("/farms/{farm_id}/environment", response_model=EnvironmentOut)
def get_environment(farm_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "environment")
    obs, alerts = weather.latest_for_farm(db, farm.id)
    return _env_out(farm.id, obs, alerts)


@router.post("/farms/{farm_id}/environment/refresh", response_model=EnvironmentOut)
def refresh_environment(farm_id: uuid.UUID, provider: Literal["open-meteo", "demo"] | None = Query(None),
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Bounded (10 s timeout) provider call. On failure, the last stored advisory is returned with an error
    field — existing records are never discarded."""
    farm = get_farm_or_404(db, user, farm_id, "environment")
    if provider == "demo" and user.role.value != "farmer":
        raise HTTPException(403, "demo_weather_only_for_farm_owner")
    try:
        res = weather.assess_farm(db, farm, provider=provider, actor=user)
        db.commit()
        return _env_out(farm.id, res["observation"], res["alerts"])
    except weather.WeatherUnavailable as e:
        db.rollback()
        obs, alerts = weather.latest_for_farm(db, farm.id)
        return _env_out(farm.id, obs, alerts, error=str(e).split(":")[0] if "farm_location" in str(e) else "weather_service_unavailable")


@router.get("/farms/{farm_id}/environment/history", response_model=list[AlertOut])
def environment_history(farm_id: uuid.UUID, limit: int = Query(30, ge=1, le=200), user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "environment")
    return db.execute(sa.select(EnvironmentalAlert).where(EnvironmentalAlert.farm_id == farm.id)
                      .order_by(EnvironmentalAlert.created_at.desc()).limit(limit)).scalars().all()


__all__ = ["router", "WeatherObservation"]
