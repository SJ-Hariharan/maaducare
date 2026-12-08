# Model integration contract (v1, 2026-12-07)

Binding interface between the ML/inference work (lead), the backend package (Codex M) and the UI package (Codex U).
Change only with the lead's agreement.

## 1. Where inference runs
- All decoding and model inference run **inside the media sandbox** (`app/sandbox/`, no network, no secrets, rlimits;
  a separate container in production). The API process never imports `onnxruntime`, `cv2` decode or model code.
- Runtime: **ONNX Runtime (CPU)** + NumPy + OpenCV inside the sandbox. PyTorch is used only offline (training
  notebooks), never in the app.
- Model files live outside Git in `MC_MODEL_DIR` (default `backend/var/models`, mounted read-only at `/models` in the
  sandbox container). `ml/registry.json` (committed) lists every artifact with its version, sha256, size, licence and
  model card. `python -m app.cli models-verify` checks the files against the registry. A model whose file is missing or
  whose hash mismatches is **disabled**: its module reports `not_run` with reason `model_unavailable`, never a guess.

## 2. Sandbox request / response
The worker adds to `request.json`:
```json
{"tasks": ["lameness" | "muzzle_embed" | "bcs"], "model_dir": "/models", "registry": {...registry.json...}}
```
The sandbox adds to `out/result.json` under `"models"` one object per task:
```json
{
  "task": "lameness",                    // lameness | muzzle_embed | bcs
  "status": "ok" | "abstained" | "not_run" | "error",
  "model": {"name": "mc-lameness", "version": "1.0.0", "sha256": "…"},
  "quality": {                           // input-quality decision, always present when status != not_run
    "decision": "accepted" | "rejected",
    "checks": [{"id": "single_animal", "passed": true, "value": 0.93, "requirement": ">= 0.8"}],
    "reason": null | "multiple_animals" | "not_side_view" | "not_walking" | "too_short" | "too_dark" | "blurry"
              | "no_animal" | "muzzle_not_centred" | "not_rear_top_view" | "corrupt_media"
  },
  "output": { … task-specific, see §3 … },   // null when abstained / not_run / error
  "uncertainty": { … task-specific … },
  "timing_ms": 1234,
  "error": null | "short machine-readable code"
}
```
`abstained` = model ran or input checks ran, and the system declines to give a result (quality rejected or
uncertainty too high). The farmer must get the specific `quality.reason` and a recapture / vet-review path.

## 3. Task outputs
**lameness** (input: one mobility video)
```json
"output": {"gait_score": 2.9, "scale": "UBC 1–5 expert gait score (1 sound … 5 severely lame)",
           "category": "no_concern" | "possible_concern" | "likely_lame",
           "features": {"back_arch": …, "head_bob": …, "speed_px_s": …},
           "frames_used": 42, "fps_analysed": 10},
"uncertainty": {"interval_80": [2.3, 3.5], "method": "leave-one-cow-out residual quantiles"}
```
**muzzle_embed** (input: one identity photo) — the sandbox only embeds; matching happens in the worker (§4).
```json
"output": {"embedding": [512 floats, L2-normalised], "crop": [x0, y0, x1, y1], "dim": 512},
"uncertainty": {"quality_score": 0.81}
```
**bcs** (input: one or more body photos)
```json
"output": {"bcs": 3.4, "scale": "Ferguson 5-point (training labels 2.75–5.00)", "per_image": [3.3, 3.5]},
"uncertainty": {"interval_80": [3.0, 3.8], "method": "…", "out_of_training_range": false}
```

## 4. Muzzle matching (worker side, no media parsing)
- Thresholds from `registry.json` (`thresholds.accept`, `thresholds.review`), chosen on development identities only.
  Similarity is **cosine similarity, not a probability**, and is labelled that way everywhere.
- **Enrol:** store the embedding as a template of that animal (many per animal). Rejected-quality photos are never
  enrolled. The same image bytes (sha256) are never enrolled twice.
- **Query:** rank enrolled templates in the requester's allowed gallery (farmer: own farms; staff: farms whose grant
  covers the action). Return up to 5 animals whose best similarity is at or above the review threshold, with
  reference image IDs. If none reaches it, status is `no_match` (possibly a new or unenrolled animal), no candidate is
  offered for confirmation, and only `gallery_scope.best_similarity` is recorded for transparency (changed
  2026-12-07: a below-threshold nearest animal is not evidence of identity). The system never asserts identity or ownership:
  wording is "candidate for human review".
- A query whose image sha256 equals an enrolled image is reported as `duplicate_of_enrolled_image`, not as a match.

## 5. Persistence (Codex M)
- `model_versions` (name, version, sha256, licence, card path, metrics, status active|retired, registered_at).
- `model_runs` (recording, asset(s), model_version, task, status, quality JSON, output JSON, uncertainty JSON,
  failure reason, timing, job id; idempotent per (job, asset, task)).
- `model_corrections` (run, reviewer, corrected value, note, created_at) — vet/staff correction; never overwrites
  the model output; audited.
- `muzzle_templates` (animal, media asset, model_version, embedding, quality, created_at; deleted on erasure).
- `identity_queries` (run, candidates JSON, gallery scope, decision by human: confirmed | rejected | undecided).
- Every model run also writes the existing `AnalysisResult` row for the timeline/UI (`details.model_run_id`).

## 6. Rules that apply everywhere
- No result without a registered model file whose hash matches. No hard-coded predictions.
- Every result shows: model name + version, quality decision, measured output, uncertainty, limitations, and the
  veterinary next step. Triage/referral wording only; never a diagnosis.
- Model outputs and evidence flags never change an insurance case status or decide a claim.
- New strings in `en.ts` and `ta.ts`.

## 7. HTTP API (M implements, U consumes; mirror every shape in `frontend/src/api/types.ts`)
All endpoints use the existing auth, `get_*_or_404` and grant scopes; anything inaccessible is 404. Media links in
responses are the existing signed URLs (`app/api/serial.py`), issued per requesting user.

- `RecordingPurpose` gains `body_condition`. `RecordingCreate` gains `identity_mode: "enrol" | "query" | null`
  (required when purpose is `identity`, rejected otherwise; default `enrol` for older clients).
  Worker task by purpose: mobility→`lameness`, identity→`muzzle_embed`, body_condition→`bcs`, health/insurance→none.
- `ModelRunOut`: `id, recording_id, animal_id, media_asset_ids[], task, status (ok|abstained|not_run|error),
  model {name, version, sha256} | null, quality {decision, checks[], reason}, output {}, uncertainty {},
  failure_reason | null, limitations[], next_step (i18n key, e.g. "next.lameness.likely_lame"), created_at,
  corrections: CorrectionOut[], identity: IdentityQueryOut | null`.
- `GET /recordings/{rec_id}/model-runs` → `ModelRunOut[]`; `GET /animals/{animal_id}/model-runs` → history,
  newest first. Each run also appears in the animal timeline (`event_type: "model_run"`).
- `POST /model-runs/{run_id}/corrections` `{value: number | string, note: string}`: vet, or staff with health write
  scope on the farm. lameness → `no_concern|possible_concern|likely_lame` or a score 1–5; bcs → 1.0–5.0 in steps of
  0.25. Returns `CorrectionOut {id, run_id, reviewer_id, reviewer_name, value, note, created_at}`. Audited; the
  model output is never overwritten; the newest correction is shown as "vet-corrected" beside the model value.
- `GET /animals/{animal_id}/muzzle-templates` → `{count, items: [{id, media_asset_id, thumb_url, quality_score,
  model_version, created_at}]}`; `DELETE /muzzle-templates/{id}` (farm owner or staff with write scope; audited).
- `IdentityQueryOut`: `id, run_id, status (enrolled|candidates|no_match|no_enrolment|duplicate_of_enrolled_image|rejected_quality),
  gallery_scope {farm_ids_count, animals_count, templates_count}, thresholds {accept, review}, candidates:
  [{animal_id, animal_label, farm_id, similarity, band, reference_media: [{asset_id, thumb_url}]}],
  query_media {asset_id, thumb_url}, decision (undecided|confirmed|rejected), decision_by, decision_note,
  decided_at`. Only animals the requester may view are listed.
- `POST /identity-queries/{id}/decision` `{decision: "confirmed"|"rejected"|"undecided", candidate_animal_id?, note}`
  → `IdentityQueryOut`. Records a human judgement plus audit only: never merges animals, changes ownership, links
  identifiers or changes a case.
- `CaseDetailOut` gains `model_runs: ModelRunOut[]` (runs on the case animal's recordings within the grant) and
  `identity_queries: IdentityQueryOut[]`. The case report export includes them under "Model outputs (decision
  support only)" with model versions, quality, uncertainty and limitations.
- Insurer evidence request/response/decision use the existing case `actions` endpoints. Model runs never change case
  status.
