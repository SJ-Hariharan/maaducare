# Institutional staff workflows

These steps reflect the staff pages and API handlers currently in this worktree. “Works” means the route and UI flow
are implemented; “fixed” identifies Package D changes in this round. Staff sessions start after an operator creates the
organisation and staff account using `python -m app.cli create-organisation`, `create-staff`, and `reset-password`.
No staff account is self-registered.

## Veterinarian / field officer

1. Sign in at `/staff`. The dashboard shows the organisation, farms and animals shared under the profile grant, recent
   recordings, and high-risk triage items from the last seven days. **Works.** API: `GET /institution/overview`.
2. Open `/staff/farms`, then a farm and animal. Animal detail shows profile, health timeline, observations and triage
   when health scope is shared; recording media appears when media scope is shared. **Works.** APIs:
   `GET /institution/farms`, `GET /farms/{farm_id}/animals`, `GET /animals/{animal_id}`,
   `GET /animals/{animal_id}/timeline`, `GET /animals/{animal_id}/observations`, `GET /recordings?animal_id=…`.
3. Follow up on the high-risk queue by opening the animal and recording a veterinarian-authored finding/treatment.
   The form is visible only when the grant has `can_add_health_records`; read-only grants display the scope explanation.
   **Works.** API: `POST /animals/{animal_id}/vet-records` (requires `health_write`).
4. Verify an ear tag only after physical inspection. **Works.** API:
   `POST /animals/{animal_id}/identifiers/{ident_id}/verify` (vet only, write grant).
5. Print the health history for referral. **Works.** API: `GET /animals/{animal_id}/export`.

## Co-operative administrator

1. Sign in at `/staff`. The dashboard shows the shared farm count, the seven-day health attention queue and heat alerts.
   **Works.** API: `GET /institution/overview`.
2. Open `/staff/farms` and a farm to see shared animals and the environment/heat view. Health details appear only with
   health scope. The insurer case list is not shown. **Works.** APIs: `GET /institution/farms`,
   `GET /farms/{farm_id}/animals`, environment endpoints.
3. Inspect permitted audit history at `/staff/audit`. Co-op reads are restricted to shared-farm, non-insurance,
   non-flag and non-media events. **Works.** API: `GET /admin/audit`.
4. Policy details require insurance scope. **Fixed in this round:** `GET /animals/{animal_id}/policies` now checks the
   insurance scope instead of profile scope. The count of open evidence flags is still serialized for all animal
   viewers by `api/serial.py`, which is outside Package D's allowed files; see Requests to the lead.

## Insurer / reviewer

1. Sign in and open `/staff/cases`. Filter the paged list by case status. **Works; pagination fixed in this round.**
   API: `GET /insurance/cases?status=…&limit=…&offset=…`.
2. Open a case to inspect farmer-submitted evidence, registration media, checklist gaps, timeline and neutral evidence
   flags. Media links are short-lived and are re-authorized on every fetch. The recording read endpoints expose only
   insurance-purpose recordings linked to an insurance-accessible case. **Works; recording scope fixed in this round.**
   APIs: `GET /insurance/cases/{case_id}`, `GET /recordings`, `GET /recordings/{rec_id}`,
   `GET /media/{asset_id}/content`.
3. Acknowledge, dismiss or confirm a flag with a reviewer note on the case page or `/staff/flags`. Flags do not change
   claim status or merge animal records. **Works.** API: `PATCH /evidence-flags/{flag_id}`.
4. Request more evidence with requested roles and a note, or record a human decision with a reason. **Works.** API:
   `POST /insurance/cases/{case_id}/actions`.
5. Export a printable case report with `/insurance/cases/{case_id}/report`. **Works.** The screen opens the report in a
   new tab for printing/saving.

## Platform administrator / operator

1. Create institutions and staff credentials using the CLI commands noted above. **Works in lead-owned CLI**; Package D
   does not change account administration.
2. Review `/staff/privacy` for requester status, due date, holds and erasure report. Update request status/note, place
   and release holds, or execute erasure only after the operator's out-of-band identity checks. **Works.** APIs:
   `GET /admin/privacy/requests`, `PATCH /admin/privacy/requests/{req_id}`,
   `POST /admin/privacy/requests/{req_id}/erase`, `/admin/legal-holds`.
3. Review `/staff/jobs`; requeue failed or queued work from a job card. The list refreshes every five seconds and is
   paged. **Works.** APIs: `GET /admin/jobs?limit=…&offset=…`, `POST /admin/jobs/{job_id}/requeue`.
4. Review `/staff/audit`; verify the hash chain from its header action. All successful platform-admin GET requests are
   audited by middleware. The event list is paged. **Works.** APIs: `GET /admin/audit`, `GET /admin/audit/verify`.

## Shared list and access states

- Cases, flags, jobs, audit events and privacy requests use `limit`/`offset` paging with previous/next controls.
  **Fixed in this round.**
- Empty states now explain when staff farms/animals, case evidence, case history, recordings, flags, audit events or jobs
  have no items. API failures are surfaced; detail pages translate access 403/404 to a no-longer-shared message.
  **Fixed in this round.**
- A 401 clears the session, but staff sign-in currently returns to `/staff` rather than the original page. **Gap assigned
  to the lead** because shared auth/client files are outside Package D's file ownership.
- The policy list is now hidden without an insurance grant. Animal serialization still returns `open_flag_count` to
  non-insurance roles; **lead change needed** in the shared serialisation helper.
