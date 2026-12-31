"""Art. 30 Record-of-Processing-Activities (VVT) — codebase facts.

The platform-level facts (which activities exist, what categories of
data each one touches, what the retention rule is, where the code
lives) are static — they describe **what the codebase does**, not
what an individual tenant configured. So they live here as a Python
data structure rather than per-tenant DB rows.

The tenant-specific overlay (controller name, address, supervisory
authority, …) gets layered on at serialisation time in
:func:`apps.gdpr.views.gdpr_processing_activities_view` from the
live ``Tenant`` row. That keeps the codebase facts in one place
and the tenant operational config in another — same separation
that ``processing-activities.md`` documents in prose.

Schema:

  * **CONTROLLER_FIELDS** — keys the serializer pulls off the tenant
    AND keys the auditor expects to see filled in.
  * **PROCESSORS** — the sub-processors / joint-controllers the
    codebase relies on. Tenant overlay sets the "AVV on file" yes/no
    column (which is operational, not code-level).
  * **ACTIVITIES** — the Art. 30 records. One ``Activity`` per
    subsection of section 3 of ``processing-activities.md``, under the
    same label and in the same order
    (``tests/test_processing_activities_document.py``). Fields:
    ``key``, ``label``, ``purpose``, ``legal_basis``,
    ``data_subjects``, ``personal_data``, ``source``, ``recipients``,
    ``third_country_transfers``, ``retention``, ``security_measures``,
    ``code_locations``.
  * **TOMS** — the Art. 32 Technical & Organisational Measures
    (separate block in the prose doc + the auditor checklist).

When the codebase grows a new processing activity (new domain area,
new column holding personal data), add a row here AND extend
``processing-activities.md`` AND ``data-inventory.md``. The three
must agree.

"""

from __future__ import annotations

from dataclasses import asdict, dataclass

CONTROLLER_FIELDS: tuple[str, ...] = (
    # The platform pulls these off the live ``Tenant`` row. Static
    # here just to document the contract: an auditor expects every
    # one of these populated before they accept the VVT as
    # Art-30-compliant.
    "organisation_name",
    "legal_form",
    "registered_address",
    "contact_email",
    "contact_phone",
    "data_protection_contact",
    "dpo",
    "supervisory_authority",
)


# Processors and other recipients of the hosted platform. The "AVV
# yes/no" column is intentionally NOT here — that's an operational
# question the tenant answers, not a code fact. The endpoint surfaces
# this list and the office UI lets the admin tick each one off. Rows
# marked [tenant-specific] are the tenant's own choice; the rest come
# with the platform. Error tracking (GlitchTip) and uptime monitoring run
# on the platform's own server, so they add no party. Another deployment
# replaces them with its own (README.md, "Running your own deployment").
PROCESSORS: list[dict[str, str]] = [
    {
        "role": "Platform operation (processor, under the AVV)",
        "party": "The operator of this platform",
    },
    {
        "role": "Hosting: servers, database, DNS (sub-processor)",
        "party": (
            "Akamai Technologies (Linode), servers in Frankfurt am Main — "
            "a US company, certified under the EU-U.S. Data Privacy Framework"
        ),
    },
    {
        "role": "Content delivery network for the tenant's web address (sub-processor)",
        "party": (
            "BunnyWay d.o.o. (bunny.net), Slovenia — edge servers worldwide, "
            "standard contractual clauses for those outside the EU"
        ),
    },
    {
        "role": "Encrypted off-site backups and log copies (sub-processor)",
        "party": "Hetzner Online GmbH (Germany), Storage Box in the EU",
    },
    {
        "role": "Operator alerts by email (sub-processor)",
        "party": "The platform operator's SMTP provider, named in the AVV",
    },
    {
        "role": "Email to members, customers and resellers",
        "party": "[tenant-specific] — the mail server set under Configuration → Email",
    },
    {
        "role": "Payment / SEPA",
        "party": "[tenant-specific] — the tenant's bank",
    },
    {
        "role": "Bot protection on public forms, only where enabled (sub-processor)",
        "party": "Friendly Captcha GmbH (Germany)",
    },
    {
        "role": (
            "Map tiles of the delivery-station map, loaded on a click "
            "(a recipient of its own, not a processor)"
        ),
        "party": (
            "OpenStreetMap Foundation, United Kingdom — the visitor's browser "
            "fetches the tiles from its servers, which see the IP address, the "
            "browser and the tenant's web address"
        ),
    },
]


# The transfers every activity shares: its data lies with the platform's
# processors and with nobody else abroad. The station map's tiles are the one
# request a browser sends to another party.
PROCESSOR_TRANSFERS = (
    "None beyond the parties listed above: the hosting provider is a US "
    "company and the content delivery network has edge servers outside the "
    "EU, each with the safeguard named there; a visitor who loads the station "
    "map fetches its tiles from the United Kingdom"
)


@dataclass(frozen=True)
class Activity:
    """One Art. 30(1) processing-activity record."""

    key: str
    label: str
    purpose: str
    legal_basis: str
    data_subjects: str
    personal_data: str
    source: str
    recipients: str
    third_country_transfers: str
    retention: str
    security_measures: str
    code_locations: list[str]


ACTIVITIES: list[Activity] = [
    Activity(
        key="member_registration",
        label="Member registration & onboarding",
        purpose="Onboarding new cooperative members; KYC; consent capture",
        legal_basis=("Art. 6(1)(b) contract performance; Art. 6(1)(c) GenG §15"),
        data_subjects="Applicants, members",
        personal_data=(
            "Name, address, email, language, requested shares and delivery "
            "station, optional message, consents with IP address and browser; "
            "in the member record also optional company name, pickup name and "
            "birth date"
        ),
        source=(
            "Self-submitted via the public registration wizard; the member "
            "record is completed by the office and the member"
        ),
        recipients=(
            "Office staff (role 'office'); the board (role 'management'); "
            "admin users (role 'admin')"
        ),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "Active membership + 10 years post-cancellation (statutory "
            "retention, for example under commercial, tax or cooperative law); "
            "rejected applicants and trial members who never join: 6 months "
            "after the rejection or the end of the trial, 10 years if they were "
            "charged, paid for a cooperative share or had a regular subscription; "
            "then anonymisation"
        ),
        security_measures=(
            "TLS in transit; per-tenant schema isolation; role-based access; "
            "auditlog on writes; rate-limiting"
        ),
        code_locations=[
            "apps/accounts/",
            "apps/commissioning/",
            "apps/authz/",
        ],
    ),
    Activity(
        key="sepa_billing",
        label="SEPA Direct Debit billing",
        purpose="Collecting contributions and equity payments",
        legal_basis=(
            "Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 (invoice retention)"
        ),
        data_subjects="Members, resellers",
        personal_data=(
            "IBAN, account holder, mandate reference, "
            "mandate signature date, charge schedule, invoice history"
        ),
        source=(
            "Signed by the member on their own page, or recorded by the "
            "office from the signed mandate (member page, SEPA mandates page, "
            "CSV import)"
        ),
        recipients="Office staff; the board; SEPA service provider (if any)",
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "10 years per HGB §257 (1) Nr. 4; the SEPA file of a billing run is "
            "deleted 10 years after the end of the calendar year of its "
            "collection date; mandates plus 14 months after last debit per SEPA "
            "rulebook"
        ),
        security_measures=(
            "django-encrypted-fields for IBAN at rest; mandate stored "
            "separately; auditlog"
        ),
        code_locations=["apps/payments/"],
    ),
    Activity(
        key="communication",
        label="Communication (transactional + bulk email)",
        purpose=(
            "Transactional notifications (invoices, deliveries, consent "
            "confirmations); operational announcements"
        ),
        legal_basis=(
            "Art. 6(1)(b) contract for transactional; Art. 6(1)(a) "
            "consent for non-transactional bulk"
        ),
        data_subjects="Members, customers, resellers",
        personal_data="Name, email, message content, send-time metadata",
        source="Triggered by platform events",
        recipients=(
            "The tenant's own mail server (Configuration → Email), which "
            "delivers each message"
        ),
        third_country_transfers=(
            f"{PROCESSOR_TRANSFERS}; for the mail itself it depends on the mail "
            "provider the tenant configures"
        ),
        retention=(
            "EmailLog: 90 days; rows in a status that may still need attention "
            "(pending, failed): one year"
        ),
        security_measures=(
            "TLS to the mail server (STARTTLS or SSL, as configured); its "
            "password stored encrypted; the mail provider's own AVV with "
            "the tenant; EmailLog scrubs subject + recipient on member "
            "anonymisation"
        ),
        code_locations=["apps/notifications/"],
    ),
    Activity(
        key="auth_logging",
        label="Login + access logging",
        purpose=(
            "Authentication; brute-force protection (Art. 32 security); "
            "audit-trail (Art. 5(2) accountability)"
        ),
        legal_basis=("Art. 6(1)(f) legitimate interest in platform security"),
        data_subjects="All authenticated users",
        personal_data=(
            "Username, IP, user-agent, success/failure, timestamp; "
            "two-factor secret and recovery codes; for an office, management or "
            "admin login, the time and IP address of each sign-in in an email "
            "to its holder"
        ),
        source=(
            "Auto-captured by django-axes + auditlog; the two-factor data "
            "set up by the user"
        ),
        recipients=(
            "Office staff and the board (read-only); the login's holder, by "
            "email through the tenant's own mail server, for each sign-in to an "
            "office, management or admin login; the two-factor data is read by "
            "no one"
        ),
        third_country_transfers=(
            f"{PROCESSOR_TRANSFERS}; for the sign-in email it depends on the "
            "mail provider the tenant configures"
        ),
        retention=(
            "Failed sign-ins (django-axes): 7 days; auditlog: no time limit, an "
            "erasure wipes the erased person's entries; server logs: one year; "
            "error reports: 90 days, the entry that groups the same error about "
            "a week longer after it last occurred; "
            "the email log's row of a sign-in email, without the IP address: 90 "
            "days, one year while pending or failed; two-factor data until it "
            "is turned off, reset by an admin, or the user is erased"
        ),
        security_measures=(
            "JWT auth; rate limiting on /login (20/min) + /register "
            "(10/h); failed sign-ins recorded per email and IP address "
            "(django-axes), with a lockout after 5 that each deployment "
            "switches on (off by default); two-factor secrets and recovery "
            "codes encrypted at rest; an email to the holder on each sign-in to "
            "an office, management or admin login"
        ),
        code_locations=["apps/accounts/", "apps/authz/"],
    ),
    Activity(
        key="member_rights",
        label="Member-rights workflows (GDPR Art. 15 / 16 / 17 / 20)",
        purpose="Fulfilling data-subject rights",
        legal_basis="Art. 6(1)(c) legal obligation",
        data_subjects="Members, customers, resellers",
        personal_data=(
            "Full subject access bundle (everything the user touched); "
            "deletion-request metadata; DeletionLog audit row"
        ),
        source="User initiates via Profile › Meine Daten",
        recipients=("The requesting user; office staff approving / rejecting"),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "SAR exports: not retained — generated on-demand. "
            "DeletionLog rows and executed deletion requests: indefinitely "
            "(regulator-facing accountability). Rejected, cancelled and never "
            "confirmed requests, with the reason of a refused one: 3 years, "
            "their IP addresses 90 days"
        ),
        security_measures=(
            "Two-step deletion with approval by the office, the board or an "
            "admin; rate-limiting (30/h SAR, 5/h request-deletion, 10/min confirm)"
        ),
        code_locations=["apps/gdpr/"],
    ),
    Activity(
        key="reseller_customers",
        label="Reseller customers: offers, orders, delivery notes, invoices",
        purpose=(
            "Selling produce to reseller customers: offers, orders, delivery, "
            "invoices and payment reminders"
        ),
        legal_basis=(
            "Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 (retention "
            "of commercial documents)"
        ),
        data_subjects=(
            "Reseller customers, their contact persons and their logins "
            "(role 'customer')"
        ),
        personal_data=(
            "Company and contact names, addresses, email addresses, phone "
            "numbers, VAT ID, IBAN, invoice recipient, payment terms; orders, "
            "delivery notes and invoices with their free-text notes; which "
            "offers and reminders went to which address"
        ),
        source=(
            "Entered by the office; the customer completes its own data and "
            "places orders on the customer pages"
        ),
        recipients=(
            "Office staff; the board; staff and gardeners for packing and "
            "delivery; the customer itself"
        ),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "10 years from the end of the calendar year of the last order, "
            "delivery note or invoice, or of the last purchase from the customer, "
            "then anonymisation; one that is also an active supplier is kept; "
            "the finalized documents stay, without their free-text notes; their "
            "PDF and XML files are deleted 10 years after the end of the "
            "calendar year; offer PDFs sent: 6 years"
        ),
        security_measures=(
            "Field-level encryption for IBAN; finalized documents protected "
            "against change in the application and in the database, invoices "
            "sealed with a hash; a customer login reads only its own "
            "reseller's data; auditlog on writes"
        ),
        code_locations=["apps/commissioning/"],
    ),
    Activity(
        key="suppliers",
        label="Suppliers: purchases and organic certificates",
        purpose=(
            "Buying produce, seeds and seedlings; documenting purchases and "
            "that bought produce is organic"
        ),
        legal_basis=(
            "Art. 6(1)(b) contract; Art. 6(1)(c) HGB §257 / AO §147 and the "
            "organic certification rules (proof of origin)"
        ),
        data_subjects=(
            "Suppliers and their contact persons; seed and seedling vendors"
        ),
        personal_data=(
            "Company and contact names, addresses, email addresses, phone "
            "numbers, VAT ID, IBAN, organic control number and certificates; "
            "purchases with dates, amounts, prices and notes; of a seed or "
            "seedling vendor a name and an email address"
        ),
        source="Entered by the farm: office, staff and gardeners",
        recipients=(
            "Office staff; the board; staff and gardeners; the organic control "
            "body, for the organic inspection"
        ),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "10 years from the end of the calendar year of the last purchase, "
            "made or planned, then anonymisation, once the supplier is set to "
            "inactive; one the farm only bought from also stays while it is an "
            "active customer or donation recipient; one without any purchase is "
            "kept until it is erased on request. An erasure clears the notes on "
            "its purchases; after one on request its organic certificates stay "
            "until 10 years after the end of the year of the last purchase. "
            "Seed and seedling vendors: until the farm deletes them"
        ),
        security_measures=(
            "Field-level encryption for IBAN; role-based access; auditlog on writes"
        ),
        code_locations=["apps/commissioning/", "apps/cultivation/"],
    ),
    Activity(
        key="delivery_station_hosts",
        label="Delivery-station hosts",
        purpose=(
            "Running the delivery stations where members collect their "
            "shares: reaching the host, planning tours, telling members how to "
            "find and use the station"
        ),
        legal_basis=(
            "Art. 6(1)(b) contract: the agreement with the host and the "
            "delivery to the members"
        ),
        data_subjects="Hosts of delivery stations, who can be private persons",
        personal_data=(
            "Contact name and phone number, address and coordinates of the "
            "station, access code, description, picture or photo link, "
            "messenger group link; of a host kept as a contact also email "
            "addresses, IBAN and VAT ID"
        ),
        source="Entered by the office",
        recipients=(
            "Office staff; the board; staff and gardeners for tours and lists; "
            "members, for the stations of their own running subscriptions"
        ),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=("Until the office changes or empties them; no automatic deletion"),
        security_measures=(
            "Members read the contact, the access code and the group link "
            "only of the stations of their own running subscriptions; "
            "field-level encryption for IBAN; auditlog on writes to the host's "
            "contact record"
        ),
        code_locations=["apps/commissioning/"],
    ),
    Activity(
        key="support_tickets",
        label="Support requests to the platform operator",
        purpose=(
            "Answering the questions and problem reports the farm's team "
            "sends to the platform's operators"
        ),
        legal_basis=(
            "Art. 6(1)(f) legitimate interest in operating and supporting the platform"
        ),
        data_subjects=(
            "The farm's office, staff and gardener logins that write a ticket; "
            "persons named in its free text"
        ),
        personal_data=(
            "Name, email address and roles of the writer; subject and "
            "messages; page, browser, app version, window size and language"
        ),
        source=(
            "Written by the user in the support form; the technical context "
            "is captured with it"
        ),
        recipients=(
            "The platform's operators, who read the tickets of every farm; the "
            "farm's office, the board and admins for the farm's own tickets"
        ),
        third_country_transfers=PROCESSOR_TRANSFERS,
        retention=(
            "180 days after the last activity in a resolved or closed ticket, "
            "1 year after it in any other; at the latest until the farm leaves "
            "the platform"
        ),
        security_measures=(
            "Kept outside the farm's own schema, each farm reading only its "
            "own tickets and a staff or gardener login only its own; query "
            "strings removed from the page address; erasing a login clears "
            "its name, address and technical context"
        ),
        code_locations=["apps/shared/support/"],
    ),
    Activity(
        key="staff_plan",
        label="Staff plan: weekly plan, absences and Saturday shifts",
        purpose=(
            "Planning who works on which day and in which area; recording who is absent"
        ),
        legal_basis=(
            "To be confirmed by the farm as the employer, for example Art. "
            "6(1)(b), performance of the employment contract"
        ),
        data_subjects="Employees of the farm, former ones included",
        personal_data=(
            "Name in the weekly plan, first and last name, employee number, "
            "weekly hours as a planning guide, active or not; the days and areas "
            "an employee is planned on; days of absence, each with a category; "
            "where an HR system is connected, that system's id of the employee"
        ),
        source=(
            "Entered by the office; optionally the farm's HR system, whose "
            "employee names and approved absences the office fetches with a "
            "button. The reason of an absence is not taken from the HR system; "
            "the farm names the absence categories freely, and an absence entered "
            "by hand can be filed under any of them. For the employees the HR "
            "system lists, a sync removes the absences it doesn't have, also "
            "those entered by hand, and files the others under the default "
            "category"
        ),
        recipients=(
            "Office staff, the board and admins; staff and gardener logins "
            "(read-only); whoever the farm gives a saved image of the weekly plan "
            "or a PDF of the Saturday shifts to"
        ),
        third_country_transfers=(
            f"{PROCESSOR_TRANSFERS}. A connected HR system receives no employee data"
        ),
        retention=(
            "No automatic deletion: weekly plans, absences and the employees "
            "themselves stay. An employee with a planned day or an absence on "
            "record can be set to inactive, but not deleted, and weekly plans of "
            "past weeks can't be changed. The data export and the erasure of a "
            "person leave the staff plan out"
        ),
        security_measures=(
            "Per-tenant schema isolation; role-based access, changes by office, "
            "board and admins only; the HR system is read over HTTPS only, its "
            "access token stored encrypted. Changes to the staff plan are not "
            "recorded in the change history"
        ),
        code_locations=["apps/staff/"],
    ),
]


# Art. 32 Technical & Organisational Measures — the platform-side
# guarantees the controller can cite to a supervisory authority
# without having to re-introspect the code.
TOMS: list[dict[str, str]] = [
    {
        "label": "Encryption in transit",
        "value": (
            "TLS terminated at the gateway nginx with a Let's Encrypt "
            "wildcard certificate, renewed automatically by certbot; HSTS "
            "enabled. Where the content delivery network fronts the farm's "
            "web address, TLS ends at its edge server and the request is "
            "encrypted again to the gateway, so the network handles every "
            "request in clear, sign-ins and bank details included"
        ),
    },
    {
        "label": "Encryption at rest",
        "value": (
            "PostgreSQL with django-encrypted-fields for IBAN and the "
            "two-factor secrets and recovery codes; signed JWTs; hashed "
            "passwords (Django default + zxcvbn)"
        ),
    },
    {
        "label": "Access control",
        "value": (
            "Role-based (member / customer / staff / gardener / office / "
            "management / admin); per-tenant schema isolation prevents "
            "cross-tenant reads"
        ),
    },
    {
        "label": "Audit logging",
        "value": (
            "django-auditlog on writes to member, reseller, billing and login "
            "records, not on the staff plan; throttle-scope enforcement via "
            "class attribute"
        ),
    },
    {
        "label": "Backups",
        "value": (
            "AES-256 GPG-encrypted pg_dump and media archive, deleted after "
            "12 months, off-host copies included; the DeletionLog is also kept "
            "outside the database, with an encrypted off-host copy, and a "
            "restore replays it so anonymised PII doesn't resurrect; each "
            "day's application log is copied encrypted beside the backups "
            "and off-host, and deleted after one year"
        ),
    },
    {
        "label": "Brute-force protection",
        "value": (
            "Per-endpoint throttle scopes; failed sign-ins recorded per email "
            "and IP address (django-axes), with a lockout after 5 that each "
            "deployment switches on (off by default)"
        ),
    },
    {
        "label": "Bot protection",
        "value": (
            "Honeypot field on the registration form; Friendly Captcha on the "
            "public forms where the deployment enables it"
        ),
    },
]


def activity_dicts() -> list[dict]:
    """Return the activity records as plain dicts (serializer-friendly)."""
    return [asdict(a) for a in ACTIVITIES]
