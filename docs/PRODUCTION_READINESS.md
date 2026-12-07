# Production readiness tracker

Status: **implemented** (code exists) · **verified** (code exists and the check under Evidence passed) ·
**blocked** (needs a person, account, budget, device or decision) · **deferred** (deliberately not done now).
Owners: *Eng* = development team · *Op* = operating organisation · *Counsel* = Indian privacy counsel ·
*Vet* = registered veterinarian · *Tamil* = native-speaking extension worker.

Baseline at the start of this pass (2026-11-27, branch `completion-pass-review-fixes`, HEAD `033b79d`, clean
tree): backend 65 passed (SQLite); vitest 12 passed; Docker, PostgreSQL and Redis not running.

## Release classification update (2026-12-08, branch `models-v1`)
Model release v1 adds trained lameness, muzzle, view-gate and BCS models behind quality gates. **Classification unchanged: engineering-complete, not pilot-ready, not production-ready.** The models are evaluated on public datasets only. Muzzle matching is not used in any insurance decision.

## Release classification (2026-12-07, branch `engineering-completion`)
**Engineering-complete for the scoped workflows 1–10. Not pilot-ready. Not production-ready.**

*Engineering-complete* here means: every workflow in docs/SPECIFICATION.md is implemented, and has passed the
automated gates and an executed, disposable production-topology rehearsal. It does **not** mean field-validated.

| Gate | Result (2026-12-07) |
|---|---|
| Backend tests | 141 passed on SQLite; 141 passed on disposable PostgreSQL 17 (`postgres:17-alpine` container) |
| Frontend | vitest 34 passed; `tsc -b` clean; `npm run build` OK |
| Browser e2e (Playwright, Chromium, Pixel 7 **emulation**) | 9 passed: farmer journey (register → farm → animals → real WebM → worker → result → history), farmer account, URL tampering, privacy request, erasure, insurer review + flag + decision, operator audit verify + job re-queue, negative authorisation, vet write / co-op / insurer / immediate revocation |
| Migrations with retained data | PostgreSQL 17 DB seeded by the pre-round code (users, farms, 4 processed recordings, media, results, timeline, audit), upgraded `242f068826f6 → a1b2c3d4e5f6`, downgraded, re-upgraded: all 29 tables' row counts identical; `alembic check` no drift; storage reconcile consistent |
| Production-topology rehearsal (`deploy/rehearsal/run.sh`) | **passed** (44 checks) on the integrated code: fail-closed config; Caddy TLS edge + headers; operator provisioned by CLI; 2 farmers, 3 recordings processed by worker + no-network sandbox; originals in S3 (SeaweedFS) with SSE; signed range read 206; cross-farmer 404; metrics + Prometheus scraping + 11 alert rules loaded; encrypted backup (DB + media) verified; isolated restore-test 6/6; erasure; restore-apply into a NEW database + NEW bucket with ledger re-application; stack switched to the recovered DB; erased farmer stays erased |
| CI on GitHub | executed on draft PR #1, run 47804505871: backend (SQLite, PostgreSQL 17, migration round trip + drift, prod config check, pip-audit), frontend (tests, tsc, build, npm audit), images (non-root, trivy, SBOM), repo scan (trivy fs) — **all success** |
| Dependency findings | npm production deps: 0 advisories after the react-router 7 / zod 4 / vite 8 / vitest 5 upgrades. Remaining: 4 moderate in the build-time chain vite-plugin-pwa → workbox-build → glob/minimatch (not shipped to browsers). Python: pip-audit clean in CI |
| Physical phones / weak field networks | **not run — no devices.** Procedure: docs/FIELD_TEST_PROCEDURE.md (unverified) |

Why it is not pilot-ready: every gate that needs people, devices or accounts is still open (section 11 and
PILOT_VALIDATION.md A–F): physical-phone and field-network tests; real consented media; veterinary sign-off of triage
and heat advice; Tamil native-speaker review; counsel decisions (data fiduciary, notice, retention, minors);
production accounts, domain, bucket/KMS, log store, alert routing and budget. Why not production-ready: all of the
above, plus no penetration test, no production-size restore drill or measured RTO, and the sandbox parser CVEs (§3).

### Previous classification (2026-11-27)
**Demo-ready.** Not pilot-ready, not production-ready.

Reason: the engineering controls for a secure single-VM deployment now exist and are tested (fail-closed
configuration, shared rate limiting, isolated media parsing, private object storage, privacy-request and
erasure workflow, encrypted backups with a passing isolated restore, CI with scanning). But every gate that
needs people or accounts is still open: no data fiduciary, grievance contact or approved notice; no
counsel-approved retention or age policy; no veterinary or Tamil sign-off; no real-phone/field/weak-network
testing; no real bucket, domain, TLS or log store; the production topology has never run end to end; no
penetration test. The pilot gate in PILOT_VALIDATION.md sections A–F is unchanged.

## 1. Configuration and secrets
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| No insecure production defaults (DB URL default without password; dev key only in dev/test) | verified | `app/core/config.py`; `test_production_defaults_are_refused`, `test_known_weak_values_refused_and_good_config_passes` | Eng |
| Production fails closed on missing/weak secret, default DB password, missing TLS mode, wildcard/http CORS, wildcard proxies, local storage, in-process sandbox, free/demo weather, docs on, missing contacts/notice approval | verified | `production_errors()`; `test_production_startup_fails_closed`; container run `docker run -e MC_ENV=production maaducare-api` → "refusing to start" (2026-11-27) | Eng |
| Secret injection via files (`MC_*_FILE`), none in images/build args/env blocks | verified | `test_file_secret_injection`; `docker compose -f deploy/compose.prod.yml config` shows no secret values in environment | Eng |
| Key rotation grace (`MC_SECRET_KEY_PREVIOUS`) | verified | `test_previous_key_accepted_during_rotation` | Eng |
| Secret manager product and rotation schedule | blocked | OPERATIONS.md §4 | Op |
| CORS and trusted proxy headers explicit | verified | `test_client_ip_trusts_forwarded_for_only_from_configured_proxy`; uvicorn `--no-proxy-headers` | Eng |

## 2. Transport and network
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| TLS at a maintained edge (Caddy auto-HTTPS, HSTS 1 y) | implemented | `deploy/Caddyfile` (`caddy validate` → valid) | Eng |
| Real domain, certificate, TLS check | blocked | needs domain + VM | Op |
| DB/Redis private; Redis ACL password; DB scram-sha-256 | implemented | `deploy/compose.prod.yml` (`data` network `internal: true`; no published ports — `compose config` check) | Eng |
| TLS to DB/Redis (ASVS 12.3.1) | blocked | not on the single-VM private network; required with managed services (`sslmode=verify-full`, `rediss://` enforced by config) | Op |
| Security headers (CSP, nosniff, Referrer-Policy, frame denial, Permissions-Policy, no-store) | verified | `test_security_headers_and_no_store`; `curl -I` on :8090 (2026-11-27) | Eng |
| Dev Compose clearly separate | verified | `docker-compose.yml` header, `MC_ENV: development`, localhost-only port | Eng |

## 3. Media and storage
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| S3-compatible adapter (private, SSE per write, multi-instance chunk staging, range reads) | verified (emulated) | `test_s3_chunks_resume_and_finalize`, `test_full_flow_on_s3_backend` (moto) | Eng |
| Real bucket: Block Public Access, policy, versioning, lifecycle, KMS | blocked | `deploy/s3/*` prepared, not applied | Op |
| Short-lived, re-authorised media access; no bucket URLs | verified | `test_revoked_grant_stops_signed_media_links`, `test_media_range_requests` | Eng |
| DB/object consistency on failure and deletion (`purged_at`, retry, reconcile) | verified | `test_failed_purge_is_retried`; reconcile in restore test | Eng |
| No media parsing in the API process | verified | `test_api_process_never_parses_media` (parsers poisoned in-process; flow still works) | Eng |
| Isolated parser: empty env, rlimits, timeout, `file`-only protocol, forced demuxer | verified | `test_sandbox_child_gets_no_secrets`, `test_sandbox_timeout_kills_child`, `test_ffmpeg_cannot_follow_playlist_references`; Linux container: all rlimits accepted | Eng |
| Separate no-network, no-secret, read-only, no-capability sandbox container | verified (local Docker) | container test 2026-11-27: uid 10001, `Network is unreachable`, read-only root, CapEff 0, NoNewPrivs 1, valid video processed, random bytes rejected; spool transport `test_spool_transport_with_separate_sandbox_service` | Eng |
| Residual: ffmpeg/OpenCV CVEs inside the sandbox (352 HIGH/CRITICAL, no upstream fix) | deferred | trivy 2026-11-27; split sandbox image / gVisor considered later | Eng |
| Malware scanning (ASVS 5.4.3) | deferred | not implemented; file-type checks are **not** malware scanning | Op/Eng |

## 4. Authentication, authorisation, audit
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| Shared (Redis) rate limiting; fallback never unlimited | verified | `test_redis_limiter_is_shared_between_instances`, `test_login_limit_enforced_through_redis` (real redis-server), `test_limiter_falls_back_when_redis_down` | Eng |
| Authorisation matrix: 11 actors × 15 resources (165 reads), every ID-bearing route (manifest test fails when a new route has no case), same-request revocation incl. signed links | verified | `test_role_workflows.py`; found and fixed: policy reads needed only profile scope; insurers could read health recordings; open-flag counts visible to vets/co-ops | Eng |
| Object/role authorisation on every route; regression tests | verified | test_9 suite, review-fix tests, `test_platform_admin_cannot_write_farm_data`, Playwright negative-authorisation spec (8/8 on 2026-11-27) | Eng |
| Revoked grants, view vs write health, session revocation, case decision rules | verified | existing + new tests (see TEST_PLAN.md) | Eng |
| Platform-admin reads audited | verified | `test_platform_admin_reads_are_audited`; Playwright asserts `admin.read` | Eng |
| External audit-head anchoring | implemented | `python -m app.cli audit-anchor`; procedure OPERATIONS.md §5; WORM location | Op |
| Staff and organisation provisioning, operator password reset (one-time password, sessions revoked), all audited | verified | `create-organisation`, `create-staff`, `reset-password` CLI; `test_ops_restore.py`; rehearsal step 6 (production has no other way to create staff) | Eng |
| Operator session revocation / deactivation | implemented | `revoke-sessions` CLI, `test_operator_can_revoke_a_users_sessions`; no UI (ASVS 7.4.5 partial) | Eng |
| Account recovery without admin | blocked | needs channel/provider/cost/consent/identity decision (no SMS added) | Op/Counsel |
| Breached-password check (ASVS 6.2.12), MFA | deferred | not implemented | Eng |

## 5. Privacy operations
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| Trackable rights/grievance requests with status, replies, due dates, audit | verified | `test_privacy_request_lifecycle_and_isolation`; Playwright privacy spec | Eng |
| Erasure across originals, derivatives, indexes, storage; holds; tombstones; ledger for restores | verified | `test_erasure_*`, `test_reapply_erasures_after_restore`; Playwright erasure spec | Eng |
| Bilingual notice, purposes, versions, withdrawal; not presented as legal approval | implemented | Settings → Privacy notice; draft warning until `MC_PRIVACY_NOTICE_REVIEWED` | Eng |
| Notice text approval, fiduciary, grievance contact, lawful purposes | blocked | PRIVACY_OPERATIONS.md §5 | Counsel/Op |
| Minors policy | blocked | no age check, no ID documents collected | Counsel |
| Retention schedule per category | blocked | proposal in PRIVACY_OPERATIONS.md §3 | Counsel/Op |
| Incident runbook (CERT-In vs DPDP) | implemented | INCIDENT_RESPONSE.md; contacts are placeholders | Op |
| Data-minimised logs | verified | `test_log_redaction`, `test_request_log_has_no_query_string`, `test_weather_customer_endpoint_uses_key_and_hides_it` | Eng |
| Log retention/location (CERT-In 180 days, Rules one year) | blocked | log store choice | Op/Counsel |

## 6. Backups, recovery, operations
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| Encrypted PostgreSQL + media backups, retention, verify | verified | `backup-create` / `backup-verify` on 2026-11-27; crypto tamper tests | Eng |
| Isolated full restore with DB/media consistency | verified (small, synthetic) | `restore-test` all six checks ok (BACKUP_RESTORE.md) | Eng |
| Disaster recovery into a new empty database + bucket, erasure ledger re-applied (`restore-apply`, `ledger-export`) | verified (rehearsal) | `test_ops_restore.py` (8); rehearsal step 12–13 on 2026-12-07 | Eng |
| Restore refuses a dump from a newer pg_dump | verified | `test_restore_refuses_dump_from_newer_pg_dump`; PostgreSQL 17 everywhere (found by the rehearsal: pg_dump 17 output failed on PG16) | Eng |
| Off-host copies, production-size drill, measured RTO, PITR | blocked | needs infrastructure | Op |
| RPO/RTO/availability/alert targets | blocked (proposed) | BACKUP_RESTORE.md, OPERATIONS.md §2 | Op |
| Monitoring metrics (readiness, DB, storage, queue, jobs, backup/restore age, sandbox heartbeat, overdue requests) | verified | `test_metrics_requires_token`, `test_ready_reports_storage` | Eng |
| Prometheus scrape + alert rules | verified (rehearsal) | `deploy/monitoring/` (11 rules, `promtool check rules` SUCCESS); rehearsal: target up, rules healthy, none firing | Eng |
| Alert routing to people | blocked | Alertmanager/receiver product and on-call people | Op |
| Incident, rollback, migration procedures; owner placeholders | implemented | INCIDENT_RESPONSE.md, OPERATIONS.md | Op |
| Worker fork safety (found during this pass) | verified | `test_fork_safety.py`; container e2e 8/8 after fix | Eng |

## 7. Supply chain and release
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| CI: backend (SQLite+PG), frontend, tsc, build, migrations, config check, scans, SBOM | verified | executed on GitHub 2026-12-07 (draft PR #1, run 47804505871): all four jobs success | Eng |
| Hash-pinned Python deps = tested versions | verified | `requirements.lock` / `requirements-dev.lock`; `pip-audit` → no known vulnerabilities (2026-11-27) | Eng |
| npm production deps | verified | majors upgraded 2026-12-07 (react-router 7, zod 4, @hookform/resolvers 5, vite 8, vitest 5, vite-plugin-pwa 2, tailwind 4); `npm audit --omit=dev` → 0. Remaining 4 moderate are build-time only (workbox-build → glob/minimatch) | Eng |
| Images non-root, pinned by digest, OS updates at build | verified | `USER 10001:10001` / `nginx`; digests in Dockerfiles/compose; trivy web image 0 HIGH/CRITICAL | Eng |
| Secret scanning | verified | gitleaks history + tree: 1 documented false positive (`.gitleaksignore`); `backend/.env` ignored, never committed | Eng |
| Migration backup/rollback guidance; upgrade test with data | verified | OPERATIONS.md §6; upgrade test 2026-11-27 | Eng |
| Release checklist; provider-neutral deployment | implemented | RELEASE_CHECKLIST.md, DEPLOYMENT.md | Eng |
| Cloud resources / deployment | blocked | needs explicit approval, accounts, budget | Op |

## 8. Weather and external services
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| Free Open-Meteo refused in production | verified | `test_weather_free_tier_and_demo_refused_in_production` | Eng |
| Licensed provider adapter (Open-Meteo customer API) with attribution, cache, outage behaviour, key hidden | verified | `test_weather_customer_endpoint_uses_key_and_hides_it`; existing outage test | Eng |
| Plan, contract, cost, call-volume confirmation | blocked | estimates in OPERATIONS.md §7 | Op |

## 9. Product validation
| Requirement | Status | Evidence | Owner |
|---|---|---|---|
| Browser walkthrough farmer + staff | partial | Built-in browser 2026-11-27: Tamil settings/privacy notice, request submission, staff privacy screen; Playwright covers farmer journey, account, privacy, erasure, insurer review + flag + decision, audit verify, job re-queue, negative authz (8/8 on the container stack). Not manually walked: vet and co-op screens this pass | Eng |
| Model flows end to end with real media (lameness, muzzle, BCS, insurer) | verified (emulation) | Playwright 13/13 on 2026-12-08 incl. `model-flows.spec.ts` through API + worker + sandboxed ONNX; docs/submission/EVIDENCE.md | Eng |
| Model outputs validated by a vet on local animals | blocked | no field data; models trained/evaluated on public datasets only (ml/*/MODEL_CARD.md) | Vet |
| Browser e2e for every role on the integrated code | verified (emulation) | Playwright 9/9 on 2026-12-07 incl. `staff-roles.spec.ts` (vet write scope, co-op, insurer request-evidence + decision, revocation) | Eng |
| Physical phones and weak networks | blocked | procedure written, **not executed** (no devices): docs/FIELD_TEST_PROCEDURE.md | Op/Eng |
| Accessibility audit with screen readers; mobile layouts on devices | blocked | needs devices/testers | Eng/Op |
| Real phones, weak networks, real recordings, vet review, Tamil review | blocked | PILOT_VALIDATION.md A–E (field protocols there) | Op/Vet/Tamil |

## 10. OWASP ASVS 5.0.0 Level 2 — selected requirements
Baseline: OWASP ASVS 5.0.0 (published 30 May 2025, https://github.com/OWASP/ASVS). Self-assessment by the
development team for selected requirements only — **not** a certification or an ASVS audit.
| ID | Requirement (paraphrase) | Status | Evidence / gap |
|---|---|---|---|
| v5.0.0-6.1.1 | Documented rate limiting for authentication | met | API.md, auth limits shared via Redis |
| v5.0.0-6.2.1 / 6.2.9 | Min 8 chars; allow ≥ 64 | met | schema 8–128 |
| v5.0.0-6.2.12 | Breached-password check | **gap** | not implemented |
| v5.0.0-6.3.1 | Brute-force / stuffing controls | met | per phone+IP and per phone, Redis |
| v5.0.0-11.4.2 | Password hashing with a computationally intensive KDF | met | Argon2id (library defaults) |
| v5.0.0-7.2.4 | New token on authentication | met | JWT issued per login |
| v5.0.0-7.4.1 / 7.4.2 | Logout/expiry; disabled account sessions end | met | `token_version`, `is_active` checked per request |
| v5.0.0-7.4.3 | Offer to end other sessions after credential change | met | password change bumps version |
| v5.0.0-7.4.5 | Admin can terminate a user's sessions | partial | CLI only, no UI |
| v5.0.0-8.2.1 / 8.2.2 / 8.3.1 | Function- and object-level authorisation at a trusted layer | met | `deps.py`; tests + e2e |
| v5.0.0-8.2.3 | Field-level access | partial | scope-based (health/media/insurance), no per-field policy |
| v5.0.0-2.4.1 | Anti-automation | partial | auth/upload/request limits; no edge rate limit configured |
| v5.0.0-5.1.1 / 5.2.1 / 5.2.2 / 5.3.2 / 5.4.1 | Documented types/sizes; size limits; magic-byte checks; server paths; ignore user filenames | met | recordings API, storage keys |
| v5.0.0-5.4.3 | Antivirus scanning | **gap** | not implemented |
| v5.0.0-16.1.1 / 16.2.1 / 16.2.2 | Logging inventory; who/what/when; UTC | met | OPERATIONS.md §3, JSON logs |
| v5.0.0-16.2.5 | No credentials/tokens in logs | met | redaction tests |
| v5.0.0-16.4.2 / 16.4.3 | Logs protected; shipped to a separate system | **gap (operator)** | log store not chosen |
| v5.0.0-13.3.1 / 13.3.2 | Secrets management; least privilege | partial | file injection + per-service secrets; vault product not chosen |
| v5.0.0-13.4.2 / 13.4.5 | Debug off; internal docs/monitoring not exposed | met | docs off in prod; metrics token + nginx block |
| v5.0.0-12.1.1 / 12.2.1 | TLS 1.2+/1.3 on all external HTTP | implemented, unverified | Caddy defaults; no deployed endpoint tested |
| v5.0.0-12.3.1 | TLS to DB/cache | **gap** on single VM | enforced by config only when `*_REQUIRE_TLS` |
| v5.0.0-3.4.1 / 3.4.3–3.4.6 | HSTS; CSP; nosniff; Referrer-Policy; frame-ancestors | met (HSTS unverified live) | headers tests; Caddyfile |
| v5.0.0-14.2.1 | No sensitive data in URLs | partial | signed media links carry a 10-min bearer signature and user UUID in the query (needed for `<img>`/`<video>`); never logged |
| v5.0.0-14.3.2 | `Cache-Control: no-store` | met | API middleware |
| v5.0.0-14.3.3 | No sensitive data in browser storage except tokens | **gap** | offline drafts (IndexedDB) and cached API reads by design for weak networks; cleared on logout |

## 11. Decisions needed (grouped)
1. **Legal / privacy (Counsel + Op):** fiduciary and processors; grievance contact; notice approval; lawful purposes; minors; retention per category and evidence-hold length; rights deadlines and identity checks; breach roles; data location (hosting, logs, backups); DPIA.
2. **Operations (Op):** hosting provider/region/VM; managed vs self-run PostgreSQL/Redis; object storage + KMS; domain/DNS; registry; secret manager; log store + retention; monitoring/alert routing; off-host backups; RPO/RTO/availability acceptance; on-call and owners; budget.
3. **Providers (Op):** weather plan (Open-Meteo customer API or alternative) and attribution placement; any SMS/OTP channel for account recovery (cost, consent, identity verification).
4. **Clinical / language / field (Vet, Tamil, Op):** triage rule and heat-advice sign-off; Tamil review of all strings (97 added on 2026-11-27); device, weak-network and real-recording protocols (PILOT_VALIDATION.md).
5. **Engineering follow-ups (Eng):** ~~npm major upgrades~~ (done 2026-12-07); malware scanning design; breached-password check; admin session-revocation UI; split sandbox image without the API code; weather request de-duplication by grid cell; production-topology rehearsal on a real provider bucket and domain (the local rehearsal passed 2026-12-07); physical-phone run of docs/FIELD_TEST_PROCEDURE.md; staff-provisioning and session-revocation UI; workbox-build advisory follow-up.
