"""Discovery guard for the field-classification map.

Walks every model of every first-party app and flags a column that is NOT
classified in ``apps.gdpr.field_classes.FIELD_CLASSIFICATION`` although

- its **name** looks like PII (``email``, ``iban``, ``phone``,
  ``address``, …),
- its **type** can hold anything (long text, JSON, a file, an IP address,
  an encrypted value), or
- it is a short column for **free text** (``note``, ``description``, …).

The point: when a future PR adds, say, a ``remarks`` text column on a
Member, or an ``email_4`` on ContactEntity, this test fails at PR time
with a message naming the exact field. The PR author then has to either:

  (a) add the field to ``FIELD_CLASSIFICATION`` (classifying it as
      PII_IMMEDIATE / PII_RETAINED / TOMBSTONE) — and, for a model the
      erasure doesn't handle yet, wire it into
      ``apps/gdpr/services/anonymization.py``: the classification alone
      clears nothing, OR
  (b) add it to :data:`IGNORE_FIELDS` below with a justification.

Both are conscious decisions; either is fine. What's NOT fine is
silently shipping a new PII column that ``anonymize_user`` doesn't
know about.

The ignore list is the documentation. Anything in it is a deliberate
choice, and its reason says so when the column can hold personal data
that an erasure doesn't clear. Read it like a code comment.

A short text column that names a person under another name
(``creator_name``, ``short_name_for_weekly_plan``) is not flagged:
whoever adds one has to think of it.
"""

from __future__ import annotations

import pytest
from django.apps import apps

from apps.gdpr.field_classes import FIELD_CLASSIFICATION

# ---------------------------------------------------------------------------
# Tokens that, if they appear in a field name, raise a PII suspicion. Mix of
# substring tokens (``email`` catches ``email_2``, ``invoice_email``…) and
# exact-name tokens (``uid`` exact, because ``uuid`` shouldn't match).
# ---------------------------------------------------------------------------
PII_SUBSTRING_TOKENS = (
    "email",
    "iban",
    "phone",
    "address",
    "first_name",
    "last_name",
    "company_name",
    "pickup_name",
    "contact_name",
    "name_for_member_pages",
    "invoice_name",
    "account_owner",
    "account_holder",
    "sepa_mandate_reference",
    "ip_address",
    "last_login_ip",
    "user_agent",
    "city",
    "zip_code",
    "country",
    # Free-text reasons of a cancellation or rejection routinely hold PII —
    # force every such column to be classified or
    # explicitly ignored. Exact-ish names, not a broad "reason", so
    # a choice such as ``waiting_list_reason`` isn't dragged in.
    "cancellation_reason",
    "cancelled_reason",
    "rejection_reason",
    "acronym",
    "coords_lat",
    "coords_lon",
    "access_code",
)
PII_EXACT_TOKENS = (
    "username",
    "recipient",
    "bic",
    "uid",
    "avatar",
)

# Field names that ALWAYS indicate PII regardless of column type.
# Without this list the walker below skips date/integer/boolean
# columns entirely (to avoid e.g. ``capacity`` matching ``city``),
# which means PII dates like ``birth_date`` would slip through silently.
# Add a new entry here whenever a field of a non-text type is
# personal data (e.g. a hypothetical ``passport_expiry: DateField``).
PII_NAMES_ANY_TYPE = (
    "birth_date",
    "date_of_birth",
    "dob",
)


def _field_looks_like_pii(field_name: str) -> bool:
    if field_name in PII_EXACT_TOKENS:
        return True
    return any(token in field_name for token in PII_SUBSTRING_TOKENS)


# Column types that can hold anything, so each one is a decision whatever its
# name. ``get_internal_type`` names an encrypted field "TextField", an
# ``EncryptedCharField`` too, and an ``ImageField`` "FileField".
DECIDED_BY_TYPE = frozenset(
    {
        "TextField",
        "JSONField",
        "FileField",
        "GenericIPAddressField",
    }
)

# Short text columns are flagged by their name only. Booleans + numeric +
# date types are excluded so that:
#   - ``offer_via_email`` (Boolean: does this reseller want emails?)
#     doesn't get flagged on the substring "email".
#   - ``capacity`` (PositiveIntegerField) doesn't get flagged on the
#     "city" substring inside its name.
PII_CAPABLE_FIELD_TYPES = frozenset(
    {
        "CharField",
        "EmailField",
        "URLField",
        "SlugField",
    }
)

# Free text in a short column. Whole names: "note" as a substring would match
# ``delivery_note_number_prefix``.
FREE_TEXT_NAMES = frozenset(
    {
        "note",
        "notes",
        "description",
        "info",
        "subject",
        "body",
        "reason",
    }
)


def _needs_decision(field) -> bool:
    """Whether the column has to be classified or ignored."""
    if field.name in PII_NAMES_ANY_TYPE:
        return True
    internal_type = field.get_internal_type()
    if internal_type in DECIDED_BY_TYPE:
        return True
    if internal_type not in PII_CAPABLE_FIELD_TYPES:
        return False
    return field.name in FREE_TEXT_NAMES or _field_looks_like_pii(field.name)


# ---------------------------------------------------------------------------
# Explicit allow-list of columns that are flagged but intentionally not
# classified for anonymization. Each entry needs a one-line justification —
# this dict is the audit trail for any future "why isn't X scrubbed?" question.
# Where the column can hold personal data that an erasure leaves in place, the
# justification says so.
# Format: {(model_label, field_name): "reason"}
# ---------------------------------------------------------------------------
IGNORE_FIELDS: dict[tuple[str, str], str] = {
    # DeletionLog is the audit trail of GDPR requests. Storing the
    # original email is the entire point — without it, restore-replay
    # can't find the row to re-anonymize after a backup restore.
    ("gdpr.DeletionLog", "user_email"): (
        "Audit trail of the deletion event itself; required for "
        "restore-replay (apps/gdpr/management/commands/replay_gdpr_deletions.py)."
    ),
    # An executed DeletionRequest is the proof of the erasure, and its
    # PII-shaped columns are that proof: they stay, for the same reason as
    # ``DeletionLog.user_email`` above. A request that ended without an
    # erasure is deleted three years later, its IP addresses are emptied
    # after 90 days (prune_deletion_requests).
    ("gdpr.DeletionRequest", "requested_email"): (
        "Snapshot of the requester's email at request time, which preserves who "
        "asked, when. It goes with a request that ended without an erasure, "
        "three years after the end."
    ),
    ("gdpr.DeletionRequest", "email_confirmed_ip"): (
        "IP that clicked the confirmation link, evidence that an executed deletion "
        "was confirmed from a real device. Emptied 90 days after a request ended "
        "without an erasure."
    ),
    ("gdpr.DeletionRequest", "requested_ip"): (
        "Evidence of where an executed request came from. Emptied 90 days after a "
        "request ended without an erasure."
    ),
    ("gdpr.DeletionRequest", "admin_rejection_reason"): (
        "Kept on purpose, as evidence of why the office refused the request. Free "
        "text about the person, which a later erasure doesn't clear; it goes with "
        "the request, three years after the refusal."
    ),
    ("gdpr.DeletionLog", "description"): "A fixed text about the erasure itself.",
    # DeliveryStation is shared infrastructure (a pickup point used
    # by many members). contact_name / contact_phone / access_code
    # belong to the STATION, not to any single data subject — they're
    # B2B operational data (e.g. "key in the lockbox, code 4711",
    # "call Maria at the bakery"). Not deleted with any one member.
    ("commissioning.DeliveryStation", "contact_name"): (
        "Belongs to the pickup point, not to any single member. "
        "Shared infrastructure — no single data subject."
    ),
    ("commissioning.DeliveryStation", "contact_phone"): (
        "Belongs to the pickup point, not to any single member. "
        "Shared infrastructure — no single data subject."
    ),
    ("commissioning.DeliveryStation", "access_code"): (
        "Door / lockbox code for the pickup point. Not personal data."
    ),
    **{
        (model_label, field_name): (
            "Belongs to the pickup point and stays while the station runs. It can "
            "name or show the station's host, whose erasure doesn't clear it."
        )
        for model_label, field_name in (
            ("commissioning.DeliveryStation", "info"),
            ("commissioning.DeliveryStation", "picture"),
            ("commissioning.DeliveryStationDay", "special_instructions"),
        )
    },
    # SharesDeliveryDay / OrdersDeliveryDay use ``acronym`` as a
    # short route code (e.g. "MO", "DI") in delivery planning. Not
    # a person's name acronym.
    ("commissioning.SharesDeliveryDay", "acronym"): (
        "Route code abbreviation (e.g. 'MO' for Montag), not personal data."
    ),
    ("commissioning.OrdersDeliveryDay", "acronym"): (
        "Route code abbreviation (e.g. 'MO' for Montag), not personal data."
    ),
    **{
        (model_label, "note"): (
            "The office's planning note on an article. It can name the supplier, "
            "whose erasure doesn't clear it."
        )
        for model_label in (
            "commissioning.ShareContent",
            "commissioning.DefaultShareContent",
        )
    },
    ("commissioning.Offer", "note"): (
        "About an offered article. An erasure doesn't clear it, even when the "
        "offer is for one reseller."
    ),
    **{
        (model_label, "note"): (
            "Nothing writes it: the app creates the row without a note, and no "
            "endpoint takes one."
        )
        for model_label in ("commissioning.WashAmount", "commissioning.CleanAmount")
    },
    **{
        (model_label, "note"): (
            "About the farm's produce, crates or planning; the row belongs to no "
            "person."
        )
        for model_label in (
            "commissioning.Forecast",
            "commissioning.Waste",
            "commissioning.Crate",
            "commissioning.OfferGroup",
            "commissioning.DeliveryExceptionPeriod",
            "commissioning.ExternalCodeMapping",
            "cultivation.CultivationBatch",
            "cultivation.HistoricalPlanting",
        )
    },
    **{
        (model_label, "description"): "Describes an article, a share or a storage."
        for model_label in (
            "commissioning.ShareArticle",
            "commissioning.Offer",
            "commissioning.OrderContent",
            "commissioning.DeliveryNoteContent",
            "commissioning.InvoiceResellerContent",
            "commissioning.ShareType",
            "commissioning.ShareTypeVariation",
            "commissioning.Storage",
        )
    },
    ("commissioning.ShareTypeVariation", "picture"): "A picture of the share.",
    **{
        ("commissioning.LabelTemplate", field_name): "The layout of a printed label."
        for field_name in ("description", "elements")
    },
    **{
        (model_label, field_name): (
            "Demand per station day and share size, without a person."
        )
        for model_label, field_name in (
            ("commissioning.ShareImportBatch", "file"),
            ("commissioning.ShareImportBatch", "validation_report"),
            ("commissioning.ShareImportBatch", "diff_report"),
            ("commissioning.ExternalShareDemand", "note"),
        )
    },
    **{
        ("commissioning.ConsentDocument", field_name): (
            "The published legal text, the same for everyone."
        )
        for field_name in ("body", "pdf")
    },
    # A reseller's documents.
    **{
        (model_label, field_name): (
            "Names the reseller. An erasure leaves the file; the nightly sweep "
            "deletes everyone's ten years after the end of the document's calendar "
            "year (delete_expired_files)."
        )
        for model_label, field_name in (
            ("commissioning.DeliveryNoteReseller", "file"),
            ("commissioning.InvoiceReseller", "file"),
            ("commissioning.InvoiceReseller", "xml_file"),
        )
    },
    **{
        ("commissioning.InvoiceReseller", field_name): (
            "Sealed into the finalized invoice, which has to stay as it is; an "
            "erasure doesn't clear it."
        )
        for field_name in ("recipient_snapshot", "correction_reason")
    },
    ("commissioning.OfferPdf", "file"): (
        "A commercial letter, which an erasure doesn't delete: prune_offer_pdfs "
        "does, a sent one after six calendar years, an unsent one after a week."
    ),
    **{
        (model_label, field_name): (
            "The erasure deletes the row with the login's second factor "
            "(remove_all_devices)."
        )
        for model_label, field_name in (
            ("accounts.TwoFactorDevice", "key"),
            ("accounts.RecoveryCode", "code"),
        )
    },
    ("payments.BillingRun", "sepa_xml_export"): (
        "Names and IBANs of everyone the run debited. An erasure leaves the file; "
        "the nightly sweep deletes it ten years after the end of the collection "
        "date's calendar year (delete_expired_files)."
    ),
    ("payments.BillingRun", "notes"): (
        "Nothing writes it: no endpoint takes it and no service sets it."
    ),
    ("payments.ChargeSchedule", "description"): (
        "Share size and period, built by ChargeScheduleService."
    ),
    **{
        ("notifications.EmailTemplate", field_name): (
            "The farm's template, with placeholders where a person's data goes."
        )
        for field_name in ("subject", "body_html", "body_text")
    },
    ("notifications.BackgroundJob", "progress"): "Counters.",
    ("notifications.BackgroundJob", "result"): (
        "The erasure blanks the reseller's name in it "
        "(_scrub_reseller_name_in_background_jobs)."
    ),
    **{
        ("notifications.BackgroundJob", field_name): (
            "Why a job failed. An erasure doesn't clear it; the row goes after 90 days."
        )
        for field_name in ("error", "error_details")
    },
    **{
        ("support.SupportTicket", field_name): (
            "The erasure clears it (_anonymize_support_tickets)."
        )
        for field_name in ("creator_email", "context")
    },
    ("support.SupportTicket", "creator_roles"): "Role names only.",
    **{
        (model_label, field_name): (
            "A question to the operators or its answer. It can name a person, and "
            "an erasure doesn't clear it; it goes with the ticket, 180 days after "
            "the last activity in a resolved or closed one, 365 days after it in "
            "any other."
        )
        for model_label, field_name in (
            ("support.SupportTicket", "subject"),
            ("support.SupportTicketMessage", "body"),
        )
    },
    **{
        (model_label, "email"): (
            "A vendor's address, kept until the farm deletes the vendor; no erasure "
            "reaches it."
        )
        for model_label in ("cultivation.SeedlingsVendor", "cultivation.SeedsVendor")
    },
    **{
        ("staff.Employee", field_name): (
            "Employees are outside the erasure; the staff plan holds little more "
            "than their name."
        )
        for field_name in ("first_name", "last_name")
    },
    # The public schema's own rows: the farms and the platform's operators.
    **{
        ("tenants.Tenant", field_name): "The farm's own details, texts and settings."
        for field_name in (
            "description",
            "address",
            "zip_code",
            "city",
            "country",
            "phone_number",
            "email",
            "email_for_orders",
            "auditing_association",
            "professional_association",
            "legal_notice_extra_html",
            "privacy_policy_html",
            "logo",
            "bio_logo",
            "app_icon",
            "iban",
            "uid",
            "navigation",
            "ai",
            "hr_system_api_token",
            "action_rate_limit_overrides",
        )
    },
    **{
        ("tenants.TenantSettings", field_name): "The farm's own texts and settings."
        for field_name in (
            "info_sentence_about_coop_shares",
            "info_sentence_about_trial_subscriptions",
            "left_column_footer_documents_reseller",
            "middle_column_footer_documents_reseller",
            "right_column_footer_documents_reseller",
            "order_instructions_offer_reseller",
            "used_tiers_for_offers",
        )
    },
    **{
        ("tenants.TenantSettings", f"{line}_{number}_{document}_reseller"): (
            "The farm's own text on its documents."
        )
        for line in ("entry_line", "greeting_line")
        for number in (1, 2, 3)
        for document in ("invoice", "delivery_note", "offer")
    },
    **{
        ("tenants.TenantEmailConfig", field_name): "The farm's own mail account."
        for field_name in (
            "smtp_password",
            "from_email",
            "reply_to_email",
            "accounting_email",
        )
    },
    **{
        ("super_admin.SuperAdmin", field_name): (
            "The login of one of the platform's operators, no farm's data subject."
        )
        for field_name in ("email", "first_name", "last_name")
    },
    **{
        (model_label, field_name): "The operators' own records."
        for model_label, field_name in (
            ("super_admin.SuperAdminBlacklistedToken", "reason"),
            ("super_admin.OpsChecklistItem", "description"),
            ("super_admin.OpsChecklistRun", "notes"),
        )
    },
}


def _gather_pii_field_violations() -> list[str]:
    """Return a list of human-readable violation messages — empty
    when every flagged field is either classified or ignored."""
    violations: list[str] = []
    for app_config in apps.get_app_configs():
        if not app_config.name.startswith("apps."):
            continue
        for model in app_config.get_models():
            model_label = model._meta.label  # "app.ModelName"
            classified = FIELD_CLASSIFICATION.get(model_label, {})
            for field in model._meta.get_fields():
                # Skip reverse relations and m2m through-rows: we
                # only care about concrete columns on this table.
                if not getattr(field, "concrete", False):
                    continue
                if field.many_to_many:
                    continue
                if not _needs_decision(field):
                    continue
                if field.name in classified:
                    continue
                if (model_label, field.name) in IGNORE_FIELDS:
                    continue
                violations.append(f"  - {model_label}.{field.name}")
    return violations


def test_every_flagged_field_is_classified_or_ignored():
    """Each model field that can hold personal data, by its name, its type
    or as free text, must be either in ``FIELD_CLASSIFICATION`` (so
    ``anonymize_user`` knows what to do with it) or in
    :data:`IGNORE_FIELDS` (with a one-line reason explaining why it isn't
    PII, or why an erasure leaves it).

    If this test fails on a field you just added: pick a
    ``FieldClass`` for it (PII_IMMEDIATE, PII_RETAINED, TOMBSTONE),
    add the row to ``apps/gdpr/field_classes.py`` and make sure the
    erasure handles the model — or, if it holds no personal data, add
    an entry to ``IGNORE_FIELDS`` with the reason.
    """
    violations = _gather_pii_field_violations()
    assert not violations, (
        "The following model fields can hold personal data, by their name, "
        "their type or as free text, but are neither classified in "
        "FIELD_CLASSIFICATION nor in the IGNORE_FIELDS allow-list. Add each "
        "to one or the other (see docstring of "
        "apps/gdpr/tests/test_field_classification_guard.py for guidance):\n"
        + "\n".join(violations)
    )


@pytest.mark.parametrize(
    ("model_label", "field_name"),
    [
        pytest.param("commissioning.InvoiceReseller", "recipient_snapshot", id="json"),
        pytest.param("commissioning.OfferPdf", "file", id="file"),
        pytest.param("tenants.Tenant", "logo", id="image"),
        pytest.param("gdpr.DeletionRequest", "requested_ip", id="ip-address"),
        pytest.param(
            "commissioning.DeliveryStationDay", "special_instructions", id="long-text"
        ),
        pytest.param("accounts.TwoFactorDevice", "key", id="encrypted"),
    ],
)
def test_guard_flags_a_column_by_its_type(monkeypatch, model_label, field_name):
    """A column whose type can hold anything is flagged although its name
    says nothing of a person."""
    assert not _field_looks_like_pii(field_name)
    monkeypatch.delitem(IGNORE_FIELDS, (model_label, field_name))
    assert _gather_pii_field_violations() == [f"  - {model_label}.{field_name}"]


def test_guard_flags_free_text_in_a_short_column(monkeypatch):
    """A ``note`` is flagged as a CharField too, and only by its whole name:
    ``delivery_note_number_prefix`` is no free text."""
    monkeypatch.delitem(IGNORE_FIELDS, ("commissioning.Crate", "note"))
    assert _gather_pii_field_violations() == ["  - commissioning.Crate.note"]


@pytest.mark.parametrize(
    ("model_label", "field_name"),
    [
        ("accounts.RecoveryCode", "code"),
        ("commissioning.Waste", "note"),
        ("cultivation.SeedsVendor", "email"),
        ("gdpr.DeletionLog", "description"),
        ("notifications.BackgroundJob", "error"),
        ("payments.BillingRun", "notes"),
        ("staff.Employee", "last_name"),
        ("super_admin.SuperAdmin", "email"),
        ("support.SupportTicketMessage", "body"),
        ("tenants.Tenant", "address"),
    ],
)
def test_guard_walks_every_first_party_app(monkeypatch, model_label, field_name):
    """Each app with a flagged column is walked, the public schema's too."""
    monkeypatch.delitem(IGNORE_FIELDS, (model_label, field_name))
    assert _gather_pii_field_violations() == [f"  - {model_label}.{field_name}"]


def test_ignored_fields_still_exist_on_their_model():
    """Guard against IGNORE_FIELDS drift. If a model is renamed or
    a field is dropped, the IGNORE entry becomes a lie — bin it
    rather than letting the allow-list grow stale."""
    stale: list[str] = []
    for (model_label, field_name), _reason in IGNORE_FIELDS.items():
        try:
            model = apps.get_model(model_label)
        except LookupError:
            stale.append(f"  - {model_label} (model no longer exists)")
            continue
        field_names = {f.name for f in model._meta.get_fields()}
        if field_name not in field_names:
            stale.append(f"  - {model_label}.{field_name} (field no longer exists)")
    assert not stale, (
        "IGNORE_FIELDS in apps/gdpr/tests/test_field_classification_guard.py "
        "references model fields that no longer exist. Remove the stale "
        "entries:\n" + "\n".join(stale)
    )


def test_guard_catches_date_typed_pii_when_unclassified(monkeypatch):
    """Self-check on the guard's own logic.

    A text-only walker misses ``birth_date`` because ``DateField`` isn't
    in ``PII_CAPABLE_FIELD_TYPES``; ``PII_NAMES_ANY_TYPE`` covers
    date-typed PII.

    Lock that behaviour: temporarily drop ``birth_date`` from the
    classification map; assert the walker raises a violation naming
    that exact field. Without this self-check, a future refactor
    could disable the date-aware pass and the next ``DateField``
    PII column would silently survive anonymisation.
    """
    # Strip birth_date from the live classification dict for the
    # duration of this test. monkeypatch restores it on teardown.
    cloned = dict(FIELD_CLASSIFICATION["commissioning.Member"])
    cloned.pop("birth_date", None)
    monkeypatch.setitem(FIELD_CLASSIFICATION, "commissioning.Member", cloned)

    violations = _gather_pii_field_violations()
    assert any("commissioning.Member.birth_date" in v for v in violations), (
        "Date-typed PII regression: classification guard didn't flag "
        "an unclassified ``birth_date``. Either the PII_NAMES_ANY_TYPE "
        "check in _needs_decision was removed or the walker in "
        "_gather_pii_field_violations was rewritten incorrectly."
    )


def test_classified_fields_still_exist_on_their_model():
    """Mirror of the above for FIELD_CLASSIFICATION: every (model,
    field) entry must still resolve to a real field. Otherwise the
    classification is dead code that could mask a regression (a
    field gets renamed; the OLD entry stays; the NEW name has no
    classification → silent leak)."""
    stale: list[str] = []
    for model_label, fields in FIELD_CLASSIFICATION.items():
        try:
            model = apps.get_model(model_label)
        except LookupError:
            stale.append(f"  - {model_label} (model no longer exists)")
            continue
        field_names = {f.name for f in model._meta.get_fields()}
        for field_name in fields:
            if field_name not in field_names:
                stale.append(f"  - {model_label}.{field_name} (field no longer exists)")
    assert not stale, (
        "FIELD_CLASSIFICATION in apps/gdpr/field_classes.py references "
        "fields that no longer exist on their model. Remove the stale "
        "entries (or rename them to match the new field name):\n" + "\n".join(stale)
    )
