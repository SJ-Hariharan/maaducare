# Known limitations (honest list)

## Validation status of each component
| Component | Status |
|---|---|
| Records, upload pipeline, job processing, evidence checks, review workflow, audit | Operational; tested with automated tests and in a browser **with synthetic media only**. Not yet tested with real farmers, real phones in the field, or real cattle video |
| Media-quality and suitability checks | Operational heuristics (brightness, contrast, Laplacian sharpness, frame difference). Thresholds were set by the team, **not validated** against expert judgement of usable recordings |
| Health triage rules | Operational, transparent, unit-tested for behaviour. Rule content and cut-offs (e.g. fever ≥ 39.5 °C) were written by the team and **must be reviewed by veterinarians** before field use |
| Heat-stress advisory | Operational with live Open-Meteo data. Thresholds come from published studies (Zimbelman 2009, Armstrong 1994 as cited, Dash 2016) on other populations; **not validated** for Tamil Nadu crossbred/indigenous cattle or buffalo. Regional forecast ≠ shed microclimate |
| Animal-presence detector | Experimental, disabled unless PyTorch + weights are installed; COCO-trained, not validated on Indian breeds |
| Lameness / gait screening | **Not available.** No validated model; the app says so and stores the video for a vet |
| Mastitis | **Not detected** from video. Only farmer-reported signs → referral guidance |
| Body condition score | Manual entry only; no visual scoring |
| Muzzle identity matching | Offline evaluation on a public US beef-cattle dataset only (docs/AI_EVALUATION.md). **Not integrated** into the app and not usable for insurance decisions |
| Pashu Aadhaar | Stored as entered (format check only); no government-system verification exists in this build |
| Tamil text | Written by the team; needs review by native-speaking extension staff |

## Technical limits
- Single API instance assumptions: login rate limiting is in-process.
- ffprobe runs in the API process at upload completion (timeout-bounded, not sandboxed).
- Near-duplicate search loads all perceptual hashes into memory — fine for thousands of images, needs an index (BK-tree / LSH / pgvector) at scale.
- Uploads do not continue while the app is closed; drafts live in IndexedDB, which the browser may evict under storage pressure. The app does not promise background delivery.
- Offline: the app shell and recently viewed API GETs are cached; creating records requires a connection (recording drafts are kept locally).
- iOS: HEIC photos are rejected with guidance (set camera to "Most compatible"); in-app recording depends on Safari's MediaRecorder (iOS 14.3+). Live camera was not testable in our development browser; native-camera and gallery fallbacks are always offered.
- Docker Compose has been run end to end on one development Mac only (latest: 2026-11-26 with the current code); it is a local/demo topology without TLS, backups or secrets management.
- Existing view-only health grants no longer allow vets to write records after the 2026-11-26 migration; farmers must tick "Vet may add health records" where they want that (fail-closed by design).
- No password reset without an administrator; no farm-member management screen (memberships can only be created by an administrator).
- The staff screens changed on 2026-11-26 were checked by typecheck, build and API tests, not by a manual browser walkthrough.
- No SMS/WhatsApp notifications (provider costs); in-app notifications only.
- Weather: Open-Meteo free tier is non-commercial; production use by a company requires a paid plan or another licensed source.
- Erasure requests are recorded and routed to an administrator; the deletion procedure is manual and no retention schedule is automated.
- See docs/PILOT_VALIDATION.md for the external validation still required before any pilot.
