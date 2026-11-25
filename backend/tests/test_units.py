"""Pure-function tests: triage rules, THI, perceptual hash, magic-byte sniffing."""
import pytest

from app.models.enums import RiskLevel
from app.services import media, thi, triage
from tests.conftest import textured_image


def test_triage_no_signs_is_monitor():
    r = triage.assess({})
    assert r["level"] == "monitor"
    assert r["recommendations"] == ["advice.no_observations_entered"]
    assert "limit.not_a_diagnosis" in r["limitations"]


def test_triage_normal_signs_monitor():
    r = triage.assess({"appetite": "normal", "gait": "normal", "temperature_c": 38.6})
    assert r["level"] == "monitor" and r["fired_rules"] == []
    assert r["recommendations"] == ["advice.no_concerning_signs"]


def test_triage_abnormal_milk_contact_vet_not_diagnosis():
    r = triage.assess({"milk_appearance": "clots_flakes"})
    assert r["level"] == "contact_vet"
    assert [x["id"] for x in r["fired_rules"]] == ["V1"]
    assert r["fired_rules"][0]["inputs"] == {"milk_appearance": "clots_flakes"}
    assert "limit.mastitis_needs_vet_and_milk_test" in r["limitations"]


def test_triage_udder_with_fever_is_urgent():
    r = triage.assess({"udder_swelling": "hard_hot_painful", "temperature_c": 40.2})
    assert r["level"] == "urgent"
    assert "U6" in [x["id"] for x in r["fired_rules"]]


@pytest.mark.parametrize("obs,level", [
    ({"behaviour": "down_unable_to_rise"}, "urgent"),
    ({"temperature_c": 41.2}, "urgent"),
    ({"temperature_c": 36.9}, "urgent"),
    ({"temperature_c": 39.8}, "contact_vet"),
    ({"gait": "limping"}, "contact_vet"),
    ({"gait": "uneven"}, "monitor"),
    ({"appetite": "reduced"}, "monitor"),
    ({"wounds": "deep_or_bleeding"}, "urgent"),
])
def test_triage_levels(obs, level):
    assert triage.assess(obs)["level"] == level


def test_triage_three_vet_signs_escalate():
    r = triage.assess({"gait": "limping", "skin_coat": "lumps_nodules", "milk_yield_change": "sharp_drop"})
    assert r["level"] == "urgent"
    assert r["fired_rules"][-1]["id"] == "ESC1"


def test_thi_formula_matches_hand_calculation():
    # (1.8*35+32) - (0.55-0.0055*50)*(1.8*35-26) = 95 - 0.275*37 = 84.825
    assert thi.thi_nrc1971(35, 50) == pytest.approx(84.8, abs=0.05)
    assert thi.thi_nrc1971(20, 40) < 68


def test_thi_levels_per_group():
    assert thi.THRESHOLDS["crossbred_cattle"].level(70) == RiskLevel.elevated
    assert thi.THRESHOLDS["indigenous_cattle"].level(70) == RiskLevel.low
    assert thi.THRESHOLDS["buffalo"].level(76) == RiskLevel.high
    assert thi.THRESHOLDS["buffalo"].level(81) == RiskLevel.severe


def test_species_group_mapping():
    assert thi.group_for("buffalo", "Murrah") == "buffalo"
    assert thi.group_for("cattle", "Gir") == "indigenous_cattle"
    assert thi.group_for("cattle", "HF cross") == "crossbred_cattle"
    assert thi.group_for("cattle", None) == "crossbred_cattle"


def test_phash_near_and_far():
    import cv2

    a = textured_image(1)
    a2 = cv2.resize(a, (400, 300))
    b = textured_image(2)
    assert media.hamming(media.phash(a), media.phash(a2)) <= 6
    assert media.hamming(media.phash(a), media.phash(b)) > 16


def test_sniff_magic_bytes():
    assert media.sniff(b"\xff\xd8\xff\xe0" + b"0" * 20) == "image/jpeg"
    assert media.sniff(b"\x1a\x45\xdf\xa3" + b"0" * 20) == "video/webm"
    assert media.sniff(b"\x00\x00\x00\x18ftypisom" + b"0" * 10) == "video/mp4"
    assert media.sniff(b"\x00\x00\x00\x18ftypheic" + b"0" * 10) == "image/heic"
    assert media.sniff(b"#!/bin/sh\nrm -rf /") is None
