# Security and privacy

What is implemented, what it protects against, and what remains open. This is **not** a legal compliance
certificate, an ASVS certification or a penetration-test report. Threat model: THREAT_MODEL.md. Requirement
status and ASVS 5.0.0 L2 mapping: PRODUCTION_READINESS.md. Legal sources and decisions: PRIVACY_OPERATIONS.md.

## Implemented controls
| Control | Implementation |
|---|---|
| Configuration | `MC_ENV` defaults to production, which refuses to start on any unsafe setting (weak/missing secrets, default DB password, DB without TLS mode unless explicitly private, Redis without password, wildcard or http CORS, wildcard proxies, local storage, in-process media parsing, free/demo weather, API docs on, missing fiduciary/grievance contact or unapproved notice). Secrets can be injected as files (`MC_*_FILE`) |
| Passwords | Argon2id; unknown-user logins still hash (timing); failed-login limits per phone+client (8/5 min) and per phone (20/5 min), **shared through Redis** across API instances (hashed keys; per-process fallback if Redis is down); registration limit per client IP; password-change attempts limited; current password required |
| Sessions | HS256 JWT (12 h), algorithm pinned, `exp`/`sub` required, `ver` claim checked against `users.token_version` (password change, sign-out-everywhere, erasure and the operator `revoke-sessions` command revoke all tokens); previous key accepted during rotation |
| Client address | `X-Forwarded-For` honoured only from `MC_TRUSTED_PROXIES` (right-most untrusted hop); uvicorn proxy headers off |
| Authorisation | Farm-level checks on every route (`core/deps.py`); institutional access only via farmer-created grants ∩ role ceiling; separate health-write scope; owner-only sharing/farm edits; staff cannot write farm data; uploads re-check access per chunk; inaccessible ⇒ 404 |
| Cross-tenant leakage | Flag details naming another farm's records stripped for callers without access |
| Uploads | Declared type/size at slot creation; streamed 4 MiB chunk cap; contiguous offsets; per-user open-upload cap; abandoned parts purged after 48 h; **API checks magic bytes only — it never parses media** |
| Media parsing boundary | ffprobe/ffmpeg/OpenCV (and the optional detector) run only in the media sandbox: `python -I` child with an empty environment, rlimits (CPU, address space on Linux, file size, open files, no core), wall-clock kill, `file`-only protocol and forced demuxer; production uses a separate container with no network, no secrets, read-only root, no capabilities, no-new-privileges and CPU/memory/PID limits. The worker size-checks the returned JSON/thumbnail/preview and never decodes them |
| Storage | Server-generated keys; local files `0600`; S3 adapter writes with SSE (`AES256` or KMS) to a private bucket; bucket policy/lifecycle examples in `deploy/s3/` |
| Media delivery | HMAC link bound to asset, user, variant and expiry (≤ 10 min, far-future expiries rejected); access re-checked per request; bytes streamed by the API with range support — no bucket URLs ever reach clients |
| Deletion consistency | `deleted_at` committed first, bytes removed after; `purged_at` only when original + derivatives are gone; sweeper retries; `storage-reconcile` reports drift |
| Privacy operations | Tracked requests (access, correction, erasure, grievance, consent, other); self-service data export; operator-executed erasure with legal holds, insurance-evidence retention, tombstones and an erasure ledger re-applied after restores |
| Audit | Append-only hash chain for state changes, consents, grants, case views/exports, privacy actions, **every platform-admin read (`admin.read`) and media read (`admin.media_read`)**; `GET /admin/audit/verify`; `audit-anchor` export for external WORM storage |
| Headers | API: strict CSP, `nosniff`, `no-referrer`, `DENY`, CORP, Permissions-Policy, `Cache-Control: no-store`, request id. App shell (nginx): CSP (`script-src 'self'`), Permissions-Policy (camera/mic/geolocation self only), COOP. Edge: HSTS |
| Logging | JSON logs without query strings, bodies or headers; redaction of tokens, signatures, passwords, connection strings and mobile numbers; URL-logging libraries silenced |
| Backups | AES-256-GCM chunked encryption, key held outside backups; verified isolated restore |
| Containers | Non-root images pinned by digest; production services read-only with all capabilities dropped; only the TLS edge publishes ports; DB/Redis on an internal network |
| Supply chain | Hash-pinned Python lockfiles; CI with pip-audit, npm audit (critical), trivy fs/image, SBOM, secret scan |
| Consent | Itemised notice with purposes and version (Tamil/English), shown as a draft until counsel approves; optional consents withdrawable with effect on earlier data |
| Data minimisation | Farm location rounded (~1 km); capture location only with consent; no media to external services; IDs instead of phone numbers in notifications; requester free text never copied to the audit log |

## The audit hash chain
It **detects** modification or deletion of audit rows by anyone who cannot also recompute every later hash.
It does **not** prevent a database superuser from rewriting the whole chain; daily external anchoring of the
head (OPERATIONS.md §5) limits undetected rewriting to the time since the last anchor. Tamper-evident under
these assumptions, not tamper-proof.

## Known open risks (prioritised)
1. Parser vulnerabilities: the image carries ffmpeg/OpenCV libraries with 352 HIGH/CRITICAL CVEs that have no Debian fix (trivy, 2026-11-27). They are reachable only inside the media sandbox; a sandbox compromise could falsify quality metrics/pHash or tamper with other jobs in the spool, but has no network or secrets.
2. No malware scanning of uploads (file-type checks are not malware scanning).
3. Tokens are stored in `localStorage`; offline drafts and cached reads live in browser storage by design (cleared on logout).
4. RQ deserialises job payloads from Redis: Redis write access equals code execution in the worker (Redis is internal and password-protected).
5. Single VM: DB/Redis traffic is unencrypted on the private network; managed services must use TLS.
6. No breached-password check, no MFA, phone numbers not verified, no self-service account recovery (needs a channel/cost/consent decision).
7. Known npm advisories in react-router 6 and zod 3 (fixes require major upgrades).
8. Production topology not yet rehearsed against a real bucket, domain and log store; no penetration test.
9. Legal inputs missing: fiduciary, grievance contact, approved notice, retention schedule, minors policy (PRIVACY_OPERATIONS.md §5).

## Livestock identity
Pashu Aadhaar (12-digit NDLM ear-tag UID) is stored exactly as entered with `source` and `verification_status`.
No public third-party API to Bharat Pashudhan/NDLM was found; the app does not claim any government
verification. "Verified" means an authorised vet/field officer attested that they read the tag on the animal.
