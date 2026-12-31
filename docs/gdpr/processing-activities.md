# Record of Processing Activities (Verzeichnis von Verarbeitungstätigkeiten)

**Legal basis:** GDPR Art. 30
**Status:** Template — each tenant fills in its own copy
**Last reviewed:** 2026-12-31

Art. 30 requires every data controller to maintain a written record
of all processing activities. This document is the per-tenant
template that maps the Jasmin platform's data flows to the Art. 30
schema. The codebase columns / endpoints / retention rules are
factual (extracted from this repo, last on 2026-12-28). The fields marked
`[fill in]` are tenant-specific operational data.

---

## 1. Controller (Verantwortlicher)

| Field                       | Value          |
|-----------------------------|----------------|
| Organisation name           | [fill in]      |
| Legal form                  | [fill in]      |
| Registered address          | [fill in]      |
| Contact email               | [fill in]      |
| Contact phone               | [fill in]      |
| Data-protection contact     | [fill in]      |
| DPO (if appointed)          | [fill in / na] |
| Supervisory authority       | [fill in]      |

These fields are already stored on `Tenant` (`name`, `address`,
`zip_code`, `city`, `country`, `email`, `phone_number`) and surface
in the public privacy-policy template. Keep them in sync.

---

## 2. Joint Controllers / Processors (Art. 26 / Art. 28)

For a Solawi on the hosted platform. Rows marked † are sub-processors of the
platform operator: they are covered by the operator's AVV (its §6), not by
a contract of the Solawi's own. A Solawi that hosts Jasmin itself replaces
them with its own providers; the README lists every place that names them
("Running your own deployment").

| Role                                            | Party                                                                                              | Contract on file |
|-------------------------------------------------|----------------------------------------------------------------------------------------------------|------------------|
| Platform operation                              | [the platform operator]                                                                            | [AVV yes/no]     |
| Hosting: servers, database, DNS †               | Akamai Technologies (Linode), servers in Frankfurt am Main — US company, EU-U.S. Data Privacy Framework | operator's AVV   |
| Content delivery network †                      | BunnyWay d.o.o. (bunny.net), Slovenia — edge servers worldwide, standard contractual clauses outside the EU | operator's AVV   |
| Encrypted off-site backups and log copies †     | Hetzner Online GmbH (Germany), Storage Box in the EU                                               | operator's AVV   |
| Operator alerts by email †                      | [the operator's SMTP provider, named in the AVV]                                                   | operator's AVV   |
| Email to members, customers, resellers          | [fill in: your mail provider — Configuration → Email]                                              | [AVV yes/no]     |
| Payment / SEPA                                  | [fill in: your bank]                                                                               | [AVV yes/no]     |
| Bot protection on public forms, if enabled †    | Friendly Captcha GmbH (Germany)                                                                    | operator's AVV   |
| Map tiles of the delivery-station map, loaded on a click | OpenStreetMap Foundation (United Kingdom) — a recipient of its own, not a processor: the visitor's browser fetches the tiles from its servers, which see the IP address, the browser and the Solawi's web address | none needed      |

Error tracking (GlitchTip) and uptime monitoring run on the platform's own
server and add no party; their alerts reach the operator by email. Email
addresses, IP addresses, IBANs and the row values of a database error are
removed from an error report before it is sent; how long it stays is under 3.4.

See [avv-template.md](avv-template.md) for the AVV template you sign
WITH your sub-processors AND, if you host this platform for OTHER
Solawis, the AVV THEY sign with you.

---

## 3. Processing Activities

Each activity is one row in the public-facing Verzeichnis. The codebase
implements all of them — paths refer to `apps/` packages.

### 3.1 Member registration & onboarding

| Field                       | Value                                                                                                                              |
|-----------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| Purpose                     | Onboarding new cooperative members; KYC; consent capture                                                                           |
| Legal basis                 | Art. 6(1)(b) contract performance; Art. 6(1)(c) GenG §15                                                                           |
| Categories of data subjects | Applicants, members                                                                                                                |
| Categories of personal data | Name, address, email, language, requested shares and delivery station, optional message, consents with IP address and browser; in the member record also optional company name, pickup name and birth date |
| Source                      | Self-submitted via the public registration wizard; the member record is completed by the office and the member                     |
| Recipients                  | Office staff (role `office`); the board (role `management`); admin users (role `admin`)                                            |
| Third-country transfers     | None beyond the parties of section 2: the hosting provider is a US company and the content delivery network has edge servers outside the EU, each with the safeguard named there; a visitor who loads the station map fetches its tiles from the United Kingdom. The same holds for every activity below; 3.3 and 3.4 add the mail provider |
| Retention                   | Active membership + 10 years post-cancellation (statutory retention, for example under commercial, tax or cooperative law); rejected applicants and trial members who never join: 6 months after the rejection or the end of the trial, 10 years if they were charged, paid for a cooperative share or had a regular subscription; then anonymisation |
| Security measures           | TLS in transit; per-tenant schema isolation; role-based access; auditlog on writes; rate-limiting                                  |
| Code locations              | `apps/accounts/`, `apps/commissioning/`, `apps/authz/`                                                                             |

### 3.2 SEPA Direct Debit billing

| Field                       | Value                                                                                                                |
|-----------------------------|----------------------------------------------------------------------------------------------------------------------|
| Purpose                     | Collecting contributions and equity payments                                                                         |
| Legal basis                 | Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 (invoice retention)                                           |
| Categories of data subjects | Members, resellers                                                                                                   |
| Categories of personal data | IBAN, account holder, mandate reference, mandate signature date, charge schedule, invoice history                    |
| Source                      | Signed by the member on their own page, or recorded by the office from the signed mandate (member page, SEPA mandates page, CSV import) |
| Recipients                  | Office staff; the board; SEPA service provider (if any)                                                              |
| Retention                   | 10 years per HGB §257 (1) Nr. 4; the SEPA file of a billing run is deleted 10 years after the end of the calendar year of its collection date; mandates plus 14 months after last debit per SEPA rulebook |
| Security measures           | `django-encrypted-model-fields` for IBAN at rest; mandate stored separately; auditlog                                |
| Code locations              | `apps/payments/`                                                                                                     |

### 3.3 Communication (transactional + bulk email)

| Field                       | Value                                                                                                                |
|-----------------------------|----------------------------------------------------------------------------------------------------------------------|
| Purpose                     | Transactional notifications (invoices, deliveries, consent confirmations); operational announcements                 |
| Legal basis                 | Art. 6(1)(b) contract for transactional; Art. 6(1)(a) consent for non-transactional bulk                             |
| Categories of data subjects | Members, customers, resellers                                                                                        |
| Categories of personal data | Name, email, message content, send-time metadata                                                                     |
| Source                      | Triggered by platform events                                                                                         |
| Recipients                  | Your own mail server (Configuration → Email), which delivers each message                                            |
| Third-country transfers     | As 3.1; for the mail itself it depends on the mail provider you configure                                            |
| Retention                   | EmailLog: 90 days; rows in a status that may still need attention (pending, failed): one year |
| Security measures           | TLS to the mail server (STARTTLS or SSL, as configured); its password stored encrypted; your mail provider's own AVV; EmailLog scrubs subject + recipient on member anonymisation |
| Code locations              | `apps/notifications/`                                                                                                |

### 3.4 Login + access logging

| Field                       | Value                                                                                                                |
|-----------------------------|----------------------------------------------------------------------------------------------------------------------|
| Purpose                     | Authentication; brute-force protection (Art. 32 security); audit-trail (Art. 5(2) accountability)                    |
| Legal basis                 | Art. 6(1)(f) legitimate interest in platform security                                                                |
| Categories of data subjects | All authenticated users                                                                                              |
| Categories of personal data | Username, IP, user-agent, success/failure, timestamp; two-factor secret and recovery codes; for an office, management or admin login, the time and IP address of each sign-in in an email to its holder |
| Source                      | Auto-captured by `django-axes` + auditlog; the two-factor data set up by the user                                    |
| Recipients                  | Office staff and the board (read-only); the login's holder, by email through your own mail server, for each sign-in to an office, management or admin login; the two-factor data is read by no one |
| Third-country transfers     | As 3.1; for the sign-in email it depends on the mail provider you configure                                          |
| Retention                   | Failed sign-ins (django-axes): 7 days; auditlog: no time limit, an erasure wipes the erased person's entries; server logs: one year; error reports: 90 days, the entry that groups the same error about a week longer after it last occurred; the email log's row of a sign-in email, without the IP address: 90 days, one year while pending or failed; two-factor data until it is turned off, reset by an admin, or the user is erased |
| Security measures           | JWT auth; rate limiting on /login (20/min) + /register (10/h); failed sign-ins recorded per email and IP address (django-axes), with a lockout after 5 that each deployment switches on (off by default); two-factor secrets and recovery codes encrypted at rest; an email to the holder on each sign-in to an office, management or admin login |
| Code locations              | `apps/accounts/`, `apps/authz/`                                                                                      |

### 3.5 Member-rights workflows (GDPR Art. 15 / 16 / 17 / 20)

| Field                       | Value                                                                                                                |
|-----------------------------|----------------------------------------------------------------------------------------------------------------------|
| Purpose                     | Fulfilling data-subject rights                                                                                       |
| Legal basis                 | Art. 6(1)(c) legal obligation                                                                                        |
| Categories of data subjects | Members, customers, resellers                                                                                        |
| Categories of personal data | Full subject access bundle (everything the user touched); deletion-request metadata; DeletionLog audit row           |
| Source                      | User initiates via Profile › Meine Daten                                                                             |
| Recipients                  | The requesting user; office staff approving / rejecting                                                              |
| Retention                   | SAR exports: not retained — generated on-demand. DeletionLog rows and executed deletion requests: indefinitely (regulator-facing accountability). Rejected, cancelled and never confirmed requests, with the reason of a refused one: 3 years, their IP addresses 90 days |
| Security measures           | Two-step deletion with approval by the office, the board or an admin; rate-limiting (30/h SAR, 5/h request-deletion, 10/min confirm)                     |
| Code locations              | `apps/gdpr/`                                                                                                         |

### 3.6 Reseller customers: offers, orders, delivery notes, invoices

| Field                       | Value |
|-----------------------------|-------|
| Purpose                     | Selling produce to reseller customers: offers, orders, delivery, invoices and payment reminders |
| Legal basis                 | Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 (retention of commercial documents) |
| Categories of data subjects | Reseller customers, their contact persons and their logins (role `customer`) |
| Categories of personal data | Company and contact names, addresses, email addresses, phone numbers, VAT ID, IBAN, invoice recipient, payment terms; orders, delivery notes and invoices with their free-text notes; which offers and reminders went to which address |
| Source                      | Entered by the office; the customer completes its own data and places orders on the customer pages |
| Recipients                  | Office staff; the board; staff and gardeners for packing and delivery; the customer itself |
| Retention                   | 10 years from the end of the calendar year of the last order, delivery note or invoice, or of the last purchase from the customer, then anonymisation; one that is also an active supplier is kept; the finalized documents stay, without their free-text notes; their PDF and XML files are deleted 10 years after the end of the calendar year; offer PDFs sent: 6 years |
| Security measures           | Field-level encryption for IBAN; finalized documents protected against change in the application and in the database, invoices sealed with a hash; a customer login reads only its own reseller's data; auditlog on writes |
| Code locations              | `apps/commissioning/` |

### 3.7 Suppliers: purchases and organic certificates

| Field                       | Value |
|-----------------------------|-------|
| Purpose                     | Buying produce, seeds and seedlings; documenting purchases and that bought produce is organic |
| Legal basis                 | Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 and the organic certification rules (proof of origin) |
| Categories of data subjects | Suppliers and their contact persons; seed and seedling vendors |
| Categories of personal data | Company and contact names, addresses, email addresses, phone numbers, VAT ID, IBAN, organic control number and certificates; purchases with dates, amounts, prices and notes; of a seed or seedling vendor a name and an email address |
| Source                      | Entered by the farm: office, staff and gardeners |
| Recipients                  | Office staff; the board; staff and gardeners; the organic control body, for the organic inspection |
| Retention                   | 10 years from the end of the calendar year of the last purchase, made or planned, then anonymisation, once the supplier is set to inactive; one the farm only bought from also stays while it is an active customer or donation recipient; one without any purchase is kept until it is erased on request. An erasure clears the notes on its purchases; after one on request its organic certificates stay until 10 years after the end of the year of the last purchase. Seed and seedling vendors: until the farm deletes them |
| Security measures           | Field-level encryption for IBAN; role-based access; auditlog on writes |
| Code locations              | `apps/commissioning/`, `apps/cultivation/` |

### 3.8 Delivery-station hosts

| Field                       | Value |
|-----------------------------|-------|
| Purpose                     | Running the delivery stations where members collect their shares: reaching the host, planning tours, telling members how to find and use the station |
| Legal basis                 | Art. 6(1)(b) contract: the agreement with the host and the delivery to the members |
| Categories of data subjects | Hosts of delivery stations, who can be private persons |
| Categories of personal data | Contact name and phone number, address and coordinates of the station, access code, description, picture or photo link, messenger group link; of a host kept as a contact also email addresses, IBAN and VAT ID |
| Source                      | Entered by the office |
| Recipients                  | Office staff; the board; staff and gardeners for tours and lists; members, for the stations of their own running subscriptions |
| Retention                   | Until the office changes or empties them; no automatic deletion |
| Security measures           | Members read the contact, the access code and the group link only of the stations of their own running subscriptions; field-level encryption for IBAN; auditlog on writes to the host's contact record |
| Code locations              | `apps/commissioning/` |

### 3.9 Support requests to the platform operator

| Field                       | Value |
|-----------------------------|-------|
| Purpose                     | Answering the questions and problem reports the farm's team sends to the platform's operators |
| Legal basis                 | Art. 6(1)(f) legitimate interest in operating and supporting the platform |
| Categories of data subjects | The farm's office, staff and gardener logins that write a ticket; persons named in its free text |
| Categories of personal data | Name, email address and roles of the writer; subject and messages; page, browser, app version, window size and language |
| Source                      | Written by the user in the support form; the technical context is captured with it |
| Recipients                  | The platform's operators, who read the tickets of every farm; the farm's office, the board and admins for the farm's own tickets |
| Retention                   | 180 days after the last activity in a resolved or closed ticket, 1 year after it in any other; at the latest until the farm leaves the platform |
| Security measures           | Kept outside the farm's own schema, each farm reading only its own tickets and a staff or gardener login only its own; query strings removed from the page address; erasing a login clears its name, address and technical context |
| Code locations              | `apps/shared/support/` |

### 3.10 Staff plan: weekly plan, absences and Saturday shifts

| Field                       | Value |
|-----------------------------|-------|
| Purpose                     | Planning who works on which day and in which area; recording who is absent |
| Legal basis                 | To be confirmed by the farm as the employer, for example Art. 6(1)(b), performance of the employment contract |
| Categories of data subjects | Employees of the farm, former ones included |
| Categories of personal data | Name in the weekly plan, first and last name, employee number, weekly hours as a planning guide, active or not; the days and areas an employee is planned on; days of absence, each with a category; where an HR system is connected, that system's id of the employee |
| Source                      | Entered by the office; optionally the farm's HR system, whose employee names and approved absences the office fetches with a button. The reason of an absence is not taken from the HR system; the farm names the absence categories freely, and an absence entered by hand can be filed under any of them. For the employees the HR system lists, a sync removes the absences it doesn't have, also those entered by hand, and files the others under the default category |
| Recipients                  | Office staff, the board and admins; staff and gardener logins (read-only); whoever the farm gives a saved image of the weekly plan or a PDF of the Saturday shifts to |
| Third-country transfers     | As 3.1. A connected HR system receives no employee data |
| Retention                   | No automatic deletion: weekly plans, absences and the employees themselves stay. An employee with a planned day or an absence on record can be set to inactive, but not deleted, and weekly plans of past weeks can't be changed. The data export and the erasure of a person leave the staff plan out |
| Security measures           | Per-tenant schema isolation; role-based access, changes by office, board and admins only; the HR system is read over HTTPS only, its access token stored encrypted. Changes to the staff plan are not recorded in the change history |
| Code locations              | `apps/staff/` |

---

## 4. Technical & Organisational Measures (Art. 32)

Concrete platform measures that satisfy Art. 32 — all already in code:

- **In transit:** TLS via gateway nginx + Let's Encrypt wildcard;
  deployment details are documented internally. Where the content
  delivery network fronts the farm's web address, TLS ends at its edge
  server and the request is encrypted again to the gateway, so the network
  handles every request in clear, sign-ins and bank details included
- **At rest:** PostgreSQL with `django-encrypted-model-fields` for IBAN
  and the two-factor secrets and recovery codes, signed JWTs, hashed
  passwords (Django default + zxcvbn validator)
- **Access control:** role-based (`member` / `customer` / `staff` /
  `gardener` / `office` / `management` / `admin`);
  per-tenant schema isolation prevents cross-tenant reads
- **Audit:** `django-auditlog` on writes to member, reseller, billing and
  login records, not on the staff plan; throttle-scope enforcement via class
  attribute
- **Backups:** AES-256 GPG-encrypted `pg_dump` and media archive, deleted
  after 12 months, off-host copies included; the `DeletionLog` is also
  kept outside the database, with an encrypted off-host copy, and a restore
  replays it so anonymised PII doesn't resurrect; each day's application log
  is copied encrypted beside the backups and off-host, and deleted after one
  year
- **Brute-force protection:** per-endpoint throttle scopes; failed
  sign-ins recorded per email and IP address (`django-axes`), with a
  lockout after 5 that each deployment switches on (off by default)
- **Bot protection:** a honeypot field on registration (silent drop on bot
  fills); Friendly Captcha on the public forms where the deployment enables it

---

## 5. Review schedule

This document is reviewed at least once per year and after every
material change to the data flows (new sub-processor, new column
holding personal data, new role with PII access). Each review
appends a row below.

| Date       | Reviewer       | Notes                          |
|------------|----------------|--------------------------------|
| 2026-06-02 | Initial draft  | Extracted from codebase state  |
| 2026-12-28 | Codebase review | Activities 3.6 to 3.9 added; transfers, sign-in and audit-log retention, TLS at the content delivery network and bot protection corrected |
| 2026-12-29 | Codebase review | OpenStreetMap Foundation named as recipient of the station map's tile requests; the off-site backup storage also holds an encrypted copy of each day's application log, for one year |
| 2026-12-30 | Codebase review | Email to the holder of an office, management or admin login on each sign-in added to 3.4; retention of SEPA files (3.2), deletion requests that ended without an erasure (3.5), invoice and delivery-note files (3.6), inactive suppliers (3.7) and unresolved support tickets (3.9) added; backups deleted after 12 months, off-host copies included, instead of one a month kept |
| 2026-12-31 | Codebase review | The member record's own IBAN and account holder (3.1) can no longer be entered anywhere; the organic control body named as a recipient of supplier data (3.7); error reports and their retention added (section 2, 3.4) |
| 2026-12-31 | Codebase review | Staff plan added as 3.10; roles completed, and the change history's gap named (section 4); retention of former members (3.1) described without paragraphs |
| 2026-12-31 | Codebase review | The member record's own IBAN and account holder (3.1) deleted; a member's bank details are only those of the SEPA mandate (3.2). Backups taken before hold them, encrypted, for up to a year |
| 2026-12-31 | Codebase review | Limit of the data export corrected to 30 an hour (3.5); data inventory: loans, transfers, charges, offer PDFs and the records of sent offers and reminders added, route for corrections and the unused `last_login_ip` corrected; export and erasure of a login without a member or reseller, by an admin, added |
