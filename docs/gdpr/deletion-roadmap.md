# GDPR erasure — how it works, and what is open

**Owner:** Engineering
**Status (2026-12-31):** erasure on request, requests the office files on
someone's behalf, the Art. 15 bundle and the replay after a restore are in
place. Open: statutory data kept for a period and then scrubbed (see the end).

This page describes the code as it is. When the erasure flow changes, change
this page in the same commit.

---

## How a deletion request runs

"Office" in the brackets below means the roles office, management and admin.

1. **Self-service request.** `POST /api/gdpr/request-deletion/` creates a
   `DeletionRequest` in `pending_email` and sends a confirmation link that is
   valid for 24 hours (email `gdpr.deletion_confirm`). Retention obligations
   are not checked here: the right to erasure stands, only its execution waits
   (Art. 17(3)). A new request cancels the person's earlier one while that is
   still unconfirmed. One that already waits for the office stays, with its date.
2. **Confirmation.** `POST /api/gdpr/confirm-deletion/<token>/` needs no login
   — the token is the proof. It moves the request to `pending_admin` and emails
   the tenant office (`gdpr.deletion_pending_admin_office`, without personal
   data).
3. **Requests the office files.** A person may ask by email, letter, phone or
   in person, also without a login.
   `POST /api/gdpr/admin/members/<id>/erase/` and
   `POST /api/gdpr/admin/resellers/<id>/erase/` (office + step-up) record who
   filed the request and how the person asked, skip the email step and run it
   straight away. If the person's own request already waits for the office, the
   filed one replaces it and keeps its date, from which the answer is due. For a
   login that belongs to no member or reseller (a former
   employee's, or an invitation nobody accepted),
   `POST /api/gdpr/admin/users/<id>/erase/` does the same; only an admin can
   call it (admin + step-up), as only admins manage logins. Nothing erases such
   a login automatically.
4. **Approval.** Every request needs the office's approval — there is no
   per-tenant or per-role opt-out.
   `POST /api/gdpr/admin/approve-deletion/<id>/` (office + step-up) runs the
   erasure; `POST /api/gdpr/admin/reject-deletion/<id>/` (office) needs a
   reason. The office works the queue on the members area's data-protection
   page (`/members/data-protection`). Nobody decides about a login above their
   own: the request of a person whose login has the admin role can be
   previewed, approved and rejected only by an
   admin (`gdpr.erasure_needs_admin`), one whose login has the management role
   only by the management or an admin (`gdpr.erasure_needs_management`), both
   HTTP 403. The request then stays in `pending_admin`.
5. **Execution checks retention first.** While the subject has open coop
   shares (a payback still due on a paid share included; a cancelled share
   nobody paid for blocks only before the exit date), a member loan not yet paid
   back, active subscriptions, open charges or unpaid finalized invoices (credit
   notes, and invoices a storno cancelled, don't count), it refuses with `gdpr.retention_active` (HTTP
   409, the reasons in `details`). The request then stays in `pending_admin`
   until the office has resolved them and approves again.

`GET /api/gdpr/admin/preview-deletion/<user_id>/` (office, writes nothing)
shows what an erasure would change and what blocks it, read from the same
sources the execution uses.

## What an erasure does

`GDPRService.anonymize_subject` (in `jasmin-core/django-core/apps/gdpr/services/`)
runs in one transaction for an `ErasureSubject` — a login user, a member, a
reseller, or any combination of them:

- Each field is scrubbed or replaced by a placeholder as
  `apps/gdpr/field_classes.py` classifies it: those of `accounts.JasminUser`,
  `commissioning.Member`, `Subscription`, `CoopShare`, `CoopShareTransfer`,
  `ShareDelivery`, `MemberLoan`, `Reseller`, `ContactEntity`,
  `UserInvitation`, `ConsentRecord`, `notifications.EmailLog` and
  `payments.BillingProfile`, and the `note` of a reseller's orders, delivery
  notes and invoices, of their lines and of the planned and documented amounts
  that copy it. A guard test fails when a new field that looks like personal
  data has no classification.
- A contact a delivery station also runs on stays, as the station needs it;
  only its `order_email`, which serves the reseller alone, is cleared.
- Side channels: email-log recipients, subjects and errors; invitation
  addresses; consent IP addresses and user agents; the login records of
  django-axes (deleted); the audit-log entries of the records it touched (their
  `changes` and label wiped).
- An invitation still open for the login is cancelled, so its link can't
  activate the erased login.
- Files on disk: the avatar is deleted. The SEPA files and the reseller's invoice
  and delivery-note PDFs/XML stay until the nightly sweep deletes them at the end
  of their own retention (below), and the offer PDFs sent to a reseller until
  `cleanup_offer_pdfs` does after six full calendar years, with or without an
  erasure.
- A cooperative share that was requested but never confirmed or paid, and then
  rejected or cancelled, is deleted.
- A reseller's organic certificates are deleted, unless the farm bought from them
  within the retention period: they prove those purchases were organic. The
  nightly sweep deletes them once the period of the last purchase has ended.
- A `DeletionLog` row records the erasure.

`anonymise_long_cancelled_members` (daily, 03:00) erases ex-members ten years
after their exit, with a login or without one, tenant by tenant through
`apps.shared.tenants.sweep.for_each_tenant`. A login that also holds a staff or
customer role outlives its member: the sweep erases the member alone and
releases the login, which keeps its account and loses only the member role
(`ErasureSubject.of_ex_member`).

It also erases rejected applicants and trial members who never joined
(`lapsed_applicants`): six months after the rejection or the end of the trial,
ten years if they were charged, paid for a cooperative share or had a regular
subscription. It leaves them alone while the farm is in onboarding mode.

The same task erases a reseller (`lapsed_resellers`) ten years after the end of
the calendar year of its last order, delivery note or invoice, or of the farm's
last purchase from it, made or planned, whichever is latest. A reseller with no
order, delivery note, invoice or purchase is kept, and so is an active seller or
supplier. One the farm only bought from also stays while it is an active customer
or donation recipient. Its login goes with it, unless the login is also a
member's or holds a staff role: then the reseller is erased alone and the login
released from it (`ErasureSubject.of_ex_reseller`). An invoice the reseller still
owes blocks the erasure, and the operator is told.

The same task deletes the SEPA files of billing runs and the PDF and XML files of
invoices and delivery notes (`expired_files`) ten years after the end of their
calendar year, for everyone, erased or not, an invoice still owed included. The
rows stay, and a document without a date keeps its files.

It also deletes a deletion request that ended without an erasure (rejected,
cancelled by a newer one, or never confirmed) three years after that, and empties
its two IP addresses after 90 days (`prune_deletion_requests`). Executed requests
stay, and so does one still waiting for the office.

## Access requests (Art. 15)

`GET /api/gdpr/my-data/` (the person themselves),
`GET /api/gdpr/admin/members/<id>/subject-access/` /
`GET /api/gdpr/admin/resellers/<id>/subject-access/` (office + step-up) and
`GET /api/gdpr/admin/users/<id>/subject-access/` (admin + step-up) return
`GDPRService.get_subject_access_bundle`; every top-level key is present even
when empty.

## After a restore

A restore rolls every tenant's deletion log back together with the data the
logged erasures removed. The backup container therefore keeps a copy outside
the database: `backups/backup.sh ledger` merges every tenant's log into one
ledger every 10 minutes (an email address only as its SHA-256), never drops an
entry, and pushes an encrypted copy off-host. After the database restore,
`replay_gdpr_deletions` reads that ledger from its file and re-runs the erasure
for every subject the restored data holds again and writes the log rows back.
The restore marks the database it puts in place, and backend and huey start on
it only once a real run of the replay has removed that mark. A log row without
a login names a member or a reseller erased without one, so a login the
restored member or reseller is linked to is released again, not erased. The whole procedure is
in the header of `backups/restore.sh`; `scripts/restore_drill.sh` dry-runs the
replay on every drill. A subject whose retention obligation came back with the
restore is listed instead of erased, for the office to re-enter what the
restore undid (a share paid back, an invoice settled) and then erase.

A restore leaves full copies of the database that no later erasure reaches:
the database it replaced (`<db>_pre_restore_<UTC time>`), a restored copy a
run left unswapped (`<db>_restore`), and the restored copy a swap back sets
aside (`<db>_restored_<UTC time>`). Each is kept only until the restored data
has proven good, and `scripts/deploy.sh` lists them with their size on every
deploy that finds the database running, until they are dropped.

---

## Open work

- **Statutory data kept for a period, then scrubbed.** `FieldClass.PII_RETAINED`
  and a `DeferredAnonymization` cron that scrubs such fields once their
  retention window ends are not built.

---

## Pattern reference

- **GDPR services** — `apps/gdpr/services/`: one mixin per concern
  (anonymization, retention, deletion workflow, subject access, preview),
  assembled into `GDPRService` in its `__init__.py`.
- **Encrypted-field handling** —
  `apps/shared/super_admin/management/commands/rotate_field_encryption.py`
  (iterating and rewriting ciphertext rows in chunks).
- **Per-tenant periodic jobs** — `apps.shared.tenants.sweep.for_each_tenant`.
- **Domain errors → HTTP** — `apps/gdpr/errors.py` (`raise SomeError` → DRF
  returns its code through `core.exception_handler`).
