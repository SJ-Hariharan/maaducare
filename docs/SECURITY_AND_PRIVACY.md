# Security and privacy

This describes what is implemented, what it protects against, and what remains open. It is **not** a legal
compliance certificate; a qualified review against the DPDP Act 2023 and DPDP Rules 2025 is still required.

## Implemented controls
| Control | Implementation |
|---|---|
| Passwords | Argon2id (`argon2-cffi`); unknown-user logins still run a hash (timing); per-process rate limits: 8 failures / 5 min per phone+IP and 20 / 5 min per phone from any address; limiter memory is bounded. Password change requires the current password |
| Sessions | HS256 JWT (12 h), `exp`/`sub` required, algorithm pinned. Tokens carry a `ver` claim checked against `users.token_version`: a password change or "Sign out everywhere" revokes every earlier token. Logout clears the client's cached API data; unsent recordings are kept per account and never shown to another account on a shared phone |
| Fail-closed config | `MC_ENV` defaults to `production`, which refuses to start without `MC_SECRET_KEY` |
| Authorisation | Farm-level checks on every route (`core/deps.py`). Institutions see a farm only through a farmer-created `FarmAccessGrant`, intersected with a role ceiling (vet: profile/health/media; insurer: profile/media/insurance; co-op: profile/health/environment). Writing health records needs a separate `can_add_health_records` flag in addition to `can_view_health`. Only the farm owner can change sharing or farm details. Uploads re-check farm access on every chunk, so a revoked grant stops an in-progress staff upload. Inaccessible ⇒ **404** to avoid ID probing |
| Cross-tenant leakage | Flag details naming another farm's animal/asset/case are stripped for callers without access to that farm |
| Uploads | Declared type/size checked at slot creation; chunk bodies streamed and capped (4 MiB); offsets must be contiguous; magic-byte sniffing (client MIME ignored); photos fully decoded (OpenCV) and limited to 50 MP; ffprobe duration/resolution limits; per-user cap of 20 unfinished uploads; abandoned partial uploads purged after 48 h; row locks serialise chunk/complete |
| Storage | Server-generated keys (never client filenames), path-traversal guard, files `0600`, no public URL; derivatives separate from originals |
| Media delivery | HMAC-signed URL bound to asset, user, variant and expiry (10 min); access re-checked on each request; `nosniff`, `no-referrer`, `DENY` framing headers |
| Retention | Media attached to an insurance case cannot be deleted (retention hold). Farmer deletions are soft-recorded, bytes removed after commit |
| Audit | Append-only hash chain (`audit_events`) for registrations, consents, grants, animal changes, body-condition scores, password changes and sign-outs, media storage/deletion, recordings, case actions, flag resolutions, staff case views and exports. Erasure-request notifications refer to the account id only. `GET /admin/audit/verify` recomputes the chain |
| Consent | Required storage consent at registration and per recording; optional research-use and location consents; append-only consent history; per-recording research flag. **Withdrawal is enforced:** withdrawing research use clears the research flag on all earlier recordings; withdrawing location clears stored capture coordinates, and capture coordinates are only stored while location consent is granted |
| Insurance evidence integrity | Evidence cannot be added to a decided case (verified / not verified / closed), through either the case evidence endpoint or a recording submitted later; the reviewer must reopen the case first |
| Data minimisation | Farm coordinates rounded to ~1 km; capture location only when explicitly shared; no media sent to external services |

## What the audit hash chain does and does not provide
It **detects** modification or deletion of any audit row by anyone who cannot also recompute every later hash.
It does **not** prevent a database superuser from rewriting the entire chain. Mitigation (not yet automated):
periodically export the head hash to an external, write-once location (e.g. a signed email to the co-operative).
It is therefore "tamper-evident under stated assumptions", not tamper-proof.

## Known open risks (prioritised)
1. ffprobe/ffmpeg parse untrusted media; ffprobe runs inside the API process (bounded by timeout, not by rlimits/sandbox). Move to a sandboxed worker for production.
2. Rate limiting is in-process; multi-instance deployments need Redis-backed limits. Behind a reverse proxy the client address is the proxy's unless uvicorn is told to trust it (`--proxy-headers` with `--forwarded-allow-ips`); the per-phone limit still applies. Registration reveals whether a phone is registered (409). There is no password-reset path without an administrator (no SMS OTP).
2a. Platform-admin read access to farms is not individually audited for every read (case views and exports are).
3. Same key signs JWTs and media URLs; rotate by redeploy. Media URLs are bearer links for 10 min.
4. RQ pickles job arguments; Redis must not be reachable from untrusted networks (compose keeps it internal) and should have a password in production.
5. No malware scanning of uploads; no OTP phone verification (would add SMS cost).
6. Erasure requests notify the platform admin; the deletion itself is a manual, documented procedure.
7. The Tamil text and consent notices have not been reviewed by a lawyer or native-speaking extension worker.

## India DPDP Act 2023 / Rules 2025 — working notes (to be verified by a professional)
Research notes (secondary sources, Nov 2025–2026): Rules notified November 2025 with phased commencement; most data-fiduciary
obligations (notice, security safeguards, breach intimation, data-principal rights, erasure) reportedly apply ~18 months later.
Design responses already in place: itemised plain-language consent at sign-up (Tamil/English), withdrawal of optional consents
in Settings, purpose-specific research consent, erasure request path, audit of access, minimised location. Still needed: a
named grievance officer and contact, breach-response runbook (reportedly 72-hour detailed report), retention schedule
with automatic erasure after purpose ends, verifiable parental consent handling if minors register, and a DPIA.

## Livestock identity
Pashu Aadhaar (12-digit NDLM ear-tag UID) is stored exactly as entered with `source` and `verification_status`.
No public third-party API to Bharat Pashudhan/NDLM was found; the app does not claim any government verification.
"Verified" means an authorised vet/field officer attested that they read the tag on the animal.
