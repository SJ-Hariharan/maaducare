# Physical-phone and weak-network test procedure

**Status: UNVERIFIED.** No physical phone was available during the 2026-12-07 engineering-completion pass. Every
browser test so far ran in Chromium with Pixel 7 *emulation* (Playwright) or in a desktop browser. Emulation does not
count as physical-device validation: it has no real camera, no real MediaRecorder codecs, no Doze/background
throttling, no real storage pressure and no real radio. Record results in the table at the end. Pilot gate:
docs/PILOT_VALIDATION.md.

## Devices (minimum set)
| # | Device class | Why |
|---|---|---|
| P1 | Low-end Android Go phone, 2–3 GB RAM, Android 11–13, Chrome | The typical farmer phone; memory pressure, slow storage |
| P2 | Mid-range Android, Android 14+, Chrome | Current Chrome MediaRecorder and camera behaviour |
| P3 | iPhone, iOS 17+, Safari | HEIC photos, Safari MediaRecorder (MP4), installed PWA vs tab |
| P4 (optional) | Android with Samsung Internet | Second engine on Android |

Use synthetic or consented test animals only. Do not use real farmer accounts; use a **disposable** staging stack
(seeded with `python -m app.cli seed-demo`), never production.

## Setup
1. Deploy the staging stack (docs/DEPLOYMENT.md) with a real TLS certificate on a test host name. Camera access and
   service workers need HTTPS; `localhost` on a laptop is not reachable as a secure origin from a phone.
2. On each phone: clear site data, open the URL, set the language to Tamil once and English once (both are tested).
3. Install the PWA (Add to Home screen) on P1 and P3; run half the cases from the installed app, half from a tab.
4. Network shaping: use a laptop hotspot with a shaper (macOS Network Link Conditioner, or `tc netem` on a Linux
   access point). Profiles: **2G-like** 50 kbit/s up, 300 ms RTT, 2 % loss; **3G-like** 750 kbit/s up, 150 ms RTT;
   **flapping** 30 s on / 30 s off. Also test one real rural network on location (record operator and signal bars).

## Cases
| ID | Case | Steps | Pass when |
|---|---|---|---|
| F1 | Registration and consent | Register in Tamil; read the notice; leave research consent off | Account created; consents shown in Settings exactly as chosen |
| F2 | Farm and animals | Add farm, 3 animals with ear-tag numbers | Animals listed; tags shown as "not verified" |
| F3 | In-app camera, walking video | Record → Walking; let the 10 s recording auto-stop; preview; send | Rear camera used; preview plays; recording reaches "Result ready" or a specific "record again" reason |
| F4 | Native camera / gallery | Use the native-camera and gallery options; on P3 pick a HEIC photo | HEIC converted to JPEG or a clear Tamil/English explanation; no silent failure |
| F5 | Camera interruption | Start recording; receive a call / switch apps / lock the screen | App shows the interruption message; draft is not corrupted; can re-record |
| F6 | Upload on 2G-like link | Send a 10 s video on the 2G profile | Progress advances; upload completes; no duplicate recording or media on the server (check staff jobs page / recording media count) |
| F7 | Upload across network loss | Start an upload, turn on airplane mode at ~40 %, wait 2 min, turn it off | Status shows paused (not failed); resumes automatically; exactly one copy of each file on the server |
| F8 | Reload / kill mid-upload | Start an upload; close the tab (or swipe the PWA away); reopen | Draft listed; upload resumes from the last chunk; no duplicate |
| F9 | Two tabs | Open the app in two tabs during an upload | Only one tab uploads (single flight); the other shows progress |
| F10 | Session expiry | Revoke sessions (`python -m app.cli revoke-sessions <user-uuid>`) during a pending upload | App asks to sign in again with the expiry message; after sign-in the upload continues |
| F11 | Storage pressure | On P1, fill storage to < 200 MB free; record a video | Clear "not enough space" message; no crash; existing drafts intact |
| F12 | Offline shell | Load once online, then airplane mode, reopen | App shell and recently viewed animals visible; creating records asks for a connection |
| F13 | Result and referral | Open a processed recording | Triage shows referral guidance, limitations and "not available yet" for gait; no diagnosis wording |
| F14 | Staff on a phone | Vet and insurer sign in on P2 | Shared animal and case screens usable at phone width; revoked access shows "no longer shared" |
| F15 | Accessibility | TalkBack on P1/P2, VoiceOver on P3, font size 200 % | Primary flow F1–F3 completable; buttons labelled; no clipped text |

For F6–F9, verify "no duplicates" on the server, not only in the UI. As the operator, compare
`recording_sessions` and `media_assets` counts for that animal before and after (or use the staff animal view). Each
file must appear once, with one completed processing job per recording.

## Evidence to keep (no real farmer media in Git or chat tools)
Device model, OS and browser versions, network profile, time, case ID, pass/fail, screenshot or screen recording
stored in the team's private test-evidence folder, and the server-side recording ID. Defects go to the issue tracker
with those details.

## Results
| Date | Tester | Device | Network | Cases run | Pass | Fail | Notes |
|---|---|---|---|---|---|---|---|
| — | — | — | — | none yet | — | — | **Not executed: no physical devices available** |
