# Personal data inventory

**Owner:** Operations
**Last reviewed:** 2026-12-31
**Next review:** 2027-12-31 (annual)
**Companion docs:** [`retention-policy.md`](./retention-policy.md)

This inventory lists every database **field** that holds personal
data, the **legal basis** under DSGVO/GDPR Art. 6(1) for processing
it, and the **retention window** that applies. It is the field-level
counterpart to the activity-level **VVT** (Verzeichnis von
Verarbeitungstätigkeiten, Art. 30) — both documents exist for
different audit questions:

- *"What data do you hold, and on what legal basis?"* — this file.
- *"What processing activities do you perform?"* — the VVT: [`processing-activities.md`](./processing-activities.md).

`cultivation` and `economics` hold no member PII at the field level and
are therefore out of scope for this register. One exception in
`cultivation`: a seed or seedling vendor (`SeedsVendor`,
`SeedlingsVendor`) has a `name` and an `email`, kept until the farm
deletes the vendor; no sweep or erasure reaches them. `staff` holds the
farm's employees and has
[a section of its own](#staff-staff-plan-employees-absences). The
`gdpr` app is a special case: it holds no operational member data,
only the erasure audit trail (`DeletionLog.user_email`,
`DeletionRequest.requested_email` / `.requested_ip` /
`.email_confirmed_ip`). The log and the executed requests are retained
permanently on purpose: they have to outlive the data they evidence. A
request that was rejected, cancelled by a newer one or never confirmed
is deleted 3 years after that, and its IP addresses are emptied after 90
days. A refused request keeps the office's reason
(`DeletionRequest.admin_rejection_reason`) for as long as the request
itself: free text about the person, which a later erasure doesn't clear.

## Legend

| Legal basis | DSGVO article | Used for |
|---|---|---|
| **Contract** | Art. 6(1)(b) | Membership contract performance — delivery, billing, scheduling |
| **Legal obligation** | Art. 6(1)(c) | Tax law (GoBD §147 / BAO §132 — 10y invoice retention) |
| **Legitimate interest** | Art. 6(1)(f) | Security, fraud prevention, technical audit logs |
| **Consent** | Art. 6(1)(a) | Optional comms, secondary contact channels |

| Retention window | Source |
|---|---|
| Membership + 10y | Mirrors invoice retention (tax law) — see [retention-policy.md §1](./retention-policy.md) |
| 10y from the end of the calendar year | GoBD §147 / BAO §132 — finalized commercial documents, their files and the SEPA files |
| 90d rolling | The email log and finished background jobs |
| 1y rolling | Server logs: application, security and auth events |
| Forever | Audit trail (small rows, high evidentiary value) |
| Until revoked | Optional consents (e.g. marketing) |

---

## `accounts.JasminUser`

Authentication root. Lives in **tenant** schemas. One row per
person who has a login.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `username` | Identification | Login identifier | Contract | Membership + 10y | Often = email, but stored separately |
| `first_name`, `last_name` | Identification | Personalisation, display in UI / emails | Contract | Membership + 10y | Indexed for search |
| `email` | Contact | Login + transactional emails | Contract | Membership + 10y | Unique, indexed |
| `avatar` | Identification (image) | Optional profile picture | Consent | Until revoked or membership end | Uploaded by user |
| `last_login_ip` | Auth / security | None: nothing fills it | – | Always empty | The IP address of a sign-in is in the auth log; that of a failed one also in `axes.AccessAttempt` |
| `roles` (JSON) | Identification | Authorisation — what the user may do | Contract | Membership + 10y | Functional, not PII per se |
| `account_status`, `activated_at`, `inactivated_at` | Membership | Account lifecycle | Contract | Forever (audit trail) | Drives the offboarding flow |
| `password` (Django auth) | Auth | Login credential | Contract | Membership + 10y | Hashed (Argon2 / PBKDF2 — never plaintext) |

A login without a member or reseller has no automatic deletion: an admin
exports or erases it on request (`/api/gdpr/admin/users/<id>/subject-access/`
and `/erase/`). The `Employee` row of the staff plan is separate and stays.

### `accounts.TwoFactorDevice` / `accounts.RecoveryCode`

The second sign-in factor of a login that turned two-factor sign-in on:
the authenticator app's secret and up to ten one-time recovery codes.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `TwoFactorDevice.key` | Auth / security | Checks the six-digit codes of the authenticator app | Legitimate interest | Until two-factor sign-in is turned off, reset by an admin, or the user is erased | **Encrypted at rest** |
| `RecoveryCode.code` | Auth / security | Stands in for the authenticator once | Legitimate interest | Same; a code is deleted once used | **Encrypted at rest** |
| `last_used_at`, `created_at`, `throttling_failure_*`, `last_t`, `drift` | Auth / security | Replay and brute-force protection | Legitimate interest | Same | Security metadata |

---

## `commissioning.Member`

The CSA-membership record. One per natural-or-legal person who buys
shares. Most PII concentrates here.

"Membership + 10y" is 6 months after the rejection or the end of the trial for a
rejected applicant or a trial member who never joins, unless they were charged,
paid for a cooperative share or had a regular subscription (see
`retention-policy.md`). The same goes for their login and billing profile.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `member_number` | Identification | Stable human-readable ID; appears on every invoice | Contract / Legal obligation | Forever (audit trail) | Unique sequence; the same number is referenced from `ChargeSchedule`, `Invoice`, etc. |
| `company_name`, `first_name`, `last_name` | Identification | Display, invoice header, salutation | Contract | Membership + 10y | Composite index on `(last_name, first_name)` for search |
| `pickup_name` | Identification (pseudonym) | The name the member is listed under on the pickup list displayed at the delivery station, in place of the real name | Contract | Membership + 10y | Free-text; the UI labels it "Pseudonym - Abholname" |
| `birth_date` | Identification | Age figures of the office's dashboard, member register | Contract | Membership + 10y | Optional |
| `address`, `zip_code`, `city`, `country` | Contact | Delivery routing, invoice address | Contract | Membership + 10y | |
| `email`, `email_2`, `email_3` | Contact | Notifications, invoice delivery | Contract (primary); Consent (secondary) | Membership + 10y | Not unique: two members may share an inbox. Only the office edits them. The Art. 15 export and Art. 17 erasure find email-log and login records by one only while no other record holds it |
| `is_active`, `is_trial`, `is_cancelled`, `is_student` | Membership | Membership status | Contract | Membership + 10y | |
| `entry_date` | Membership | When membership started | Contract / Legal obligation | Forever | |
| `number_of_rates` | Membership | Payment frequency preference | Contract | Membership + 10y | |
| `sepa_consent`, `privacy_consent`, `withdrawal_consent` | Consent record | Denormalised "latest consent" cache | Contract + Consent | Forever | Canonical record lives in `ConsentRecord`; these are the hot-path cache |
| `note` | Operational | Office-side free-text notes about the member | Legitimate interest | Membership + 10y | Could contain incidental PII — *do not* paste verbatim case notes here for special-category data |
| `cancellation_reason` (also on `Subscription` and `CoopShare`; `MemberLoan.cancelled_reason`) | Communication | Why a membership, subscription, cooperative share or loan ended | Legitimate interest | Membership + 10y | Free text; cleared on erasure |
| `admin_rejection_reason` (also on `Subscription`, `CoopShare` and `MemberLoan`) | Communication | Why the office declined an application | Legitimate interest | As long as the record | Free text; cleared on erasure |
| `ShareDelivery.note` | Operational | The office's note on one of the member's deliveries | Legitimate interest | Membership + 10y | Free text; cleared on erasure |
| `CoopShare.note` | Operational | The office's note on one of the member's cooperative shares | Legitimate interest | Membership + 10y | Free text; cleared on erasure |

### `commissioning.UserInvitation`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `email` | Contact | Where the invite was sent | Contract | As long as the login it was sent for | Cleared when the login is erased, which also cancels an open invitation, so its link stops working. Kept until then: sending an invitation again and the retention of rejected applicants read the earlier ones |
| `token` (UUID) | Auth | One-time invite secret | Contract | Same as row | Worthless once the invitation is accepted, cancelled or expired (7 days) |

### `commissioning.Subscription` / `ShareDelivery` / `CoopShare`

Their reasons and notes are listed under [`commissioning.Member`](#commissioningmember).

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `Subscription`: size (`share_type_variation`), `quantity`, `price_per_delivery`, `payment_cycle`, `valid_from`, `valid_until`, `is_trial`, `notice_period_duration`, `default_delivery_station_day`, number, and the dates of its confirmation, cancellation and waiting list | Membership / financial | What a member has subscribed to, for how long, at what price and at which station | Contract / Legal obligation | Forever, on the anonymised member | A running confirmed subscription blocks an erasure |
| `ShareDelivery`: week and size (`share`), `delivery_station_day`, `joker_taken`, `donation_joker_taken`, `is_opted_in`, `optin_decided_at`, `optin_decided_by` | Membership | Which share goes to which station in a week, and whether the member skipped, donated or ordered it | Contract | Forever, on the anonymised member | Deliveries after the end of a cancelled subscription are deleted with the cancellation |
| `CoopShare`: `amount_of_coop_shares`, `value_one_coop_share`, `due_date`, `paid_at`, `payback_due_date`, `paid_back_date`, and the dates of its confirmation and cancellation | Membership / financial | The cooperative shares a member holds, and what was paid in and paid back | Contract / Legal obligation | Forever, on the anonymised member | Shares still held, or paid for and not yet paid back, block an erasure. A request never confirmed and never paid that was rejected or cancelled is deleted with it |

### `commissioning.MemberLoan` / `CoopShareTransfer`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `MemberLoan.amount`, `interest_rate`, `start_date`, `end_date`, `paid_back_date` | Financial | The loan a member gives the farm | Contract / Legal obligation | Forever, on the anonymised member | A loan not yet paid back blocks an erasure. Its reasons are listed under `cancellation_reason` above |
| `CoopShareTransfer.from_member`, `to_member`, `amount_of_coop_shares`, `transfer_date` | Membership / financial | Cooperative shares moved from one member to another | Legal obligation | Forever, on the anonymised members | |
| `CoopShareTransfer.note` | Operational | The office's note on the transfer | Legitimate interest | Membership + 10y | Free text; cleared when either member is erased |

---

## `commissioning.ContactEntity`

Reseller / delivery-station contact information. **Not member PII**,
but Art. 4(1) DSGVO covers natural persons identifiable through a
business contact, so we treat the data accordingly.

A reseller's business relationship counts as ended with its last order,
delivery note or invoice, or with the farm's last purchase from it, made or
planned, whichever is latest. Ten years after the end of that calendar year the
retention sweep anonymises the reseller and its contact, unless it is still an
active seller or supplier. One the farm only bought from also stays while it is
an active customer or donation recipient, and one with no order, delivery note,
invoice or purchase stays. While a delivery station runs on the same contact, the
contact stays, as the station still needs it; only `order_email`, which serves
the reseller alone, is cleared. The same holds for an erasure on request
(Art. 17), whose confirmation mail tells the person which data stays
(`gdpr.deletion_approved_contact_kept`).

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `company_name`, `first_name`, `last_name`, `acronym` | Identification | Display, invoice header | Contract | While business relationship + 10y | |
| `address`, `zip_code`, `city`, `country` | Contact | Delivery routing, invoice address | Contract | Same | |
| `coords_lon`, `coords_lat` | Location | Tour planning | Contract | Same | Derived from address; not user-submitted |
| `email`, `email_2`, `email_3`, `order_email` | Contact | Notifications, order forms | Contract | Same | |
| `phone`, `phone_2`, `phone_3` | Contact | Telephony | Contract | Same | |
| `uid` | Identification | VAT number — required on B2B invoices | Legal obligation | 10y from the end of the calendar year | Public-ish (printed on every invoice) |
| `iban` | Financial | Outgoing payments to suppliers, reseller credits | Contract | While business relationship + 10y | **Encrypted at rest** |

### `commissioning.Reseller`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `name_for_member_pages` | Identification | Name shown to members | Contract | While business relationship + 10y | |
| `invoice_name`, `invoice_name2`, `invoice_address`, `invoice_plz`, `invoice_city` | Identification / contact | Recipient on the invoice, when it differs from the contact | Contract / Legal obligation | Same | A finalized invoice keeps its own copy (`recipient_snapshot`), sealed into its hash |
| `invoice_email` | Contact | Where invoices are sent | Contract | Same | |
| `payment_terms_in_days`, `early_payment_discount_percent`, `early_payment_discount_days` | Financial | Due date and discount on invoices | Contract | Same | Kept on the anonymised row, where they identify nobody |
| `organic_control_number`; `OrganicCertificate`: `certificate_number`, `link`, validity | Identification | Proof that bought produce is organic | Legal obligation | Same | Named in public organic registers. Erasing the reseller clears the control number; the certificates prove the purchases and stay until 10y after the end of the year of the last one |
| `note` | Operational | Office-side free text | Legitimate interest | Same | |
| `note` on the reseller's orders and invoices and on the lines and crate lines of its orders, delivery notes and invoices | Operational | Free text of the office or the customer about one document or line | Legitimate interest | Same | Could name a person ("hand over to …"). Cleared on erasure, on finalized documents too: a note is no part of an invoice's sealed hash. An order line's note is copied to its planned harvest, purchase, washing and cleaning amounts. The lists and the documentation pages show it from there; saving a row doesn't store it on the row, on other amounts or in the stock log. Erasing the customer clears the planned amounts of its order lines and every other copy of such a note, also on additional planned amounts, on documented harvests and purchases and on their stock movements, within the limits below. Deleting an order line clears the note of the planned amounts that stay for past days. An invoice's `correction_reason` is sealed and stays |
| `note` on purchases from the reseller as a supplier, on their stock movements and on the planned and additional planned purchases | Operational | The office's free text about one purchase | Legitimate interest | Until the supplier is erased, on request or 10y after the end of the year of the last purchase | Could name a person. Cleared on erasure; the dates, amounts and prices stay. A planned purchase keeps a note that comes from the share planning or an order line |
| `InvoiceReseller.file`, `.xml_file`, `DeliveryNoteReseller.file` | Identification / contact | The PDF and the e-invoice XML as issued, with the recipient's name and address in clear text | Legal obligation | 10y from the end of the calendar year of the document's date, or of its finalizing when that is later; then deleted by the nightly sweep, for everyone | An erasure doesn't delete them earlier. The rows stay |
| `OfferPdf.file` | Identification / contact | The offer as sent by email, made out to the reseller | Legal obligation | 6y from the end of the calendar year it was sent in; one never sent, 7 days, until the next weekly run (`cleanup_offer_pdfs`) | An erasure doesn't delete it earlier |
| `OfferSending`, `ReminderSending`: reseller, offer group and week, or invoice and day | Operational | Which offer or payment reminder went out, so none goes out twice | Legitimate interest | As long as the reseller's row | No name or address of their own |

A copy of an order line's note is found by its exact text, on the week, day,
article, unit and size its order line is planned on. It stays when a share or
another customer's order planned there has the same text, and the same words
typed there by the office are cleared with it. An erasure doesn't reach:

- a copy the office reworded, or whose order line's note was changed later;
- a copy on a harvest, a purchase, a stock movement or another planned amount
  whose order line was deleted before the erasure;
- planned washing and cleaning amounts that lost their order line and still
  carry its note: they look the same as those of a share;
- a note about one supplier that saving a list put on another supplier's row
  of the same article and week;
- the office's planning texts: `ShareContent.note`, `DefaultShareContent.note`
  and `Offer.note`;
- a page left open during the erasure, which can write the text back;
- exported files, and backups until they expire.

### `commissioning.DeliveryStation`

The host of a station can be a private person. Members see the contact, the
access code and the group link only for the stations of their own running
subscriptions. Where members and visitors choose a station, it is named by its
company or its short name, never by the host's own name.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `contact_name`, `contact_phone` | Contact | Whom members and drivers reach at the station | Contract | Until the office changes or empties them | No sweep reaches them |
| `access_code` | Security | Door or lockbox code | Contract | Same | |
| `info`, `messenger_group_link`, `picture`, `photo_link`; `DeliveryStationDay.special_instructions` | Operational | How to find and use the station | Contract | Same | Can show or name the host |

---

## `commissioning.ConsentDocument` / `ConsentRecord`

The audit trail for what each member agreed to and when. Both
tables are append-only by design.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `ConsentRecord.member` (FK) | Identification | Link the consent to a person | Contract + Legal obligation | Forever | Even after Member anonymisation; the record itself stays as proof |
| `ConsentRecord.document` (FK) | Audit | Which version of the policy was shown | Legal obligation | Forever | Backs Art. 7(1) "demonstrate consent" |
| `ConsentRecord.consented_at`, `revoked_at` | Audit | When | Legal obligation | Forever | |
| `ConsentRecord.revoked_reason` | Communication | The reason a member may type when withdrawing | Consent | Until the member is anonymised | Cleared then; the marker "superseded" of a record a newer consent replaced stays |
| `ConsentRecord.ip_address`, `user_agent` | Auth / security | Anti-repudiation: prove it was the member, not staff | Legitimate interest | Until the member is anonymised | Optional — staff-recorded paper consents have NULL here |
| `ConsentDocument.body`, `body_sha256` | Audit | The text the member saw | Legal obligation | Forever | Append-only by convention; SHA-256 detects post-hoc edits |

---

## `payments.BillingProfile`

Per-member SEPA mandate record. One per `Member`.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `iban` | Financial | Direct-debit collection | Contract | Membership + 10y | **Encrypted at rest** |
| `account_holder` | Financial | Named bank-account holder | Contract | Same | **Encrypted at rest** |
| `sepa_mandate_reference` | Financial / audit | SEPA scheme requirement on every debit | Legal obligation (SEPA Rulebook) | 14 months past last debit (SEPA chargeback window) + invoice retention | Plaintext intentionally — `unique=True` would be silently broken by Fernet's random IV |
| `sepa_mandate_signed_at` | Audit | Mandate validity | Legal obligation | Same | |
| `sepa_mandate_first_use_at` | Operational | Drives FRST→RCUR sequence type | Legal obligation | Same | |
| `notes` | Operational | Office-side free-text | Legitimate interest | Membership + 10y | |

### `payments.BillingRun`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `sepa_xml_export` (file) | Financial | The direct-debit file handed to the bank: name, IBAN, mandate reference and amount of every member debited | Legal obligation | 10y from the end of the calendar year of the collection date; then deleted by the nightly sweep, for everyone | In clear text. An erasure doesn't delete it earlier. The run and its charges stay |

### `payments.ChargeSchedule`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `member`, `subscription`, `period_start`, `period_end`, `due_date`, `expected_amount`, `status`, `description` | Financial | What a member owes for each billing period | Contract / Legal obligation | Forever, on the anonymised member | `description` is built from the share size and the period; an open charge blocks an erasure |

---

## `notifications.EmailLog`

Operational record of every email sent.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `recipient` | Contact | Delivery target | Contract | 90 days rolling — pruned daily (02:15) by `cleanup_stale_email_logs` (`apps/notifications/tasks.py`); rows in a still-actionable status (pending / failed) are kept for one year | Indexed |
| `subject`, `template`, `purpose` | Comms | What was sent + why | Contract | 90 days | |
| `provider_message_id` | Audit | The Message-ID header the platform stamps on the mail, to trace a bounce or a mail-server log line back to the row | Legitimate interest | 90 days | |
| `error` | Audit | Error class and failure reason | Legitimate interest | 90 days | The operator's daily alert on unsent emails (`alert_on_unsent_emails`, `apps/notifications/tasks.py`) names the class and counts only, never the text or an address |
| `related_object_type`, `related_object_id` | Audit | Link back to the invoice / membership event | Legitimate interest | 90 days | Indexed |
| `created_at`, `sent_at`, `delivered_at` | Audit | Delivery confirmation | Legitimate interest | 90 days | |

The full **body** of each email is NOT persisted on `EmailLog` —
only the metadata above. The template lives in `EmailTemplate`
(append-only versioned via the audit log) so the historical body
can be reconstructed.

The Art. 15 export names a row's `recipient` only when the address is on
the subject's own records. A mail about the subject that went to the farm's
office or accounting address, or to any other address, carries
`recipient_category` (`farm_office`, `farm_accounting`, `other`) instead,
with `provider_message_id` and `error` left blank: the accounting address
is often a document-upload inbox, and a bounce text can echo the address.

## `notifications.BackgroundJob`

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `result` (JSON) | Identification | Outcome per reseller of a bulk send, with the reseller's name | Legitimate interest | Same window as `EmailLog` (90 days), pruned daily (02:20) by `prune_old_background_jobs` | The name is blanked when the reseller is erased |

## `support.SupportTicket` / `SupportTicketMessage`

Questions a farm's staff send to the platform's operators. Lives in the
**public** schema.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `creator_id`, `creator_name`, `creator_email`, `creator_roles` | Identification / contact | Who asked | Legitimate interest | 180 days after the last activity in a resolved or closed ticket, 1 year after it in any other (`prune_old_support_tickets`, daily 04:50); at the latest until the tenant is removed (`prune_orphan_support_tickets`) | A copy taken when the ticket is created; an erasure of the login clears the name and address |
| `SupportTicketMessage.author_id`, `author_name` | Identification | Who wrote the message | Legitimate interest | Same | An erasure of the login clears the name |
| `subject`, `SupportTicketMessage.body` | Communication | The question and its answers | Legitimate interest | Same | Free text; can name members, and an erasure doesn't reach it |
| `context` (JSON) | Technical | Page, browser, app version, window size, language | Legitimate interest | Same | Query strings are removed; cleared when the login is erased |

---

## `staff`: staff plan, employees, absences

The farm's own employees. Every staff, gardener, office, management and
admin login reads these tables; office, management and admin change them.
There is no automatic deletion: a row stays until the office removes it. An
employee with a planned day or an absence on record can be set to inactive,
but not deleted, and weekly plans of past weeks can't be changed.

The Art. 15 export and the Art. 17 erasure leave these tables out: erasing an
employee's login leaves the `Employee` row with its names, and the planned
days and absences. The change history (`auditlog.LogEntry`) doesn't record
changes to them. The legal basis is the farm's to confirm as the employer (see
[`processing-activities.md`](./processing-activities.md), 3.10).

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `Employee.short_name_for_weekly_plan` | Identification | The name in the weekly plan and on the absence and Saturday-shift pages | Farm to confirm | No automatic deletion | Shown on the image of the weekly plan and the PDF of the Saturday shifts the farm can save |
| `Employee.first_name`, `last_name` | Identification | Telling employees apart | Farm to confirm | Same | Filled by the HR system's sync; no page edits them |
| `Employee.employee_number` | Identification | The farm's own number for the employee | Farm to confirm | Same | Optional; no page edits it |
| `Employee.user` (FK) | Identification | Link to the employee's login | Farm to confirm | Same | Optional; no page edits it |
| `Employee.hr_system_id`, `comes_from_hr_system` | Identification | Finds the employee again at the next sync | Farm to confirm | Same | Only for employees the sync added |
| `Employee.hours_per_week` | Employment | A guide for whoever plans the week | Farm to confirm | Same | Set by hand; the sync doesn't touch it |
| `Employee.is_active` | Employment | Whether the employee can still be planned | Farm to confirm | Same | The sync sets an employee to inactive who is gone from the HR system or locked there |
| `WeeklyPlan`: `year`, `week`, `day`, `weekly_plan_category`, `employee` | Employment | Who works on which day and in which area, Saturday shifts included | Farm to confirm | Same | No working times are recorded |
| `Absence`: `year`, `week`, `day`, `absence_category`, `employee` | Employment | Who is absent on which day | Farm to confirm | Same | Whole days. The category's name (`AbsenceCategory.name`) is the farm's own free text, see [special-category data](#special-category-data-art-9) |

**Source.** The office enters the data. With the HR system switched on
(`Tenant.uses_hr_system`), the office can fetch its active employees (id and
names) and their approved absences (start and end date) with a button; nothing
runs on a schedule, and no employee data is sent there. The sync reads no reason
for an absence: every one goes into the default category, also a day the office
had entered under another. It covers the ISO years from the last to the next,
removes an absence the HR system doesn't have, also one entered by hand, and
leaves older ones and those of employees who left as they are.

---

## Per-tenant cross-cutting tables

### `auditlog.LogEntry` (django-auditlog)

Lives in each **tenant** schema. Captures every change to the
registered models — the `auditlog.register(...)` calls in
`apps/commissioning/apps.py`, `apps/payments/apps.py` and `apps/accounts/apps.py`.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `actor_id` (FK to JasminUser) | Audit | Who made the change | Legitimate interest | Forever | Survives Member deletion via NULLing (the user's display value goes; the change record stays) |
| `remote_addr` | Auth / security | Forensic value | Legitimate interest | Forever | `GenericIPAddressField` |
| `changes` (JSON) | Audit | Field-level before/after | Legitimate interest | Forever | Sensitive fields are listed in `mask_fields` on the registration call (e.g. `Member.email`, `address`, `birth_date` — see `apps/commissioning/apps.py`). `AUDITLOG_MASK_CALLABLE` (`apps.shared.pii_masking.mask_for_audit_log`) replaces each of their values with a fixed placeholder, so neither the value nor its length is stored; only an empty value stays visible as empty. Entries written before were rewritten the same way by the `gdpr` migration `0003_mask_audit_log_values_in_full`, except that, in an update, an empty value of a field whose format isn't checked (a note, an address, a name, a phone number, a postcode) reads as the placeholder too. That migration doesn't cover the fields masked since: the notes and reasons on cooperative shares and their transfers, subscriptions, deliveries, consents and bank details, and a member's pickup name and rejection reason. Older entries keep those texts until the person is erased. Other fields keep their values. On erasure, wiped for the erased person's records, those deleted earlier (such as cancelled future deliveries) included |
| `object_repr` | Identity | Display value of the changed record | Legitimate interest | Forever | `str()` of the record, unmasked: a member's or contact's name, a user's username — by default their email address. On erasure, wiped for the erased person's records, those deleted earlier included |
| `timestamp` | Audit | When | Legitimate interest | Forever | |

### `axes.AccessAttempt` (django-axes)

Failed-login + lockout tracking, used for brute-force protection. Only
failed sign-ins are stored; a successful one leaves no row here. One to an
office, management or admin login emails its holder the time and the IP
address; `EmailLog` keeps that email's recipient, subject and time, not the
IP address.

| Field | Category | Purpose | Legal basis | Retention | Notes |
|---|---|---|---|---|---|
| `ip_address` | Auth / security | Brute-force lockout key | Legitimate interest | 7 days after the pair's last failure — pruned daily (02:35) by `prune_old_sign_in_failures` (`apps/accounts/tasks.py`) | |
| `username` | Auth / security | Attempted login (often = email) | Legitimate interest | Same | Deleted when the person is erased |
| `user_agent` | Auth / security | Forensic | Legitimate interest | Same | |
| `attempt_time` | Auth / security | Rate-limit window | Legitimate interest | Same | |

---

## Special-category data (Art. 9)

**None collected by design.** The platform does not record:

- Health / dietary-restriction data (allergies/preferences are not persisted)
- Religious or political affiliation
- Race / ethnic origin
- Sexual orientation
- Trade-union membership
- Biometric / genetic data

Two residual paths remain. In the office free-text fields (`Member.note`,
`BillingProfile.notes`) nothing in the schema stops an Art. 9 detail being
typed, so the prohibition on doing so is enforced by policy, not by
constraint. And the farm names its absence categories freely: one named
"sick" records a health detail for every employee and day it is used on,
readable by every staff and gardener login. The HR system's sync never brings
such a reason along.

If a future feature crosses into Art. 9 territory (e.g. "allergies"
on Member to support special baskets), a DPIA per Art. 35 is
required *before* the model migration ships.

---

## Encryption at rest

These columns are stored as Fernet ciphertext via
`django-encrypted-model-fields`:

- `ContactEntity.iban`
- `BillingProfile.iban`, `.account_holder`
- `TwoFactorDevice.key`, `RecoveryCode.code` (second sign-in factor)
- `TenantEmailConfig.smtp_password`, `Tenant.hr_system_api_token` (credentials, not member PII — but same mechanism)

Consequence the inventory has to acknowledge: encrypted columns
**cannot be filtered by plaintext value** (`Model.objects.filter(iban=...)` matches zero rows). Any code that needs lookup by IBAN must go via the parent FK (`Member` / `BillingProfile`).

## Rights of the data subject

| Right | Endpoint / mechanism |
|---|---|
| **Art. 15 — Access** | `GET /api/gdpr/my-data/` (`gdpr_my_data_view`, `apps/gdpr/views.py`). Member portal also exposes `MemberConsentsCard` for the consent subset. The office exports a member's or reseller's bundle, an admin that of a login that is neither (`apps/gdpr/office_request_views.py`). The export leaves out, on purpose: the audit log's change history; the sign-in log, of which a copy is given on request; the lines of orders, delivery notes and invoices with their notes, which the stored documents carry; and in a support ticket a colleague opened, everything but the person's own messages. The staff plan isn't part of it either. |
| **Art. 16 — Rectification** | Members correct their own name, pickup name, address and, until their membership is confirmed, date of birth (`PATCH /api/commissioning/my_member_data/`); customers their contact data, except a name and address already in use or shared with a delivery station (`PATCH /api/commissioning/my_customer_data/`). The office changes everything else, a member's email address included; a member's bank details are those of the SEPA mandate. |
| **Art. 17 — Erasure** | `GDPRService` deletion logic + `DeletionLog` audit trail. Tax-law retention overrides erasure for invoice-linked PII; those records are anonymised once the statutory window lapses (`anonymise_long_cancelled_members`, `apps/gdpr/tasks.py`, daily 03:00, honours `check_retention_blocks`): ex-members ten years after their exit, rejected applicants and trial members who never joined as `retention-policy.md` says, resellers and inactive suppliers ten years after the end of the calendar year of their last order, delivery note, invoice or purchase from them. The same sweep deletes the SEPA files and the invoice and delivery-note files ten years after the end of their calendar year, whether or not the person was erased. The office's inbox shows each request's due date, one month after the request (Art. 12(3)), and the operator is emailed daily while a request has waited three weeks or longer. A login without a member or reseller is erased only on request, by an admin. The staff plan is not covered: an employee's names, planned days and absences stay. |
| **Art. 7(3) — Withdraw consent** | `POST /api/commissioning/consents/{id}/revoke/` (and `MemberConsentsCard` in the UI). |
| **Art. 20 — Portability** | Same as Art. 15 access — `my-data/` returns the full JSON. |

## When to update this file

- A new field that holds personal data is added to any model.
- A retention window changes (cross-check with `retention-policy.md`).
- A new processing purpose is introduced (cross-check with the VVT, [`processing-activities.md`](./processing-activities.md)).
- An auditor / DPA request — at minimum re-confirm the "Last reviewed" date.
