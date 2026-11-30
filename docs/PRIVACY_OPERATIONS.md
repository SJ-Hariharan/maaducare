# Privacy operations

**Not legal advice and not a compliance statement.** This file records (a) what the primary sources say,
as read by the development team on 2026-11-27, (b) what the software implements, and (c) the decisions that
only the operating organisation and qualified Indian privacy counsel can make. Nothing here names an
organisation, officer or legal text that has not been supplied by the operator.

## 1. Primary sources consulted (accessed 2026-11-27)
| Source | Where | Notes taken |
|---|---|---|
| Digital Personal Data Protection Act, 2023 (No. 22 of 2023) | https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf | Notice s.5; consent & withdrawal s.6; legitimate uses s.7; fiduciary obligations s.8 (incl. processors s.8(2), safeguards s.8(5), breach intimation s.8(6), erasure s.8(7)); children s.9; SDF s.10; rights s.11–14; transfers s.16 |
| Commencement notification G.S.R. 843(E), 13 Nov 2025 | https://www.meity.gov.in/static/uploads/2025/11/c56ceae6c383460ca69577428d36828b.pdf | Immediate: s.1(2), 2, 18–26, 35, 38–43, 44(1),(3). One year: s.6(9), s.27(1)(d). Eighteen months: ss.3–17 (except 6(9)), s.27 (except (1)(d)), ss.28–34, 36, 37, 44(2) |
| DPDP Rules, 2025 — G.S.R. 846(E) | https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf | Rule 1(2): Rules 1, 2, 17–21 on publication; 1(3): Rule 4 after one year; 1(4): Rules 3, 5–16, 22, 23 after eighteen months |
| Corrigendum G.S.R. 892(E), 10 Dec 2025 | https://www.meity.gov.in/static/uploads/2025/12/3c7ebbae0e5456f493f486e6845df86b.pdf | Rule 1(3)–(4) wording changed to "publication in the Official Gazette" |
| DPDP (Removal of Difficulties) Order 2026, S.O. 5458(E), 5 Oct 2026 | https://www.meity.gov.in/static/uploads/2026/10/daf495a7b5798a3dfa72a944b51fc176.pdf | Wording fixes to s.9(1) and s.10(2)(c)(ii); commencement dates unchanged |
| CERT-In Directions No. 20(3)/2022-CERT-In, 28 Apr 2022 | https://www.cert-in.org.in/PDF/CERT-In_Directions_70B_28.04.2022.pdf | 6-hour reporting of Annexure I incidents; point of contact; NTP sync to NIC/NPL; ICT logs kept securely for a rolling 180 days "within the Indian jurisdiction" |
| CERT-In FAQs, May 2022 | https://www.cert-in.org.in/PDF/FAQs_on_CyberSecurityDirections_May2022.pdf | Q30 partial reports; **Q35 says logs may also be stored outside India if producible in reasonable time** (in tension with the Direction text); Q40 UTC allowed with time zone recorded; Q43 NTP hosts |
| CERT-In directions page | https://www.cert-in.org.in/Directions70B.jsp | Only the 2022 Directions, FAQs and the 27 Jun 2022 MSME extension are listed; no newer s.70B(6) directions found |

### Commencement dates — date arithmetic, not a legal opinion
The Rules gazette is dated **13 Nov 2025** (its e-gazette ID and the PIB backgrounder say 14 Nov 2025).
Counting from 13 Nov 2025: the one-year provisions (Rule 4 consent managers; Act s.6(9), s.27(1)(d)) began on
**13 Nov 2026**; the eighteen-month provisions (most fiduciary obligations: notice Rule 3, safeguards Rule 6,
breach Rule 7, retention Rule 8, contact Rule 9, children Rule 10, rights Rule 14, transfers Rule 15) fall on
**13 May 2027**. Secondary reports in early 2026 mentioned possible shortening; no amending notification was
found. **Counsel must confirm the applicable dates and obligations.**

### Rule details relevant to this product (as read; confirm with counsel)
- Rule 3: itemised, self-contained notice; withdrawal as easy as giving consent; how to exercise rights and complain to the Board.
- Rule 6: encryption/obfuscation, access control, access logging/monitoring, backups, **logs and personal data kept one year** for detection/investigation, processor contract clauses.
- Rule 7: intimation to each affected principal **without delay**; to the Board **without delay**, and a detailed report **within 72 hours** of becoming aware.
- Rule 8(3): personal data, traffic data and processing logs kept **at least one year** for Seventh Schedule purposes. (The Third-Schedule inactivity-erasure classes — large e-commerce, gaming, social media — do not appear to cover this product; counsel to confirm.)
- Rule 9: publish business contact of the DPO/responsible person; include it in every rights response.
- Rule 10: verifiable consent of a parent for children.
- Rule 14(3): grievance response period "not exceeding ninety days" (the 90-day cap is worded for grievances; PIB applies it more widely).

## 2. What the software implements
| Capability | Implementation | Evidence |
|---|---|---|
| Itemised notice + purposes + version | `GET /api/v1/privacy/notice`; Settings → "Privacy notice" (Tamil/English): purposes, required vs optional, notice version, consent history; shows **"draft, not yet approved"** until `MC_PRIVACY_NOTICE_REVIEWED=true`; contact shows "Not published yet" until the operator sets it | `test_privacy_notice_endpoint_has_no_invented_contacts`; vitest `privacy.test.tsx`; browser walkthrough (Tamil) 2026-11-27 |
| Consent withdrawal applied to past data | Research flag cleared on earlier recordings; capture locations deleted | existing tests (2026-11-26) |
| Rights / grievance requests | Farmer: access, correction, erasure, grievance, consent question, other; tracked statuses; staff reply shown to requester; due date (`MC_PRIVACY_REQUEST_DUE_DAYS`, default 30 — internal target only) with overdue flag and metric | `test_privacy_request_lifecycle_and_isolation`; Playwright "privacy request" spec |
| Self-service copy of data | `GET /api/v1/privacy/export` (JSON, audited) | `test_self_service_export_contains_only_own_data` |
| Erasure | Operator-executed after identity check: purges originals + derivatives, clears SHA-256/pHash/locations/file names, deletes identifiers, notifications, weather rows; redacts free text; anonymises and deactivates the account (all tokens revoked); revokes grants; keeps anonymised tombstone rows, consent history and the audit chain; **insurance evidence and anything under a legal hold is retained and counted**; idempotent re-run | `test_erasure_*` (3 tests); Playwright "erasure" spec |
| Legal holds | Account/farm/animal/case holds with reason + reference; release; audited | `test_erasure_purges_media_anonymises_account_and_respects_holds` |
| Restore-time deletion | Every erasure writes `ledger/erasures/<request>.json` (UUIDs only); `python -m app.cli reapply-erasures` after any restore | `test_reapply_erasures_after_restore` |
| Deletion consistency | `purged_at` set only when original + derivatives are gone; sweeper retries | `test_failed_purge_is_retried` |
| No auto-accusation | Evidence flags never change case status | existing tests + UI copy |

## 3. Retention map — PROPOSAL for counsel (no period is in force until approved)
| Category | Proposed handling | Basis to confirm | Implemented today |
|---|---|---|---|
| Account & profile (phone, name, language) | Keep while the account is active; erase on approved request; consider inactivity review | DPDP s.8(7); Rule 8 | Erasure on request (operator-executed); no inactivity job |
| Consent history | Keep for the life of the account + a period to evidence consent | s.6(10) burden of proof | Retained on erasure |
| Farm/animal records, observations, vet records | Keep while useful to the farmer; erase with account | Purpose limitation | Erasure on request |
| Media (originals, derivatives) | Keep while linked to an active animal/purpose; erase with account; **insurance evidence: hold until claim + dispute period ends** (insurer/counsel to set) | s.8(7)(a) exceptions; insurer's regulatory duties | Evidence retained; holds; no automatic expiry |
| Insurance cases & evidence | Keep for the period required by the insurer's regulator/contract | Insurer obligations | Retained; legal holds |
| Audit log (hash chain) | Keep ≥ 1 year (Rule 6(e) / 8(3)); pseudonymous; never edited | Rules 6, 8(3) | Retained indefinitely; no pruning job |
| Security / ICT logs (request logs, proxy, DB) | Rolling **≥ 180 days** (CERT-In) and **≥ 1 year** for processing logs (Rule 8(3)) — reconcile the two; location per Direction (iv) vs FAQ Q35 | CERT-In 2022; DPDP Rules | App emits structured logs; retention/location is the log store's (operator) |
| Backups | Encrypted; proposed 35 days (`MC_BACKUP_RETENTION_DAYS`), then destroyed; erased data disappears from backups when they expire; restores re-apply the erasure ledger | Rule 6(d) continuity; s.8(7) | Implemented with default 35 |
| Object-storage versions | Non-current versions expire (placeholder 35 days in `deploy/s3/lifecycle.json`) — this bounds how long erased media bytes survive | s.8(7) | Configuration example only |
| Privacy requests | Keep request metadata ≥ 1 year after closure; requester free text cleared on erasure | Rule 14 | Free text cleared on erasure |

## 4. Rights-request procedure (for operator staff)
1. Request arrives (app or offline channel). Staff open **Staff → Privacy requests**.
2. **Verify identity** using the organisation's approved procedure (e.g. call-back to the registered number,
   in-person check by a field officer). The app does not implement identity verification and must not be
   used to collect identity documents.
3. Set status `in_progress` / `waiting_for_requester`; write the reply the requester will see.
4. Access: ask the farmer to use "Download a copy of my data", or export on their behalf.
5. Correction: correct through the normal UI (farmer) or ask the farmer to; staff cannot edit farm data.
6. Erasure: check holds (insurance claims, legal instructions). Type `ERASE` and execute. If the result is
   `on_hold`, tell the requester what was kept and why; re-run when the hold is released.
7. Close with `completed` or `rejected` (a reason is mandatory and is shown to the requester).
8. Include the published contact details in every response (Rule 9).

## 5. Decisions required from the operating organisation and counsel
1. Who is the **Data Fiduciary** (co-operative, insurer, NGO, university, company?) and who are **Data Processors** (hosting, storage, weather, support vendors); processor contracts (Rule 6(f)).
2. Grievance / DPO contact to publish (`MC_DATA_FIDUCIARY_NAME`, `MC_GRIEVANCE_CONTACT_*`).
3. Approval of the Tamil and English notice and consent texts; then set `MC_PRIVACY_NOTICE_REVIEWED=true` and bump `NOTICE_VERSION`.
4. Lawful purposes and whether research use stays consent-based.
5. **Age policy** — whether minors may register; if not, how to state it; if yes, a reviewed Rule 10 design (no identity documents are collected today).
6. Retention periods per category (section 3), insurance evidence hold length, backup retention, storage version expiry.
7. Rights-request deadlines and identity-verification procedure; who may execute erasure.
8. Breach responsibilities: who notifies CERT-In (6 h), the Board and affected principals (Rule 7); see INCIDENT_RESPONSE.md.
9. Data location / cross-border processing (hosting region, log store, backups, weather provider).
10. Whether a DPIA is required or desirable before the pilot.
