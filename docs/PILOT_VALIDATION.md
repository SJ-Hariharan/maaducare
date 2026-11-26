# Pilot validation checklist

Nothing in this file has been carried out yet. Each section says what evidence or decision is needed, who must
provide it, and how the software supports it. A **controlled, supervised pilot** should not start until sections
A–F are signed off; section G is needed before any production or commercial use.

Record each result in `progress.md` with date, person/organisation, and the evidence location.

## A. Devices and browsers (team, with real hardware)
Needed: the farmer journey completed on the phones farmers actually own.

| Device class | Minimum to test | Check |
|---|---|---|
| Low-end Android (2–3 GB RAM, Android 10–12, Chrome) | 2 models | Install PWA, register in Tamil, in-app camera recording (10 s auto-stop), native-camera fallback, gallery upload, upload resume after airplane-mode toggle and after closing/reopening the app (Home → "Not yet submitted" → Resume) |
| Mid-range Android (Chrome + Samsung Internet) | 1 model | Same |
| iPhone, iOS Safari ≥ 16 | 1 model | Same; plus HEIC rejection message and the "Most compatible" camera guidance |
| Shared phone | any | Two accounts on one phone: the second account must not see the first's animals or unsent recordings; "Log out" warns about unsent recordings |

Tools: Chrome DevTools remote debugging (`chrome://inspect`) for console errors; the app's `/api/ready` for server state.
The PWA camera needs **HTTPS** on a real phone, so test against a TLS deployment, not plain `http://<LAN-IP>`.

## B. Weak-network field conditions (team + farmer volunteers)
Needed: evidence that submissions survive 2G/3G and interruptions.
- Record 10 s walking videos and photos at three sites with 1–2 signal bars.
- For each: time to "Received", number of automatic retries (shown on the result page), whether a resume was needed.
- Pass criterion to agree beforehand (suggested: ≥ 95 % of submissions reach the server within 10 minutes without
  re-recording). Admin view `/staff/jobs` shows failed and retrying jobs.

## C. Consented real-animal recordings (team + co-operative)
Needed: a small labelled set of real cattle/buffalo recordings to tune the quality and suitability heuristics.
- Written consent from each farmer (storage + research use) **before** recording; the app records research consent
  per recording and enforces withdrawal.
- Target: ≥ 100 walking videos and ≥ 200 photos across lighting conditions, breeds and both species.
- A vet or trained field officer labels each as usable / not usable for its purpose. Compare with the app's
  `quality` and `suitability` results; adjust thresholds in `backend/app/services/` only with that evidence.
- Do not train or claim any lameness, disease or identity model from this set without a separate study design.

## D. Veterinary review (a registered veterinarian; ideally the co-operative's vet)
Needed: written sign-off or a list of required changes for
- Triage rules and cut-offs (`backend/app/services/triage.py`, 23 rules; e.g. fever ≥ 39.5 °C) and the advice wording
  shown to farmers in Tamil and English.
- Heat-stress thresholds per animal group and the advice text (`backend/app/services/thi.py`).
- Recording instructions for each purpose.
Decision to record: "approved for supervised pilot as written" or the change list.

## E. Language review (native Tamil-speaking agricultural extension worker)
Needed: review of every string in `frontend/src/i18n/ta.ts` (includes the 2026-11-26 additions), especially consent,
privacy, triage advice and error messages, plus a usability walk-through with 3–5 farmers using the Tamil UI.
The parity test (`npm test`) guarantees every English key has a Tamil entry; it cannot judge wording.

## F. Privacy and legal (privacy counsel + operating organisation)
Decisions needed before pilot:
1. Who is the data fiduciary for the pilot (co-operative, insurer, NGO, university) and who is the grievance officer
   (name and contact to show in the app).
2. Approval of the consent notice text (`auth.consent_*`, `settings.*` strings) and notice version.
3. Retention schedule per data type (media, observations, insurance evidence, audit log) and who executes erasure
   requests (currently a manual procedure triggered by an in-app request).
4. DPIA for the pilot; breach-response runbook with the 72-hour reporting path.
5. Whether minors may register (currently no age check).

## G. Production operations (operating organisation)
Needed before production or commercial use: hosting account, domain and TLS, `MC_SECRET_KEY` and database passwords
from a secrets manager, Redis password, S3-compatible media storage implementation, nightly backups with a tested
restore, monitoring of `/api/ready` and failed jobs, log retention, incident-response owner, and a **licensed**
commercial weather source (the Open-Meteo free tier is non-commercial). See DEPLOYMENT.md.

## Release level supported by current evidence
Classroom/demo presentation: **yes**. Controlled supervised pilot: **only after A–F**. Production: **no**.
