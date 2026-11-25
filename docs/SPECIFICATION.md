# Specification (as built, v0.1)

## Users and goals
| User | Goal | Interface |
|---|---|---|
| Smallholder farmer (2–5 animals, existing Android/iOS phone) | Keep records, record an animal, get understandable guidance, receive heat alerts, provide insurance evidence | Mobile PWA, Tamil first |
| Veterinarian / field officer | See health observations and recordings of farms that shared them; verify ear tags; add vet records | Institutional web app |
| Insurance reviewer | Review cases, compare evidence, resolve anomaly flags, request evidence, record decisions | Institutional web app |
| Co-operative administrator | See enrolled farms, health attention list, heat-risk farms, non-insurance audit | Institutional web app |
| Platform administrator | Support: failed jobs, re-queue, audit verification | Institutional web app |

**Constraints honoured:** ₹0 farmer cost, no new hardware, no paid AI APIs, the app works with ML disabled,
no satellite data, no disease-outbreak prediction, no automatic veterinary or insurance decisions.

## Core workflow (implemented)
Farmer opens app → selects animal → chooses purpose (walking / health problem / identity photos / insurance evidence)
→ sees purpose-specific instructions → records with rear camera (or native camera / gallery) → previews, retakes →
optional observations → consents → submits. Upload is chunked and resumable; drafts persist in IndexedDB. Backend
validates, hashes (SHA-256), stores privately, creates a job, queues it. The worker extracts frames, measures quality,
checks suitability for the purpose, runs evidence checks, (optionally) the experimental detector, attaches triage, saves
structured results, notifies the farmer and adds a timeline entry. The farmer sees real status
(PENDING → UPLOADING → QUEUED → PROCESSING → COMPLETED/INCONCLUSIVE, RETRYABLE → FAILED) and the explained result.

## Functional requirements → implementation
| ID | Requirement | Where |
|---|---|---|
| M1 | Farmers, farms, animals, identifiers (source + verification status), policies, ownership/status history, timeline | `api/farms.py`, `api/animals.py`, `models/animals.py` |
| M2 | Guided recording, upload with progress/retry/resume, job states, results | `pages/farmer/Record.tsx`, `api/upload.ts`, `api/recordings.py`, `worker/` |
| M3 | Observation capture, transparent triage, vet records, manual BCS, export for vet | `services/triage.py`, `api/animals.py` |
| M4 | Evidence items, 8 anomaly checks, review dashboard, decisions, report, audit chain | `services/evidence_checks.py`, `api/insurance.py`, `core/audit.py` |
| M5 | Weather retrieval, THI, sourced thresholds, 4 risk levels, advisory, freshness, disclaimers | `services/thi.py`, `services/weather.py` |
| Inst. | RBAC + farmer-granted scoped access, dashboards, audit | `core/deps.py`, `api/institution.py` |

## Non-functional
- Upload chunks 512 KiB from the client (server max 4 MiB) for weak networks; video ≤ 80 MB, 3–60 s; photos ≤ 15 MB JPEG/PNG/WebP.
- Long work never runs in request handlers except bounded ffprobe (timeout 20 s) at upload completion.
- PostgreSQL is the source of truth for job state; Redis loss does not lose submissions (sweeper re-enqueues).
- Accessibility: ≥44 px touch targets, labelled controls, live status region, visible focus.

## Out of scope for this build
Satellite/pasture analysis, disease-outbreak forecasting, government-system integration (Bharat Pashudhan/NDLM),
SMS/WhatsApp delivery (in-app notifications are primary), automated lameness or mastitis detection.
