"""Temperature-Humidity Index and sourced risk thresholds (owner: Member 3 — Environmental).

Formula: NRC (1971) as given in Bohmanova, Misztal & Cole (2007), J. Dairy Sci. 90:1947–1956:
    THI = (1.8·T + 32) − (0.55 − 0.0055·RH) · (1.8·T − 26)        T in °C, RH in %

THI was designed as a general weather index, not from animal data, and category boundaries differ
across studies, breeds and outcomes (milk yield vs fertility). Thresholds below are pinned, versioned
and cited so they can be replaced after local validation. They apply to REGIONAL weather, not the
microclimate inside a particular shed, and say nothing about an individual animal's body temperature.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.models.enums import RiskLevel


def thi_nrc1971(temp_c: float, rh_percent: float) -> float:
    rh = max(0.0, min(100.0, rh_percent))
    return round((1.8 * temp_c + 32) - (0.55 - 0.0055 * rh) * (1.8 * temp_c - 26), 1)


@dataclass(frozen=True)
class ThresholdSet:
    id: str
    group: str
    # Lower bounds for elevated / high / severe.
    elevated: float
    high: float
    severe: float
    source: str
    note: str

    def level(self, thi: float) -> RiskLevel:
        if thi >= self.severe:
            return RiskLevel.severe
        if thi >= self.high:
            return RiskLevel.high
        if thi >= self.elevated:
            return RiskLevel.elevated
        return RiskLevel.low


THRESHOLDS: dict[str, ThresholdSet] = {
    "crossbred_cattle": ThresholdSet(
        id="zimbelman2009-v1", group="crossbred_cattle", elevated=68, high=72, severe=80,
        source="Zimbelman et al. (2009) — stress threshold THI 68 for high-producing lactating cows; "
               "72–79 mild-moderate, ≥80 moderate-severe (as summarised in later reviews).",
        note="Derived from high-yielding Holstein cows; crossbred cows in India may differ.",
    ),
    "indigenous_cattle": ThresholdSet(
        id="armstrong1994-v1", group="indigenous_cattle", elevated=72, high=80, severe=90,
        source="Armstrong (1994), J. Dairy Sci. 77:2044–2050 — <72 no stress, 72–79 mild, 80–89 moderate, ≥90 severe "
               "(boundaries as cited in secondary reviews).",
        note="No validated Bos indicus-specific scale was found; this older cattle scale is used as a conservative proxy.",
    ),
    "buffalo": ThresholdSet(
        id="dash2016-buffalo-v1", group="buffalo", elevated=72, high=75, severe=80,
        source="Dash et al. (2016), Vet. World 9:235–244 — fertility declines above THI 75 in buffaloes; "
               "milk-yield effects reported from ~72; ≥80 reported as severe/critical in buffalo studies.",
        note="Buffalo have fewer sweat glands and dark skin; shade and wallowing/water access matter strongly.",
    ),
}


def group_for(species: str, breed: str | None) -> str:
    if species == "buffalo":
        return "buffalo"
    b = (breed or "").lower()
    indigenous = ("gir", "sahiwal", "kangayam", "tharparkar", "red sindhi", "rathi", "ongole", "hallikar",
                  "umblachery", "bargur", "pulikulam", "kankrej", "hariana", "deoni", "malnad", "vechur", "desi")
    if any(x in b for x in indigenous):
        return "indigenous_cattle"
    return "crossbred_cattle"


ACTIONS = {
    RiskLevel.low: ["heat.action.normal_water"],
    RiskLevel.elevated: ["heat.action.shade", "heat.action.water_ad_lib", "heat.action.feed_cool_hours"],
    RiskLevel.high: ["heat.action.shade", "heat.action.water_ad_lib", "heat.action.feed_cool_hours",
                     "heat.action.wet_body_fans", "heat.action.no_transport_midday"],
    RiskLevel.severe: ["heat.action.shade", "heat.action.water_ad_lib", "heat.action.wet_body_fans",
                       "heat.action.no_transport_midday", "heat.action.watch_panting_call_vet"],
}
