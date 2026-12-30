# Data retention policy

**Owner:** Operations
**Last reviewed:** 2026-12-29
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
| Finalized invoices (`InvoiceReseller`, `InvoiceResellerContent`, ZUGFeRD XML, PDF) | **10 years** from end of fiscal year | `FinalizedProtectedMixin` blocks delete; pg_dump backups retained ≥10y | GoBD §147 AO (DE), BAO §132 (AT) |
| Finalized delivery notes (`DeliveryNoteReseller`, `DeliveryNoteContent`) | **10 years** from end of fiscal year | Same as above | Same — accompanying commercial document |
| Finalized orders (`Order`, `OrderContent`) | **10 years** from end of fiscal year | Same as above | Same — pre-document, but part of the audit trail |
| Offer PDFs sent to resellers (`OfferPdf`) | **6 years** from the end of the calendar year they were sent in; one that was never sent, **7 days**, until the next weekly run | `cleanup_offer_pdfs` (`apps/commissioning/tasks.py`, Huey periodic task, Sundays 02:50) deletes row and file; an erasure of the reseller doesn't | Sent commercial letters: HGB §257, GoBD §147 AO (DE) |
| Member master data — active members | **For the duration of membership** + 10 years from the day the cancellation takes effect | DB row + backups; no automatic deletion | Tax law (joint liability for membership fees, SEPA mandate records) |
| Ex-member personal data | **10 years** from the day the cancellation takes effect, then **anonymise** (replace PII with NULL while keeping aggregate/sequence integrity) | Anonymisation cron (see ACTION below) | DSGVO Art. 5(1)(e) "storage limitation"; balanced against tax-law obligation |
| Rejected applicants, and trial members who never join (`Member`, its login) | **6 months** after the rejection or the end of the trial, then **anonymise**; **10 years** if they were charged for anything, paid for a cooperative share or had a regular subscription. A trial member without a subscription counts from their admission, and nobody before 6 months have passed since they or their last subscription were entered. An undecided application, an applicant invited again, a trial member on the waiting list or with cooperative shares requested, and a lender are kept | The same anonymisation cron, except while the tenant is in onboarding mode (`apps/gdpr/services/lapsed_applicants.py`) | DSGVO Art. 5(1)(e): no contract, or one that is over; charges are accounting records (GoBD §147 AO) |
| Reseller personal data (`Reseller`, its `ContactEntity` and login) | **10 years** from the end of the calendar year of the reseller's last order, delivery note or invoice, then **anonymise**; a reseller with none of them is kept, and so is one that still supplies the farm (an active seller or supplier, or bought from within the period) | The same anonymisation cron, unless an invoice is still owed; a login that is also a member's or staff's stays, released from the reseller. After an erasure on request the `OrganicCertificate` rows stay until the period of the last purchase from the reseller has ended | HGB §257, GoBD §147 AO (DE); DSGVO Art. 5(1)(e) |
| Support tickets (`SupportTicket`, `SupportTicketMessage`) | **180 days** after the last activity in a resolved or closed ticket; an open one is kept | `prune_old_support_tickets` (`apps/shared/support/tasks.py`, Huey periodic task, daily 04:50) deletes the ticket and its messages | DSGVO Art. 5(1)(e); the free text can name members |
| Email log (`EmailLog`) | **90 days**; a row still pending or failed, **1 year** | `cleanup_stale_email_logs` (`apps/notifications/tasks.py`, Huey periodic task, daily 02:15) | Long enough to answer "did this member get the invoice?"; DSGVO Art. 5(1)(e) |
| Background jobs (`BackgroundJob`), finished or failed | **90 days** | `prune_old_background_jobs` (`apps/notifications/tasks.py`, daily 02:20) | A bulk send's result names its recipients, so it follows the email log |
| Share import batches (`ShareImportBatch`) | Failed or only previewed: **90 days**; applied ones are kept | `cleanup_stale_import_batches` (`apps/commissioning/tasks.py`, Sundays 02:45) | An applied batch is the record of which membership changes were made |
| Invitations (`UserInvitation`) | **As long as the login** they were sent for | Cleared when the login is erased | Sending an invitation again and the retention of rejected applicants read the earlier ones |
| Refresh tokens and their blacklist (`OutstandingToken`, `BlacklistedToken`) | **Until they expire**, 7 days after issue | `flush_expired_jwt_tokens` (`apps/authz/tasks.py`, daily 02:45) | Of no use once expired |
| Sessions (`django_session`) | **Until they expire** | `clear_expired_sessions` (`apps/accounts/tasks.py`, daily 02:30) | Same |
| Capacity reservations (`CapacityReservation`) | **Until they expire**, removed by the following Sunday | `cleanup_expired_capacity_reservations` (`apps/commissioning/tasks.py`, Sundays 02:30) | The hold of a subscription draft that was never confirmed |
| Failed sign-ins (`axes.AccessAttempt`: address, IP address, browser) | **7 days** | `prune_old_sign_in_failures` (`apps/accounts/tasks.py`, daily 02:35) | Counted toward the lockout for an hour; a week for the operator to look into a burst alert. The event itself stays in the auth log below |
| Change history (`auditlog_logentry`) | **Forever** | Default django-auditlog behaviour (no pruning) | Small row size, high audit value; documents survive even after their source row is deleted (generic FK) |
| Auth events (`authentication` / `axes` loggers) | **1 year** rolling window | Container logs in the host's systemd journal, age- and size-capped by journald; an encrypted copy of each day beside the backups and off-host, deleted after a year by `backups/backup.sh` | Industry baseline for security forensics |
| Security events (`django.security` logger) | **1 year** rolling window | Same | Same |
| App logs (all other loggers) | **1 year** rolling window | Same — one journal holds every container's log | Operational; kept as long as the auth and security events they sit next to |
| GDPR deletion stubs (`DeletionLog`) | **Forever** | Default behaviour | Required as the audit trail of erasure requests, and to repeat them after a backup restore; keeps the person's email address and record ids for that, nothing else about them |
| GDPR deletion requests (`DeletionRequest`), refused ones included | **Forever** | No pruning | Evidence of who asked, when, and what was decided: the email address and IP address of the request and, for a refused one, the office's reason. A later erasure doesn't clear them |
| GDPR deletion ledger (a file beside the backups, with an encrypted off-host copy) | **Forever** | No pruning | The copy of the `DeletionLog` a restore replays, so it has to outlive every backup |
| pg_dump backups and media archives | **Daily snapshots for 30 days, weekly for 12 months, monthly forever (or ≥10y)**, each of the two kinds on its own | `prune_old_backups` (`apps/shared/tenants/tasks.py`, daily 05:00), with the "≥10y monthly" floor as the hard rule | Disaster recovery (recent) + tax retention (long tail) |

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
  `prune_old_backups` in `apps/shared/tenants/tasks.py` (Huey
  periodic task, daily 05:00) enforces the retention window above
  (daily 30d / weekly 12mo / monthly ≥10y) against the
  `BACKUP_DIR` filesystem location.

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
