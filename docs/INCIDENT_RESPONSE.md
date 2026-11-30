# Incident response runbook

Contacts are **placeholders** until the operating organisation supplies them. Do not fill them with
guesses. Legal reporting duties must be confirmed by counsel (see PRIVACY_OPERATIONS.md section 1).

## Contacts (operator to complete)
| Role | Name | Phone | Email | Backup |
|---|---|---|---|---|
| Incident lead (on-call) | _TBD by operator_ | | | |
| CERT-In Point of Contact (Directions 2022, clause iii) | _TBD_ | | | |
| Data protection / grievance officer | _TBD_ | | | |
| Legal counsel | _TBD_ | | | |
| Hosting / storage provider support | _TBD_ | | | |
| Communications to farmers (Tamil) | _TBD_ | | | |

CERT-In reporting channels as published in the 2022 Directions: incident@cert-in.org.in, phone 1800-11-4949,
fax 1800-11-6969 (verify on cert-in.org.in before use).

## Two different reporting regimes — do not merge them
| | CERT-In (IT Act s.70B(6), Directions 28 Apr 2022) | DPDP Act s.8(6) / Rule 7 (from the dates counsel confirms) |
|---|---|---|
| Trigger | Any Annexure I incident (20 types, incl. unauthorised access, data breach, data leak, malicious code, attacks on cloud systems, DoS) | Personal data breach |
| To whom | CERT-In | Data Protection Board **and** each affected data principal |
| When | **Within 6 hours** of noticing / being told; partial information allowed, complete later (FAQ Q30) | Principals and Board: **without delay**; detailed report to the Board **within 72 hours** of becoming aware |
| Content | Annexure I/II details | Rule 7(1): nature, extent, timing, likely consequences, mitigation, steps the person can take, contact. Rule 7(2)(b): facts, reasons, mitigation, who caused it, remedial measures, report on intimations |
| Logs | Must be able to provide ICT logs (rolling 180 days) | Rule 6(e): logs kept one year |

## Severity
| Level | Examples | First response |
|---|---|---|
| SEV1 | Media or personal data exposed outside authorised users; credential or key leak; audit-chain break not explained by maintenance; ransomware | Incident lead immediately; start the 6-hour CERT-In clock; preserve evidence |
| SEV2 | Service down > 1 h; backups failing > 48 h; media sandbox compromise suspected without evidence of exfiltration | Within 1 hour |
| SEV3 | Single job failures, degraded weather, one-off errors | Next working day |

## Procedure
1. **Detect & record**: time (UTC + IST), who noticed, what. Open an incident log outside the affected system.
2. **Contain** (choose what applies):
   - Rotate `MC_SECRET_KEY` (keep the old one as `MC_SECRET_KEY_PREVIOUS` only if tokens must stay valid; for a key leak, do **not** keep it) — all sessions and media links become invalid.
   - Revoke storage access keys; rotate DB/Redis passwords (secret files) and restart services.
   - Stop the `media-sandbox` and `worker` if parser compromise is suspected (uploads still queue safely; jobs resume later).
   - Block offending IPs at the edge; sign an account out everywhere or deactivate it with `python -m app.cli revoke-sessions <user-uuid> [--deactivate]` (audited; there is no UI for this yet).
3. **Preserve evidence**: export container logs, `audit-anchor` output, `/api/v1/admin/audit` and `GET /admin/audit/verify` results, storage access logs, DB snapshot. Do not wipe hosts before copies are made.
4. **Assess personal-data impact**: which tables/objects, how many farmers, which purposes (use THREAT_MODEL.md data inventory).
5. **Report**: CERT-In within 6 hours if an Annexure I incident; DPDP intimations per counsel; insurers/co-operatives per contracts.
6. **Recover**: restore from backup if needed (BACKUP_RESTORE.md), then `reapply-erasures`, `storage-reconcile`, audit verification.
7. **Notify farmers** in Tamil and English, through the channel counsel approves (in-app notification exists; SMS needs a provider decision).
8. **Review**: root cause, timeline, actions, owners; update this runbook and the threat model.
