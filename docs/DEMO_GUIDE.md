# Demonstration guide (~15 minutes)

All demo accounts are created by `python -m app.cli seed-demo`, are flagged `is_demo`, and the demo farm is named "(DEMO)".
Every demo account gets the same password. `seed-demo` prints it once: it is `MC_DEMO_PASSWORD` if that is set, or a new random value. No password is published in the code or the docs. Use it for demos only and never reuse it.

| Role | Phone |
|---|---|
| Farmer (Selvi, 3 animals) | 9000000001 |
| Veterinarian (health + media grant) | 9000000002 |
| Insurance reviewer (insurance + media grant) | 9000000003 |
| Co-operative admin (health grant) | 9000000004 |
| Platform admin | 9000000005 |

No health results, recordings or analytics are pre-generated: everything shown is produced live during the demo.

## Script
1. **Farmer, phone view (Tamil).** Log in as 9000000001 → home → "மாட்டைப் பதிவு செய்" → Lakshmi → *Walking*.
   Show the instructions + diagram, record ~10 s with the rear camera (or choose a video from the gallery), preview, tick
   "Limping" under observations, send. Point out the real progress bar, then the status steps
   (sent → received → checking → result) driven by the server.
2. **Result.** Triage card ("Contact a veterinarian", why: limping V4, what to do, limitations), the per-module checks
   (quality, suitability, duplicate check, SHA-256 fingerprint), and the honest "lameness screening not available".
3. **History & export.** Open the animal → history timeline → "Health history for vet" printable export.
4. **Heat stress.** Weather tab → *Update now* (live Open-Meteo) — explain THI, per-group thresholds, sources,
   "regional not shed" disclaimer. Use *Demo* only if there is no internet (clearly labelled).
5. **Insurance evidence.** Animal → Insurance → start an enrolment case → add ear-tag and whole-animal photos. Then send
   the *same* ear-tag photo as an identity photo of Kaveri (A2) to show reuse detection.
6. **Insurer view (desktop).** Log in as 9000000003 → Insurance cases → open the case → compare photos side by side,
   see the "Same file used for another animal" flag and its disclaimer, acknowledge with a note, request a new ear-tag
   photo, later record a decision with a reason, export the evidence report.
7. **Different permissions.** Log in as the vet (sees health queue, can mark a tag as physically checked, add vet records)
   and the co-op admin (sees health/heat lists, no insurance). The insurer cannot see health observations.
8. **Platform admin.** Audit log → *Verify chain*; Processing jobs (failed/retrying jobs, re-queue).
9. **Robustness (optional).** Turn the network off mid-upload → "waiting for network", turn it on → upload resumes;
   reload during upload → home shows "not yet submitted → resume".

## Talking points
- ₹0 for farmers, no new hardware, no paid AI APIs; sponsors pay running costs (DEPLOYMENT.md).
- What is operational vs experimental vs unavailable (KNOWN_LIMITATIONS.md, AI_EVALUATION.md).
- Flags are for humans; nothing auto-rejects a claim or accuses a farmer.
