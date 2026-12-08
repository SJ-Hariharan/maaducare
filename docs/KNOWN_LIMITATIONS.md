# Known limitations (honest list)

## Validation status of each component
| Component | Status |
|---|---|
| Records, upload pipeline, job processing, evidence checks, review workflow, audit | Operational; tested with automated tests and in a browser **with synthetic media only**. Not yet tested with real farmers, real phones in the field, or real cattle video |
| Media-quality and suitability checks | Operational heuristics (brightness, contrast, Laplacian sharpness, frame difference). Thresholds were set by the team, **not validated** against expert judgement of usable recordings |
| Health triage rules | Operational, transparent, unit-tested for behaviour. Rule content and cut-offs (e.g. fever ≥ 39.5 °C) were written by the team and **must be reviewed by veterinarians** before field use |
| Heat-stress advisory | Operational with live Open-Meteo data. Thresholds come from published studies (Zimbelman 2009, Armstrong 1994 as cited, Dash 2016) on other populations; **not validated** for Tamil Nadu crossbred/indigenous cattle or buffalo. Regional forecast ≠ shed microclimate |
| View gate for muzzle/BCS input (1.0.0) | Experimental input check. Classes come from different datasets, so near-perfect held-out accuracy partly reflects the source; off-domain photos untested (ml/gate/) |
| Animal-presence detector | Experimental, disabled unless PyTorch + weights are installed; COCO-trained, not validated on Indian breeds |
| Lameness from video (model 1.0.0) | **Experimental, in the app.** Silhouette gait features + linear head trained on 30 UBC cows (CC BY 4.0). Leave-one-session-out: MAE 0.294 vs 0.317 for the mean, AUC 0.81 for GS ≥ 2.5, sensitivity 5/7, specificity 18/23, permutation p = 0.04. Under-scores severe lameness. Abstains on non-side views, several animals, a cow not walking, short or corrupt video. Not validated on Indian cattle, phones or farms (ml/lameness/) |
| Mastitis | **Not detected** from video. Only farmer-reported signs → referral guidance |
| Body condition score from photo/video (model 1.0.0) | **Experimental, in the app.** Fine-tuned ResNet-50 on parlour-camera RGB frames (Ruchay, CC BY 4.0). Test visit MAE 0.159 (ridge 0.196, mean 0.326). **No training labels below 2.75**; phone photos are out of domain and unvalidated; the vet can correct it (ml/bcs/) |
| Muzzle identity (model 1.0.0) | **Experimental, in the app, candidate retrieval for human review only.** Never asserts identity or ownership; not used in insurance decisions. With 40 enrolled animals, ~12 % of new-animal queries show a candidate and ~30 % of genuine re-photographs fall below the review threshold (ml/muzzle/EVALUATION.md). One beef herd, research cameras; phone photos unvalidated |
| Pashu Aadhaar | Stored as entered (format check only); no government-system verification exists in this build |
| Tamil text | Written by the team and by Codex (upload, retry, staff-workflow and session-expiry strings added 2026-12-07); all needs review by native-speaking extension staff |

## Technical limits
- Production topology (`deploy/compose.prod.yml`: TLS edge, S3 storage, separate media-sandbox container, secrets as files, Prometheus) has run end to end in a **disposable local rehearsal** (`deploy/rehearsal/run.sh`, SeaweedFS as S3, Caddy local CA), including backup, restore and disaster recovery. It has **never run against a real provider bucket, public domain/certificate, log store or alert receiver**.
- S3 adapter is tested against moto and SeaweedFS, not a real provider; S3-compatible services must offer strong list-after-write consistency for chunk staging.
- Media sandbox: parser CVEs without upstream fixes remain exploitable inside the sandbox; no malware scanning.
- Duration/resolution/decodability are checked during processing, not at upload: an unusable file is accepted and the recording then shows a specific "could not process" reason.
- Near-duplicate search loads all perceptual hashes into memory — fine for thousands of images, needs an index (BK-tree / LSH / pgvector) at scale.
- Uploads do not continue while the app is closed; drafts live in IndexedDB, which the browser may evict under storage pressure. Cross-tab single flight uses Web Locks; where they are missing it falls back to a localStorage lease (120 s), so a tab that crashes mid-upload can delay another tab's resume by up to 2 minutes.
- None of the upload-recovery behaviour has been tried on a physical phone or a real weak network (procedure: docs/FIELD_TEST_PROCEDURE.md).
- Offline: the app shell and recently viewed API GETs are cached; creating records requires a connection.
- iOS: HEIC photos are rejected with guidance; in-app recording depends on Safari's MediaRecorder (iOS 14.3+). Live camera was not testable in our development browser.
- No self-service password reset (needs an SMS/other channel decision): an operator can issue a one-time password (`reset-password`, sessions revoked, audited); no farm-member management screen; staff provisioning and session revocation are CLI-only.
- No SMS/WhatsApp notifications (provider costs); in-app notifications only.
- Weather: the free Open-Meteo API is refused in production; a paid plan (or `disabled`) is required; requests are not yet de-duplicated by grid cell.
- Retention: no automatic expiry by category — erasure is executed by staff on request; periods await counsel (PRIVACY_OPERATIONS.md).
- Local development database is PostgreSQL 14, which reached end of life on 12 Nov 2026; CI, Compose and production files use PostgreSQL 17.
- npm: production dependencies have no known advisories; 4 moderate advisories remain in the build-time chain vite-plugin-pwa → workbox-build → glob/minimatch (no fixed workbox release yet).
- See docs/PILOT_VALIDATION.md for the external validation still required before any pilot and docs/PRODUCTION_READINESS.md for the release classification.
