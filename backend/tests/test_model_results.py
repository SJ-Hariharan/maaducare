"""Contract-focused unit checks for model result service routing and recommendation keys."""
from types import SimpleNamespace
from app.services.model_results import next_step


def test_next_step_categories_and_boundaries():
    for task, category, expected in [("lameness", "no_concern", "next.lameness.no_concern"),
        ("lameness", "possible_concern", "next.lameness.possible_concern"),
        ("lameness", "likely_lame", "next.lameness.likely_lame")]:
        assert next_step(SimpleNamespace(status="ok", task=task, output={"category": category})) == expected
    assert next_step(SimpleNamespace(status="ok", task="bcs", output={"bcs": 2.74})) == "next.bcs.low"
    assert next_step(SimpleNamespace(status="ok", task="bcs", output={"bcs": 2.75})) == "next.bcs.ok"
    assert next_step(SimpleNamespace(status="ok", task="bcs", output={"bcs": 4.0})) == "next.bcs.ok"
    assert next_step(SimpleNamespace(status="ok", task="bcs", output={"bcs": 4.01})) == "next.bcs.high"


def test_next_step_non_results_and_identity_gallery():
    assert next_step(SimpleNamespace(status="abstained", task="bcs", output=None)) == "next.bcs.abstained"
    assert next_step(SimpleNamespace(status="not_run", task="lameness", output=None)) == "next.lameness.not_run"
    assert next_step(SimpleNamespace(status="error", task="muzzle_embed", output=None)) == "next.model.error"
    base = SimpleNamespace(status="ok", task="muzzle_embed", output={}, _identity_query=None)
    assert next_step(base) == "next.identity.candidates"
    base._identity_query = SimpleNamespace(status="no_enrolment")
    assert next_step(base) == "next.identity.no_enrolment"
    base._identity_query = SimpleNamespace(status="duplicate_of_enrolled_image")
    assert next_step(base) == "next.identity.duplicate"
