"""Transparent rule-based health triage (owner: Member 2, rules reviewed with a veterinarian).

This is referral guidance, NOT a diagnosis. Each rule is a plain predicate over farmer/vet-reported
observations; the output lists exactly which rules fired and why. Rule parameters (e.g. the 39.5 °C fever
cut-off) are team-chosen field heuristics and MUST be reviewed by a veterinarian before field use —
see docs/KNOWN_LIMITATIONS.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.models.enums import TriageLevel

ENGINE_VERSION = "triage-rules-1.0"

FEVER_C = 39.5  # contact vet at/above
HIGH_FEVER_C = 41.0  # urgent at/above
LOW_TEMP_C = 37.5  # urgent below (possible hypothermia / shock); thermometer error is possible

ORDER = {TriageLevel.monitor: 0, TriageLevel.contact_vet: 1, TriageLevel.urgent: 2}


@dataclass(frozen=True)
class Rule:
    id: str
    level: TriageLevel
    reason_key: str
    inputs: tuple[str, ...]
    when: Callable[[dict], bool]
    advice_key: str


def _t(o: dict) -> float | None:
    v = o.get("temperature_c")
    return float(v) if v is not None else None


def _abnormal_milk(o: dict) -> bool:
    return o.get("milk_appearance") in {"clots_flakes", "watery", "blood", "pus"}


def _udder(o: dict) -> bool:
    return o.get("udder_swelling") in {"one_quarter", "multiple", "hard_hot_painful"}


def _systemic(o: dict) -> bool:
    t = _t(o)
    return (t is not None and t >= FEVER_C) or o.get("appetite") == "not_eating" or o.get("behaviour") == "dull"


RULES: list[Rule] = [
    Rule("U1", TriageLevel.urgent, "rule.down_cannot_rise", ("behaviour", "gait"),
         lambda o: o.get("behaviour") == "down_unable_to_rise" or o.get("gait") == "cannot_walk", "advice.call_vet_now"),
    Rule("U2", TriageLevel.urgent, "rule.laboured_breathing", ("breathing",),
         lambda o: o.get("breathing") == "laboured", "advice.call_vet_now"),
    Rule("U3", TriageLevel.urgent, "rule.very_high_temperature", ("temperature_c",),
         lambda o: (_t(o) or 0) >= HIGH_FEVER_C, "advice.call_vet_now"),
    Rule("U4", TriageLevel.urgent, "rule.low_temperature", ("temperature_c",),
         lambda o: _t(o) is not None and _t(o) < LOW_TEMP_C, "advice.recheck_temp_call_vet"),
    Rule("U5", TriageLevel.urgent, "rule.deep_wound", ("wounds",),
         lambda o: o.get("wounds") == "deep_or_bleeding", "advice.control_bleeding_call_vet"),
    Rule("U6", TriageLevel.urgent, "rule.udder_signs_with_systemic_signs",
         ("udder_swelling", "milk_appearance", "temperature_c", "appetite", "behaviour"),
         lambda o: (_udder(o) or _abnormal_milk(o)) and _systemic(o), "advice.udder_urgent"),
    Rule("U7", TriageLevel.urgent, "rule.not_eating_with_fever_or_dull", ("appetite", "temperature_c", "behaviour"),
         lambda o: o.get("appetite") == "not_eating" and ((_t(o) or 0) >= FEVER_C or o.get("behaviour") == "dull"),
         "advice.call_vet_now"),
    Rule("V1", TriageLevel.contact_vet, "rule.abnormal_milk", ("milk_appearance",),
         _abnormal_milk, "advice.udder_vet_test"),
    Rule("V2", TriageLevel.contact_vet, "rule.udder_swelling", ("udder_swelling",), _udder, "advice.udder_vet_test"),
    Rule("V3", TriageLevel.contact_vet, "rule.fever", ("temperature_c",),
         lambda o: _t(o) is not None and FEVER_C <= _t(o) < HIGH_FEVER_C, "advice.contact_vet_today"),
    Rule("V4", TriageLevel.contact_vet, "rule.limping", ("gait",),
         lambda o: o.get("gait") in {"limping", "severe_limp"}, "advice.lameness_vet"),
    Rule("V5", TriageLevel.contact_vet, "rule.not_eating", ("appetite",),
         lambda o: o.get("appetite") == "not_eating", "advice.contact_vet_today"),
    Rule("V6", TriageLevel.contact_vet, "rule.sharp_milk_drop", ("milk_yield_change",),
         lambda o: o.get("milk_yield_change") == "sharp_drop", "advice.contact_vet_today"),
    Rule("V7", TriageLevel.contact_vet, "rule.foul_discharge", ("discharge",),
         lambda o: o.get("discharge") == "foul_smelling", "advice.contact_vet_today"),
    Rule("V8", TriageLevel.contact_vet, "rule.skin_nodules", ("skin_coat",),
         lambda o: o.get("skin_coat") == "lumps_nodules", "advice.isolate_contact_vet"),
    Rule("V9", TriageLevel.contact_vet, "rule.fast_breathing", ("breathing",),
         lambda o: o.get("breathing") == "fast", "advice.shade_water_contact_vet"),
    Rule("M1", TriageLevel.monitor, "rule.reduced_appetite", ("appetite",),
         lambda o: o.get("appetite") == "reduced", "advice.monitor_24h"),
    Rule("M2", TriageLevel.monitor, "rule.slight_milk_drop", ("milk_yield_change",),
         lambda o: o.get("milk_yield_change") == "slight_drop", "advice.monitor_24h"),
    Rule("M3", TriageLevel.monitor, "rule.uneven_gait", ("gait",),
         lambda o: o.get("gait") == "uneven", "advice.check_hooves_record_walk"),
    Rule("M4", TriageLevel.monitor, "rule.minor_wound", ("wounds",),
         lambda o: o.get("wounds") == "minor", "advice.clean_wound_monitor"),
    Rule("M5", TriageLevel.monitor, "rule.behaviour_change", ("behaviour",),
         lambda o: o.get("behaviour") in {"dull", "restless"}, "advice.monitor_24h"),
    Rule("M6", TriageLevel.monitor, "rule.discharge", ("discharge",),
         lambda o: o.get("discharge") in {"nasal", "eye", "vaginal"}, "advice.monitor_24h"),
    Rule("M7", TriageLevel.monitor, "rule.skin_coat", ("skin_coat",),
         lambda o: o.get("skin_coat") in {"hair_loss", "ticks"}, "advice.monitor_ask_vet_at_visit"),
]

OBSERVATION_FIELDS = (
    "appetite", "milk_yield_change", "behaviour", "udder_swelling", "milk_appearance", "gait",
    "wounds", "discharge", "skin_coat", "breathing", "temperature_c",
)

LIMITATIONS = [
    "limit.not_a_diagnosis",
    "limit.based_on_reported_signs_only",
    "limit.mastitis_needs_vet_and_milk_test",
    "limit.temperature_rectal_adult",
    "limit.rules_need_vet_review",
    "limit.if_in_doubt_call_vet",
]


def assess(observation: dict) -> dict:
    """Return the structured assessment for one observation (pure function — easy to unit-test)."""
    inputs = {k: observation.get(k) for k in OBSERVATION_FIELDS if observation.get(k) not in (None, "")}
    fired = [r for r in RULES if r.when(observation)]

    level = TriageLevel.monitor
    for r in fired:
        if ORDER[r.level] > ORDER[level]:
            level = r.level

    escalated = False
    vet_rules = [r for r in fired if r.level == TriageLevel.contact_vet]
    if level == TriageLevel.contact_vet and len(vet_rules) >= 3:
        level, escalated = TriageLevel.urgent, True

    fired_out = [
        {"id": r.id, "level": r.level.value, "reason_key": r.reason_key,
         "inputs": {k: inputs.get(k) for k in r.inputs if k in inputs}}
        for r in fired
    ]
    if escalated:
        fired_out.append({"id": "ESC1", "level": "urgent", "reason_key": "rule.multiple_signs", "inputs": {}})

    recommendations: list[str] = []
    for r in sorted(fired, key=lambda r: -ORDER[r.level]):
        if r.advice_key not in recommendations:
            recommendations.append(r.advice_key)
    if escalated:
        recommendations.insert(0, "advice.call_vet_now")
    if not fired:
        recommendations = ["advice.no_concerning_signs" if inputs else "advice.no_observations_entered"]

    return {
        "level": level.value,
        "engine_version": ENGINE_VERSION,
        "fired_rules": fired_out,
        "inputs_used": inputs,
        "recommendations": recommendations,
        "limitations": LIMITATIONS,
    }
