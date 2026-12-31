# Data retention policy

**Owner:** Operations
**Last reviewed:** 2026-12-31
**Next review:** 2027-06-03 (annual)

This policy defines how long each data category is retained on the
Jasmin Platform and what mechanisms enforce it. It is the authoritative
answer to audit questions like:

- *"How long do you keep invoices?"* (GoBD §147 / BAO §132)
- *"How long after a member leaves do you keep their personal data?"* (DSGVO Art. 5(1)(e))
- *"How long do you keep change-history / log data?"*

## Summary table

| Data category | Retention | Enforcement | Rationale |
|---|---|---|---|
| Finalized invoices (`InvoiceReseller`, `InvoiceResellerContent`, ZUGFeRD XML, PDF) | **10 years** from the end of the calendar year of the invoice's date, or of its finalizing when that is later; then the PDF and the XML are deleted, for everyone, erased or not, an invoice still owed included. The rows stay | `FinalizedProtectedMixin` blocks deleting the rows; the anonymisation cron deletes the files (`apps/gdpr/services/expired_files.py`, daily 03:00) | GoBD §147 AO (DE), BAO §132 (AT) |
| Finalized delivery notes (`DeliveryNoteReseller`, `DeliveryNoteContent`, PDF) | **10 years** from the end of the calendar year, counted the same way; then the PDF is deleted. The rows stay | Same as above | Same — accompanying commercial document |
| Finalized orders (`Order`, `OrderContent`) | **10 years** from the end of the calendar year; the rows stay after that too, and an order has no file | `FinalizedProtectedMixin` blocks delete | Same — pre-document, but part of the audit trail |
| SEPA files of the billing runs (`BillingRun.sepa_xml_export`: name and IBAN of every member debited, in clear text) | **10 years** from the end of the calendar year of the collection date, then the file is deleted, for everyone. The run and its charges stay | The anonymisation cron (`apps/gdpr/services/expired_files.py`, daily 03:00) | HGB §257, GoBD §147 AO (DE) |
| Offer PDFs sent to resellers (`OfferPdf`) | **6 years** from the end of the calendar year they were sent in; one that was never sent, **7 days**, until the next weekly run | `cleanup_offer_pdfs` (`apps/commissioning/tasks.py`, Huey periodic task, Sundays 02:50) deletes row and file; an erasure of the reseller doesn't | Sent commercial letters: HGB §257, GoBD §147 AO (DE) |
| Member master data — active members | **For the duration of membership** + 10 years from the day the cancellation takes effect | DB row + backups; no automatic deletion | Tax law (joint liability for membership fees, SEPA mandate records) |
| Ex-member personal data | **10 years** from the day the cancellation takes effect, then **anonymise** (replace PII with NULL while keeping aggregate/sequence integrity) | Anonymisation cron (see ACTION below) | DSGVO Art. 5(1)(e) "storage limitation"; balanced against tax-law obligation |
| Rejected applicants, and trial members who never join (`Member`, its login) | **6 months** after the rejection or the end of the trial, then **anonymise**; **10 years** if they were charged for anything, paid for a cooperative share or had a regular subscription. A trial member without a subscription counts from their admission, and nobody before 6 months have passed since they or their last subscription were entered. An undecided application, an applicant invited again, a trial member on the waiting list or with cooperative shares requested, and a lender are kept | The same anonymisation cron, except while the tenant is in onboarding mode (`apps/gdpr/services/lapsed_applicants.py`) | DSGVO Art. 5(1)(e): no contract, or one that is over; charges are accounting records (GoBD §147 AO) |
| Reseller personal data (`Reseller`, its `ContactEntity` and login) | **10 years** from the end of the calendar year of the reseller's last order, delivery note or invoice, or of the farm's last purchase from it, made or planned, whichever is latest; then **anonymise**. Kept: a reseller with no order, delivery note, invoice or purchase; an active seller or supplier; and one the farm only bought from while it is an active customer or donation recipient | The same anonymisation cron (`apps/gdpr/services/lapsed_resellers.py`), unless an invoice is still owed; a login that is also a member's or staff's stays, released from the reseller. After an erasure on request the `OrganicCertificate` rows stay until the period of the last purchase from the reseller has ended | HGB §257, GoBD §147 AO (DE); DSGVO Art. 5(1)(e) |
| Logins without a member or reseller (`JasminUser` of an employee, or of an invitation nobody accepted) | **No automatic deletion**; erased on request | None: an admin erases it under Users (`POST /api/gdpr/admin/users/<id>/erase/`) | No period has been set |
| Employees, weekly staff plans, Saturday shifts and absences (`Employee`, `WeeklyPlan`, `Absence`) | **No automatic deletion.** An employee with a planned day or an absence on record can be set to inactive, but not deleted, and weekly plans of past weeks can't be changed. The office can remove absences; a sync with the HR system removes one it doesn't have, also one entered by hand, from last year on | None: no periodic task deletes them, and neither an erasure nor the data export (`my-data`) covers them | No period has been set |
| Support tickets (`SupportTicket`, `SupportTicketMessage`) | **180 days** after the last activity (a message or a change of status) in a resolved or closed ticket; **1 year** after it in any other | `prune_old_support_tickets` (`apps/shared/support/tasks.py`, Huey periodic task, daily 04:50) deletes the ticket and its messages | DSGVO Art. 5(1)(e); the free text can name members |
| Email log (`EmailLog`) | **90 days**; a row still pending or failed, **1 year** | `cleanup_stale_email_logs` (`apps/notifications/tasks.py`, Huey periodic task, daily 02:15) | Long enough to answer "did this member get the invoice?"; DSGVO Art. 5(1)(e) |
| Background jobs (`BackgroundJob`), finished or failed | **90 days** | `prune_old_background_jobs` (`apps/notifications/tasks.py`, daily 02:20) | A bulk send's result names its recipients, so it follows the email log |
| Share import batches (`ShareImportBatch`) | Failed or only previewed: **90 days**; applied ones are kept | `cleanup_stale_import_batches` (`apps/commissioning/tasks.py`, Sundays 02:45) | An applied batch is the record of which membership changes were made |
| Invitations (`UserInvitation`) | **As long as the login** they were sent for | Cleared when the login is erased; an open one is cancelled | Sending an invitation again and the retention of rejected applicants read the earlier ones |
| Refresh tokens and their blacklist (`OutstandingToken`, `BlacklistedToken`) | **Until they expire**, 7 days after issue | `flush_expired_jwt_tokens` (`apps/authz/tasks.py`, daily 02:45) | Of no use once expired |
| Sessions (`django_session`) | **Until they expire** | `clear_expired_sessions` (`apps/accounts/tasks.py`, daily 02:30) | Same |
| Capacity reservations (`CapacityReservation`) | **Until they expire**, removed by the following Sunday | `cleanup_expired_capacity_reservations` (`apps/commissioning/tasks.py`, Sundays 02:30) | The hold of a subscription draft that was never confirmed |
| Failed sign-ins (`axes.AccessAttempt`: address, IP address, browser) | **7 days** | `prune_old_sign_in_failures` (`apps/accounts/tasks.py`, daily 02:35) | Counted toward the lockout for an hour; a week for the operator to look into a burst alert. The event itself stays in the auth log below |
| Change history (`auditlog_logentry`) | **Forever** | Default django-auditlog behaviour (no pruning) | Small row size, high audit value; documents survive even after their source row is deleted (generic FK) |
| Auth events (`authentication` / `axes` loggers) | **1 year** rolling window | Container logs in the host's systemd journal, age- and size-capped by journald; an encrypted copy of each day beside the backups and off-host, deleted after a year by `backups/backup.sh` | Industry baseline for security forensics |
| Security events (`django.security` logger) | **1 year** rolling window | Same | Same |
| App logs (all other loggers) | **1 year** rolling window | Same — one journal holds every container's log | Operational; kept as long as the auth and security events they sit next to |
| Error reports (GlitchTip, on the platform's own server) | **90 days**; the entry that groups the same error about a week longer after it last occurred | GlitchTip's own nightly maintenance, at its default | Finding and fixing faults. Email addresses, IP addresses, IBANs and row values are removed before a report is sent; a name inside an error text can remain. An erasure doesn't reach them, and they are not in the backups |
| GDPR deletion stubs (`DeletionLog`) | **Forever** | Default behaviour | Required as the audit trail of erasure requests, and to repeat them after a backup restore; keeps the person's email address and record ids for that, nothing else about them |
| GDPR deletion requests (`DeletionRequest`) that were executed | **Forever** | No pruning | Proof that the erasure was asked for, approved and carried out: the email address and IP addresses of the request, and the dates |
| GDPR deletion requests that were rejected, cancelled by a newer one, or never confirmed | **3 years** after the rejection, the cancellation or the day the confirmation link expired; their two IP addresses **90 days** after it. A request still waiting for the office is kept | `prune_deletion_requests` (`apps/gdpr/services/deletion_request_upkeep.py`), in the anonymisation cron, daily 03:00 | As long as someone may still complain about the decision; the IP addresses, to look into an abuse of the deletion endpoints. Until then an erasure doesn't clear the email address or the office's reason |
| GDPR deletion ledger (a file beside the backups, with an encrypted off-host copy) | **Forever** | No pruning | The copy of the `DeletionLog` a restore replays, so it has to outlive every backup |
| pg_dump backups and media archives | **12 months**. On the server every one for 30 days, then one a week, each of the two kinds on its own; off-host every one until it is 12 months old. The newest of each kind stays until a newer one exists | `backups/backup.sh`, in the nightly run, on the server and off-host | Disaster recovery. Records that have to be kept for longer are kept by the live database, not by its backups |

A file the sweep deletes is gone from the running system only. It stays in the
encrypted media archives, on the server and off-host, until those are deleted
after 12 months.

A document without a date keeps its files, as its age is unknown. Whoever needs
a file for longer, for a tax audit still running for instance, downloads it
before its period ends.

## What blocks accidental deletion

The platform already enforces invoice / delivery note / order
immutability at multiple layers:

- **Per-instance**: `FinalizedProtectedMixin.delete()` raises
  `FinalizedError` if `is_finalized=True`
  (`apps/commissioning/models/mixin.py`).
- **Bulk ORM**: `FinalizedProtectedQuerySet.delete()` raises
  `ValidationError` if the queryset includes any finalized row
  (`apps/commissioning/models/mixin.py`).
- **Tamper detection** for finalized invoices: the nightly Huey periodic
  task `nightly_invoice_hash_check` (`apps/commissioning/tasks.py`, crontab
  03:00, per-tenant) recomputes each invoice's `document_hash`, logs an
  `invoice.hash_drift` warning per drifted invoice and emails the operator
  (`ADMINS`) the list. For an ad-hoc check,
  run `python manage.py tenant_command check_invoice_hashes --schema=<tenant>`
  (exit 1 on drift).

Immutability of finalized documents is enforced at three layers:
`FinalizedProtectedMixin.save()` in Python, the `is_finalized` guard in
the serializers, and a Postgres `BEFORE UPDATE OR DELETE` trigger
installed per table (see `PROTECTED_TABLES` in
`apps/commissioning/migrations/0002_finalized_protection_and_reference_data.py`),
which raises `check_violation` on any attempt to alter or delete a
finalized row — including via raw SQL. The one exception: when a user
account is deleted, the two columns naming who created and who finalized
the row become empty. They can't be changed to another person, and they
aren't part of the document hash.

The columns naming a document's PDF and XML stay changeable after finalizing:
the files are stored after it and deleted at the end of their retention. An
invoice's hash doesn't cover them, so it still fits once they are gone.

## Action items

- [x] **Ex-member anonymisation cron** — DONE 2026-06-03.
  `anonymise_long_cancelled_members` in `apps/gdpr/tasks.py`
  (Huey periodic task, daily 03:00) walks every tenant and
  anonymises Members whose `cancelled_effective_at` is more than
  10 years ago, honouring `check_retention_blocks` for ex-members
  with open CoopShares / open invoices. Rejected applicants and
  trial members who never joined go the same way after 6 months or 10 years
  (table above).
- [x] **Backup pruning script** — DONE 2026-06-03.
  The nightly run of `backups/backup.sh` enforces the retention window
  above (daily 30d / weekly 12mo, then deleted) on the server and
  deletes the off-host copies older than 12 months.

## Enforcement mechanism for log retention

In production every process logs to stdout, and Docker's `journald`
log driver (`docker-compose.yml`) writes each container's output to the
host's systemd journal, where it outlives the containers a deploy
recreates. The one-year window above is enforced there:

- `scripts/bootstrap-server.sh` installs
  `/etc/systemd/journald.conf.d/90-jasmin.conf` with
  `Storage=persistent`, `MaxRetentionSec=1year` and `SystemMaxUse=4G`;
  journald deletes archived entries older than a year, or earlier when
  the journal reaches 4 GB. It also names journald's rate limit
  (10 000 lines in 30 seconds, for all containers together), past which
  journald drops lines and notes how many. `scripts/deploy.sh` warns
  when the drop-in is missing or names no rate limit.

That journal is shared with the gateway's access log and is lost with
the host, so the application's own lines (every logger configured in the
settings of the backend and the worker: sign-ins, security events, GDPR
and tenant events, errors, the worker's tasks) are kept a second way.
The web server's own lines (gunicorn) and the start-up output are in the
journal only.

- **The day's file.** In production the backend and the worker also
  append each line to `app_<YYYYMMDD>.log` on the logs volume
  (`core/day_log_file.py`), one file per UTC day, readable by the
  application's user only. It holds what the journal holds for these
  loggers, and the lines of commands run in the container by hand, which
  the journal does not get: sign-in addresses, IP addresses, user and
  record ids, request paths, the names of changed settings. It stays in
  plain text until the next nightly backup run, about a day; after a
  rollback to a release without this copy it waits there until the next
  deploy.
- **The encrypted copy.** The nightly run of `backups/backup.sh`
  encrypts each finished day with `BACKUP_ENCRYPTION_KEY` into
  `backups/logs/`, removes the day's file once the copy unpacks to the
  same bytes, pushes the copies to `logs/` on the off-site backup
  storage, and deletes a copy in both places in the night before its day
  is a year old, going by the day and not by when it was copied. A failed
  copy, push or deletion turns the backup monitor "down".

An erasure does not reach the journal or these copies; they age out
within the year.

The policy windows above are the source of truth; journald and the
backup script are the current enforcement mechanism. Bare-metal local
development keeps size-rotated files under `logs/` instead.

## Review cadence

This document is reviewed annually (next: 2027-06-03). It must be
re-reviewed sooner if:

- Tax law changes (GoBD / BAO amendments, EU rules)
- A new data category is added to the platform
- A tenant requests a stricter / more permissive policy
