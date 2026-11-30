"""Weather providers and the heat-stress advisory (owner: Member 3).

* ``open-meteo``: free API https://api.open-meteo.com — NON-COMMERCIAL use only; refused in production.
* ``open-meteo-customer``: a paid Open-Meteo plan (``customer-api.open-meteo.com`` + ``apikey``). Same
  response format. Data is CC BY 4.0: the attribution string is stored with every observation and shown
  next to the data in the app.
* ``demo``: deterministic synthetic values for offline demos. Always stored with ``is_demo=True`` and
  shown to users as demonstration data; refused in production.
* ``disabled``: no provider contracted; advisories report the service as unavailable.

Calls are bounded (10 s), cached per farm for ``MC_WEATHER_CACHE_MINUTES``, and a provider failure never
deletes the last stored advisory. The API key travels in the query string as the provider requires, so
URL-logging libraries are silenced (app/core/logging.py) and errors never include the URL.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Animal, EnvironmentalAlert, Farm, WeatherObservation
from app.models.enums import AnimalStatus, RiskLevel
from app.services import events, thi

LEVEL_ORDER = [RiskLevel.low, RiskLevel.elevated, RiskLevel.high, RiskLevel.severe]


class WeatherUnavailable(Exception):
    pass


ATTRIBUTION = "Weather data: Open-Meteo.com (CC BY 4.0)"


def fetch_open_meteo(lat: float, lon: float, customer: bool = False) -> dict:
    s = get_settings()
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m",
        "hourly": "temperature_2m,relative_humidity_2m",
        "forecast_days": 2,
        "timezone": "UTC",
    }
    url = s.open_meteo_base_url
    if customer:
        if not s.weather_api_key:
            raise WeatherUnavailable("open-meteo-customer: api key not configured")
        url, params["apikey"] = s.open_meteo_customer_url, s.weather_api_key
    try:
        r = httpx.get(url, params=params, timeout=10.0)
        r.raise_for_status()
        data = r.json()
        cur = data["current"]
        hourly = data["hourly"]
        forecast = [
            {"time": t + "Z" if not t.endswith("Z") else t, "temperature_c": tc, "relative_humidity": rh}
            for t, tc, rh in zip(hourly["time"], hourly["temperature_2m"], hourly["relative_humidity_2m"])
            if tc is not None and rh is not None
        ]
        return {
            "provider": "open-meteo-customer" if customer else "open-meteo",
            "is_demo": False,
            "observed_at": datetime.fromisoformat(cur["time"]).replace(tzinfo=timezone.utc),
            "temperature_c": float(cur["temperature_2m"]),
            "relative_humidity": float(cur["relative_humidity_2m"]),
            "forecast": forecast,
            "attribution": ATTRIBUTION,
        }
    except httpx.HTTPStatusError as e:  # message would contain the URL (and key): keep only the status
        raise WeatherUnavailable(f"open-meteo: HTTP {e.response.status_code}") from None
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
        raise WeatherUnavailable(f"open-meteo: {e.__class__.__name__}") from None


def demo_weather(lat: float, lon: float, now: datetime | None = None) -> dict:
    """Synthetic diurnal curve typical of a Tamil Nadu pre-monsoon day. Clearly labelled as demo data."""
    now = (now or datetime.now(timezone.utc)).replace(minute=0, second=0, microsecond=0)

    def at(t: datetime) -> tuple[float, float]:
        local_h = (t.hour + 5.5) % 24  # IST
        temp = 31.0 + 6.0 * math.sin((local_h - 9) / 24 * 2 * math.pi)
        rh = 62.0 - 18.0 * math.sin((local_h - 9) / 24 * 2 * math.pi)
        return round(temp, 1), round(rh, 0)

    t0, rh0 = at(now)
    forecast = []
    for h in range(48):
        t = now + timedelta(hours=h)
        tc, rh = at(t)
        forecast.append({"time": t.isoformat().replace("+00:00", "Z"), "temperature_c": tc, "relative_humidity": rh})
    return {
        "provider": "demo",
        "is_demo": True,
        "observed_at": now,
        "temperature_c": t0,
        "relative_humidity": rh0,
        "forecast": forecast,
        "attribution": "DEMONSTRATION DATA — not real weather",
    }


def get_weather(lat: float, lon: float, provider: str | None = None) -> dict:
    s = get_settings()
    provider = provider or s.weather_provider
    if s.env == "production" and provider in ("demo", "open-meteo"):
        raise WeatherUnavailable(f"{provider}: not permitted in production")
    if provider == "demo":
        return demo_weather(lat, lon)
    if provider == "disabled":
        raise WeatherUnavailable("weather: no provider configured")
    if provider == "open-meteo-customer":
        return fetch_open_meteo(lat, lon, customer=True)
    if provider == "open-meteo":
        return fetch_open_meteo(lat, lon)
    raise WeatherUnavailable("weather: unknown provider")


def _species_groups(db: Session, farm: Farm) -> list[str]:
    rows = db.execute(
        sa.select(Animal.species, Animal.breed).where(Animal.farm_id == farm.id, Animal.status == AnimalStatus.active)
    ).all()
    groups = sorted({thi.group_for(sp.value, br) for sp, br in rows})
    return groups or ["crossbred_cattle"]


def assess_farm(db: Session, farm: Farm, provider: str | None = None, actor=None) -> dict:
    """Fetch (or reuse cached) weather, compute THI per species group, store advisory, notify on high risk.

    Raises WeatherUnavailable without touching stored records if the provider fails.
    """
    if farm.latitude is None or farm.longitude is None:
        raise WeatherUnavailable("farm_location_missing")
    s = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=s.weather_cache_minutes)
    wanted_provider = provider or s.weather_provider
    obs = db.execute(
        sa.select(WeatherObservation)
        .where(WeatherObservation.farm_id == farm.id, WeatherObservation.fetched_at >= cutoff,
               WeatherObservation.provider == wanted_provider)
        .order_by(WeatherObservation.fetched_at.desc())
        .limit(1)
    ).scalar()
    reused = obs is not None
    if obs is None:
        w = get_weather(farm.latitude, farm.longitude, wanted_provider)
        obs = WeatherObservation(farm_id=farm.id, latitude=farm.latitude, longitude=farm.longitude, **w)
        db.add(obs)
        db.flush()

    now = datetime.now(timezone.utc)
    upcoming = []
    for f in obs.forecast:
        t = datetime.fromisoformat(f["time"].replace("Z", "+00:00"))
        if now - timedelta(hours=1) <= t <= now + timedelta(hours=24):
            upcoming.append((t, thi.thi_nrc1971(f["temperature_c"], f["relative_humidity"]), f))

    current_thi = thi.thi_nrc1971(obs.temperature_c, obs.relative_humidity)
    alerts = []
    if reused:
        alerts = list(
            db.execute(
                sa.select(EnvironmentalAlert).where(EnvironmentalAlert.weather_observation_id == obs.id)
            ).scalars()
        )
    if not alerts:
        for group in _species_groups(db, farm):
            ts = thi.THRESHOLDS[group]
            cur_level = ts.level(current_thi)
            peak_t, peak_thi, peak_f = max(upcoming, key=lambda x: x[1]) if upcoming else (None, current_thi, None)
            peak_level = ts.level(peak_thi)
            worst = max(cur_level, peak_level, key=LEVEL_ORDER.index)
            reasons = [
                {"key": "heat.reason.current", "thi": current_thi, "temperature_c": obs.temperature_c,
                 "relative_humidity": obs.relative_humidity, "level": cur_level.value},
            ]
            if peak_f is not None:
                reasons.append({"key": "heat.reason.peak", "thi": peak_thi, "time": peak_t.isoformat(),
                                "temperature_c": peak_f["temperature_c"],
                                "relative_humidity": peak_f["relative_humidity"], "level": peak_level.value})
            alert = EnvironmentalAlert(
                farm_id=farm.id, weather_observation_id=obs.id, species_group=group,
                current_thi=current_thi, current_level=cur_level, peak_thi=peak_thi, peak_level=peak_level,
                peak_time=peak_t, threshold_set=ts.id, reasons=reasons, actions=thi.ACTIONS[worst],
            )
            db.add(alert)
            alerts.append(alert)
        db.flush()
        worst_alert = max(alerts, key=lambda a: LEVEL_ORDER.index(max(a.current_level, a.peak_level, key=LEVEL_ORDER.index)))
        worst_level = max(worst_alert.current_level, worst_alert.peak_level, key=LEVEL_ORDER.index)
        if worst_level in (RiskLevel.high, RiskLevel.severe):
            events.notify(db, farm.owner_id, kind="heat_alert", title="notif.heat_alert",
                          params={"farm": farm.name, "level": worst_level.value, "thi": worst_alert.peak_thi,
                                  "demo": obs.is_demo},
                          link=f"/environment?farm={farm.id}")

    return {"observation": obs, "alerts": alerts, "reused_cached": reused}


def latest_for_farm(db: Session, farm_id: uuid.UUID) -> tuple[WeatherObservation | None, list[EnvironmentalAlert]]:
    obs = db.execute(
        sa.select(WeatherObservation).where(WeatherObservation.farm_id == farm_id)
        .order_by(WeatherObservation.fetched_at.desc()).limit(1)
    ).scalar()
    if obs is None:
        return None, []
    alerts = list(db.execute(sa.select(EnvironmentalAlert).where(EnvironmentalAlert.weather_observation_id == obs.id)).scalars())
    return obs, alerts
