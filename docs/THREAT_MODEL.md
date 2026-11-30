# Threat model and data-flow inventory

Scope: the MaaduCare modular monolith as built on 2026-11-27 (React PWA, FastAPI API, RQ worker, media
sandbox, PostgreSQL, Redis, S3-compatible storage, optional licensed weather API). Method: data-flow
inventory → trust boundaries → STRIDE-style threats per boundary → implemented mitigations → residual risk.
This is an engineering threat model written by the development team; it is not a penetration test, a DPIA,
or legal advice. Review it with the operating organisation before any pilot.

## 1. Actors
| Actor | Trust | Notes |
|---|---|---|
| Farmer (data principal) | Authenticated, low privilege | Often a shared or second-hand phone, weak network, Tamil UI |
| Vet / field officer, co-op admin, insurer reviewer | Authenticated staff of an organisation | See only farms whose owner granted their organisation a scope; role ceiling limits scopes |
| Platform admin (operator's support / privacy staff) | Highest application privilege | Read-only on farm data; every read audited; executes privacy requests |
| Operator infrastructure staff | Outside the app | Hold secrets, DB superuser, backups — the audit chain is only tamper-*evident* against them |
| Anonymous internet | Untrusted | Reaches only the TLS edge |
| Third parties | Processors / providers | Hosting, object storage, weather API, (future) SMS — none receive media or health data from the app except storage |

## 2. Data inventory
| Data | Where stored | Personal? | Sensitivity | Who can read | Leaves the system to |
|---|---|---|---|---|---|
| Account: phone, name, password hash (Argon2id), language, role | `users` | Yes (direct identifier) | High (phone) | Self; platform admin (audited) | Nobody |
| Consents (purpose, granted, notice version, time) | `consents` (append-only) | Yes | Medium | Self; admin | Nobody |
| Farm: name, village/district/state, location rounded to ~1 km | `farms` | Yes (linked to owner) | Medium; precise location High | Owner, members, granted orgs (`profile`) | Weather provider receives rounded farm coordinates only |
| Capture location (3-decimal lat/lon) | `media_assets.latitude/longitude` | Yes | High | Only stored with location consent; cleared on withdrawal | Nobody |
| Animals, identifiers (Pashu Aadhaar as entered), policies | `animals`, `animal_identifiers`, `insurance_policies` | Yes (farmer's property/finance) | Medium | Owner; granted orgs by scope | Nobody |
| Health observations, triage, vet records, BCS | `health_observations`, `triage_assessments`, `veterinary_records`, `body_condition_scores` | Yes | Medium–High (livelihood, claims) | Owner; orgs with `health` scope | Nobody |
| Photos / videos (originals) | Object storage `objects/…` | Yes (may show people, homes, location) | High | Owner; orgs with `media` scope via short-lived signed URL streamed by the API | Nobody (no external AI) |
| Derived media (thumbnail, H.264 preview), pHash, SHA-256 | Storage `derived/…`; DB columns | Yes (derived from media) | Medium | Same as originals | Nobody |
| Insurance cases, evidence items, flags, review actions | `insurance_cases`, `evidence_items`, `evidence_flags`, `review_actions` | Yes | High (financial decisions) | Owner; insurer with `insurance` scope | Exported HTML report (audited) |
| Audit events (hash chain) | `audit_events` | Pseudonymous (UUIDs, roles, actions) | Medium; integrity-critical | Platform admin; co-op admin (farm-scoped, excludes insurance/media) | External head anchor (hash only) |
| Privacy requests, legal holds | `privacy_requests`, `legal_holds` | Yes (requester's own words) | High | Requester (own); platform admin | Nobody |
| Request logs (method, path without query, status, client IP, request id) | stdout → operator's log store | Yes (IP) | Medium | Operator | Log store (operator decision, India-location question) |
| Weather observations, heat alerts | `weather_observations`, `environmental_alerts` | Linked to farm | Low–Medium | Farm access `environment` scope | — (comes *from* provider) |
| Backups (DB dump, media archive, inventory) | Operator backup location, AES-256-GCM encrypted | Everything above | High | Holder of `MC_BACKUP_KEY` | Off-host copy (operator) |
| Secrets (JWT/media key, DB/Redis passwords, storage keys, weather key, metrics token, backup key) | Secret files `/run/secrets/*` | — | Critical | Containers that need each one | Nobody |

Minimisation already in place: farm coordinates rounded (~1 km); capture location only with consent; client
file names are display-only; no media to external AI services; notifications carry IDs not phone numbers;
audit details avoid free text; requester free text never copied into the audit log.

## 3. Data flows and trust boundaries
```
 Phone (PWA, IndexedDB drafts)            [B1: internet → TLS edge]
   │ HTTPS (Caddy, HSTS)                                                       ┌──────────────┐
   ▼                                                                           │ Weather API  │
 edge (Caddy) ─▶ web (nginx, static + /api proxy) ─▶ api (FastAPI) ──egress──▶ │ (licensed)   │
                                                    │   │  │                   └──────────────┘
                     [B2: app → data network]       │   │  └─egress──▶ Object storage (private bucket, SSE)
                                                    ▼   ▼                       [B4]
                                          PostgreSQL   Redis (ACL)
                                                    ▲   ▲
                                                    │   │
                                                  worker ──spool volume──▶ media-sandbox  [B3: no network,
                                                                            (ffprobe/ffmpeg/OpenCV)   no secrets]
```
| Boundary | What crosses | Main threats |
|---|---|---|
| B1 Internet → edge/API | Credentials, tokens, uploads, records | Credential stuffing, token theft, IDOR, injection, upload abuse, DoS |
| B2 API/worker → DB/Redis | Queries, RQ jobs (pickled) | Lateral movement, job injection via Redis, SQL injection |
| B3 Worker → media sandbox | Untrusted media files; JSON results, thumbnails, previews back | Parser RCE (ffmpeg/OpenCV CVEs), resource exhaustion, result tampering |
| B4 App → object storage / weather | Media bytes, rounded coordinates, API key | Bucket exposure, key leakage in logs/URLs, provider outage |
| B5 Staff UI | Cross-farm reads, decisions, erasure | Over-broad access, insider misuse, unaudited reads, wrongful accusation |
| B6 Operator infrastructure | Backups, secrets, DB superuser | Backup theft, audit-chain rewrite, restore resurrecting erased data |

## 4. Threats and mitigations
| # | Threat (STRIDE) | Mitigation implemented | Residual risk / owner |
|---|---|---|---|
| T1 | Spoofing: password guessing / stuffing | Argon2id; per phone+IP (8/5 min) and per phone (20/5 min) limits **shared through Redis** across API instances, hashed keys; dummy hash for unknown users; registration limit per IP; password-change attempts limited | No breached-password check (ASVS 6.2.12); no MFA; phone ownership not verified (no OTP — cost/consent decision) |
| T2 | Spoofing: stolen token | 12 h JWT, `ver` claim revoked by password change / sign-out-everywhere / erasure; key rotation with a previous-key grace period | Tokens in `localStorage` (XSS would expose them; CSP `script-src 'self'` reduces XSS risk); no admin "revoke this user's sessions" UI (ASVS 7.4.5) |
| T3 | Elevation / IDOR across farms | Every route uses `get_farm_or_404` / `get_animal_or_404` / `accessible_farm_ids_query`; 404 for inaccessible; grant scopes ∩ role ceiling; separate health-write scope; owner-only sharing; staff cannot write farm data; regression tests (pytest + Playwright negative-authorisation spec) | Membership management is admin-only; no field-level redaction beyond scopes |
| T4 | Information disclosure: signed media links | HMAC link bound to asset+user+variant+expiry (≤10 min, no far-future exp); access re-checked on every request; streamed through the API (no bucket URLs); query strings never logged (app, nginx, Caddy filters) | Link is a bearer credential for ≤10 min if copied |
| T5 | Tampering / RCE via crafted media | API never parses media (magic-byte sniff only); worker never parses media; analyzer child: empty environment, `python -I`, rlimits (CPU, address space on Linux, file size, files, no core), wall-clock kill of the process group; ffmpeg restricted to `file` protocol and the demuxer of the sniffed container; production: separate container with **no network, no secrets, read-only root, no capabilities, no-new-privileges, CPU/memory/PID limits**; worker size-checks results and never decodes returned images | ffmpeg/OpenCV CVEs (352 HIGH/CRITICAL without upstream fix in the image on 2026-11-27) remain exploitable *inside* the sandbox; a compromised sandbox can falsify quality metrics/pHash or tamper with other in-flight spool jobs; no malware scanning (ASVS 5.4.3) |
| T6 | DoS: uploads, queue flooding | Declared size limits; 4 MiB chunk cap; 20 open uploads per user; abandoned parts purged after 48 h; job retries bounded; sandbox limits; 10 open privacy requests per user | No global per-IP request rate limit at the edge (operator: Caddy/LB rate limiting); no load test |
| T7 | Tampering via Redis (RQ pickles args) | Redis only on the internal `data` network; ACL user with password; dangerous commands removed | RQ deserialises job payloads: anyone with Redis write access can execute code in the worker |
| T8 | Repudiation / insider misuse | Hash-chained audit of staff state changes, case views/exports, **every platform-admin GET (`admin.read`) and admin media read**, privacy actions; external head anchoring procedure | Tamper-evident only: a DB superuser can rewrite the chain between anchors; anchoring is an operator job |
| T9 | Wrongful accusation from evidence flags | Flags never change case status, reject claims, or merge animals; UI and limitations say "not proof of fraud"; reviewer note required to resolve | Reviewer training (operator) |
| T10 | Disclosure via logs | Redacting filter (bearer tokens, `sig=`, passwords, connection-string passwords, Indian mobile numbers, JWTs); request log without query strings; httpx/boto logs silenced (weather key in query); weather errors drop the URL | Third-party logs (hosting, LB) are the operator's responsibility |
| T11 | Secrets exposure | No usable production defaults; production refuses to start on missing/weak secrets, default DB password, wildcard CORS, http origins, free weather tier, docs enabled; `_FILE` secret injection; secrets not in images/build args; gitleaks + trivy secret scan | Secret manager choice and rotation schedule (operator) |
| T12 | Bucket misconfiguration | Private bucket design (Block Public Access, bucket policy denying non-TLS and unencrypted puts), least-privilege app policy, SSE per write | Applied by the operator; not verified on a real account |
| T13 | Backup theft / restore resurrection | AES-256-GCM chunked encryption with authenticated final-chunk marker; key never stored with backups; restore refuses the live DB/storage and requires empty targets; erasure ledger + `reapply-erasures` after restore | Key custody; off-host copy; backup retention vs erasure timing (counsel) |
| T14 | Supply chain | Hash-pinned Python lockfile = tested versions; images pinned by digest; Actions pinned by SHA; pip-audit, npm audit, trivy fs/image, SBOM in CI | npm production deps with known moderate/high issues need major upgrades (react-router 7, zod 4); Debian ffmpeg CVEs without fixes |
| T15 | Data-location / processor risk | Region choice documented (Indian regions available); no media to third parties | Decision for operator + counsel (DPDP s.16 / Rule 15, CERT-In log location) |
| T16 | Children | Not handled: no age check | Counsel decision (DPDP s.9 / Rule 10) before pilot |

## 5. Assumptions
1. The host OS, container runtime and kernel are patched and administered by competent operators.
2. TLS terminates at the edge; the internal networks are not reachable from the internet.
3. PostgreSQL superuser credentials and backup keys are held by a small, named group (operator decision).
4. The media-sandbox container runs with the options in `deploy/compose.prod.yml`; running the analyzer
   with `MC_MEDIA_SANDBOX=subprocess` in production is refused by the configuration check.
5. Phones may be shared; the app clears cached API data on logout and keeps drafts per account.
