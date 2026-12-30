"""Field-level retention classification for GDPR anonymization.

Single source of truth for "what happens to this field when its data
subject requests deletion." The pipeline in :mod:`apps.gdpr.services`
iterates over this dict — adding a new PII field anywhere in the
codebase requires adding an entry here, enforced by the guard test
``apps/gdpr/tests/test_field_classification_guard.py``.

Why a dict per model instead of hardcoded ``setattr`` calls:

- Auditor / DPO can read this file and see in one place exactly
  which fields hold PII and what happens to them on anonymization.
- The guard test catches "PII field added but nobody classified it"
  at PR time, before the bug reaches prod.
- A future retention cron can read the ``PII_RETAINED`` rows to know
  what to scrub when the statutory window expires.

Replacement value semantics
---------------------------
Each entry is ``(FieldClass, replacement)`` where ``replacement`` is
either a static value or a callable ``(instance) -> Any``. Callables
are useful for per-instance placeholders that need the row's pk
(``f"deleted_{instance.pk}@deleted.invalid"`` style).
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any

from django.conf import settings


class FieldClass(StrEnum):
    """How a field gets handled during anonymization."""

    #: Pure PII with no statutory retention. Scrubbed immediately on
    #: anonymization. Replacement is typically ``None`` (nullable
    #: columns) or ``""`` (CharField with ``null=False``).
    PII_IMMEDIATE = "pii_immediate"

    #: PII covered by a statutory retention obligation (HGB §257,
    #: UStG §14b, etc.). **Left alone at anonymization time**; a
    #: future retention cron will scrub the field once the obligation
    #: window has expired. Documented here so the cron knows what
    #: to scrub when the day comes.
    PII_RETAINED = "pii_retained"

    #: Name / id-like field that gets a deterministic placeholder
    #: ("Gelöscht") so existing FK references still render readably
    #: in admin / reports without revealing the original PII.
    TOMBSTONE = "tombstone"

    #: Not PII. Listed in the dict only to make the entry exhaustive
    #: (so the guard test can confirm "this field WAS considered and
    #: classified"). Most non-PII fields just don't appear in the dict
    #: at all — this status is for fields whose NAME suggests PII but
    #: which are actually operational (e.g. a ``status`` flag that
    #: happens to be on the same model).
    OPERATIONAL = "operational"


# Type alias: replacement can be a literal value OR a unary callable
# that receives the instance and returns the value.
Replacement = Any | Callable[[Any], Any]


FIELD_CLASSIFICATION: dict[str, dict[str, tuple[FieldClass, Replacement]]] = {
    # ----------------------------------------------------------------
    # accounts.JasminUser — the auth identity, may be linked to a
    # Member, a Reseller, both, or neither (staff-only).
    # ----------------------------------------------------------------
    settings.AUTH_USER_MODEL: {
        "first_name": (FieldClass.TOMBSTONE, "Gelöscht"),
        "last_name": (FieldClass.TOMBSTONE, "Gelöscht"),
        "email": (
            FieldClass.PII_IMMEDIATE,
            lambda i: f"deleted_{i.pk}@deleted.invalid",
        ),
        "username": (FieldClass.PII_IMMEDIATE, lambda i: f"deleted_{i.pk}"),
        "last_login_ip": (FieldClass.PII_IMMEDIATE, None),
        "avatar": (FieldClass.PII_IMMEDIATE, None),
        # Not PII, but it must not outlive the erasure: a scrubbed row that
        # still carries ``["office"]`` is a standing privilege grant belonging
        # to someone who asked to be forgotten, and every permission class
        # reads this list straight off the row. Classified PII_IMMEDIATE
        # because that is one of only two classes the anonymiser actually
        # writes — OPERATIONAL would record the field as considered and leave
        # the value exactly where it is.
        "roles": (FieldClass.PII_IMMEDIATE, lambda _instance: []),
    },
    # ----------------------------------------------------------------
    # commissioning.Member — co-op member record. ``address`` /
    # ``zip_code`` / ``city`` / ``country`` are arguably PII_RETAINED
    # (10y HGB if the member is on invoices), but the pre-flight
    # retention check already refuses anonymization while
    # invoices are open. By the time we reach the scrub, the member
    # has fully exited; address can go.
    # ----------------------------------------------------------------
    "commissioning.Member": {
        "first_name": (FieldClass.TOMBSTONE, "Gelöscht"),
        "last_name": (FieldClass.TOMBSTONE, "Gelöscht"),
        "company_name": (FieldClass.PII_IMMEDIATE, None),
        "email": (FieldClass.PII_IMMEDIATE, None),
        "email_2": (FieldClass.PII_IMMEDIATE, None),
        "email_3": (FieldClass.PII_IMMEDIATE, None),
        "pickup_name": (FieldClass.PII_IMMEDIATE, None),
        "address": (FieldClass.PII_IMMEDIATE, None),
        "zip_code": (FieldClass.PII_IMMEDIATE, None),
        "city": (FieldClass.PII_IMMEDIATE, None),
        "country": (FieldClass.PII_IMMEDIATE, None),
        "account_owner": (FieldClass.PII_IMMEDIATE, None),
        "iban": (FieldClass.PII_IMMEDIATE, ""),
        "note": (FieldClass.PII_IMMEDIATE, None),
        # Free-text "why" of a cancellation — routinely holds personal data
        # (health reasons, complaints, "moved to <address>"). Scrubbed on
        # erasure like ``note``.
        "cancellation_reason": (FieldClass.PII_IMMEDIATE, None),
        # Free-text "why" of a declined application — same exposure.
        "admin_rejection_reason": (FieldClass.PII_IMMEDIATE, None),
        "birth_date": (FieldClass.PII_IMMEDIATE, None),
    },
    "commissioning.Subscription": {
        # Free-text reasons — same PII exposure as the member's own; applied
        # via ``_anonymize_member``.
        "cancellation_reason": (FieldClass.PII_IMMEDIATE, None),
        "admin_rejection_reason": (FieldClass.PII_IMMEDIATE, None),
    },
    "commissioning.CoopShare": {
        # Free text — same PII exposure as ``Subscription``; scrubbed via
        # ``_anonymize_member``'s related-row pass.
        "cancellation_reason": (FieldClass.PII_IMMEDIATE, None),
        "admin_rejection_reason": (FieldClass.PII_IMMEDIATE, None),
        "note": (FieldClass.PII_IMMEDIATE, None),
    },
    "commissioning.CoopShareTransfer": {
        # Free text on a transfer between two members; the notes of the coop share
        # rows the transfer created on both sides carry the same kind of text and
        # are scrubbed with it.
        "note": (FieldClass.PII_IMMEDIATE, None),
    },
    "commissioning.ShareDelivery": {
        # The office's free text on one delivery ("ill, the neighbour collects");
        # scrubbed via ``_anonymize_member`` for the member's subscriptions.
        "note": (FieldClass.PII_IMMEDIATE, None),
    },
    "commissioning.MemberLoan": {
        # Free-text reasons (also echoed into the SAR bundle).
        "cancelled_reason": (FieldClass.PII_IMMEDIATE, None),
        "admin_rejection_reason": (FieldClass.PII_IMMEDIATE, None),
    },
    # ----------------------------------------------------------------
    # payments.BillingProfile — SEPA mandate. The encrypted fields
    # are at-rest-encrypted, but encryption at rest doesn't help if
    # the Python value is read into a plain string (e.g. an auditlog
    # diff column). Scrub on Python-side too.
    # ----------------------------------------------------------------
    "payments.BillingProfile": {
        "iban": (FieldClass.PII_IMMEDIATE, ""),
        "account_holder": (FieldClass.PII_IMMEDIATE, ""),
        "sepa_mandate_reference": (FieldClass.PII_IMMEDIATE, None),
        "sepa_mandate_signed_at": (FieldClass.PII_IMMEDIATE, None),
        "sepa_mandate_first_use_at": (FieldClass.PII_IMMEDIATE, None),
        "notes": (FieldClass.PII_IMMEDIATE, ""),
    },
    # ----------------------------------------------------------------
    # commissioning.Reseller — B2B customer record. The
    # ``invoice_*`` fields are display strings on rendered invoice
    # PDFs; replacing them with NULL on the live row is fine because
    # the rendered PDFs are immutable snapshots (we never re-render
    # an issued invoice).
    # ----------------------------------------------------------------
    "commissioning.Reseller": {
        "name_for_member_pages": (FieldClass.TOMBSTONE, "Gelöscht"),
        "invoice_name": (FieldClass.PII_IMMEDIATE, None),
        "invoice_name2": (FieldClass.PII_IMMEDIATE, None),
        "invoice_address": (FieldClass.PII_IMMEDIATE, None),
        "invoice_plz": (FieldClass.PII_IMMEDIATE, None),
        "invoice_city": (FieldClass.PII_IMMEDIATE, None),
        "invoice_email": (FieldClass.PII_IMMEDIATE, None),
        # Looks the business up by name in the public organic registers.
        "organic_control_number": (FieldClass.PII_IMMEDIATE, None),
        "note": (FieldClass.PII_IMMEDIATE, None),
    },
    # ----------------------------------------------------------------
    # The reseller's documents — the free text the customer wrote on the
    # order page and the office on the documents, with the copies of an
    # order line's note on the planned, additional and documented amounts of
    # its slot and their stock movements — and the notes on the purchases
    # from the reseller. Cleared by ``clear_reseller_document_notes``; the
    # amounts and prices stay. An invoice's ``correction_reason`` is sealed
    # into its hash and stays with it. A copy is found by its text, which has
    # to equal the note its order line has now: a reworded copy stays, and so
    # does one whose order line was deleted.
    # ----------------------------------------------------------------
    **{
        model_label: {"note": (FieldClass.PII_IMMEDIATE, None)}
        for model_label in (
            "commissioning.Order",
            "commissioning.OrderContent",
            "commissioning.CrateOrderContent",
            "commissioning.TheoreticalHarvest",
            "commissioning.TheoreticalPurchase",
            "commissioning.TheoreticalWashAmount",
            "commissioning.TheoreticalCleanAmount",
            "commissioning.AdditionalTheoreticalHarvest",
            "commissioning.AdditionalTheoreticalPurchase",
            "commissioning.AdditionalTheoreticalWashAmount",
            "commissioning.AdditionalTheoreticalCleanAmount",
            "commissioning.Harvest",
            "commissioning.Purchase",
            "commissioning.MovementShareArticle",
            "commissioning.DeliveryNoteContent",
            "commissioning.CrateDeliveryNoteContent",
            "commissioning.InvoiceReseller",
            "commissioning.InvoiceResellerContent",
            "commissioning.CrateContentInvoiceReseller",
        )
    },
    # ----------------------------------------------------------------
    # commissioning.ContactEntity — a delivery station can run on a
    # reseller's contact. The row is then kept for the station and only
    # ``order_email`` goes; the check lives in
    # ``GDPRService.contact_kept_for_station``.
    #
    # ``address`` / ``zip_code`` / ``city`` are NOT NULL on the
    # model — delivery routing breaks without them — so they get
    # TOMBSTONE placeholders instead of NULL.
    # ----------------------------------------------------------------
    "commissioning.ContactEntity": {
        "company_name": (FieldClass.TOMBSTONE, "Gelöscht"),
        "first_name": (FieldClass.PII_IMMEDIATE, None),
        "last_name": (FieldClass.PII_IMMEDIATE, None),
        "acronym": (FieldClass.PII_IMMEDIATE, None),
        "email": (FieldClass.PII_IMMEDIATE, None),
        "email_2": (FieldClass.PII_IMMEDIATE, None),
        "email_3": (FieldClass.PII_IMMEDIATE, None),
        "order_email": (FieldClass.PII_IMMEDIATE, None),
        "phone": (FieldClass.PII_IMMEDIATE, None),
        "phone_2": (FieldClass.PII_IMMEDIATE, None),
        "phone_3": (FieldClass.PII_IMMEDIATE, None),
        "uid": (FieldClass.PII_IMMEDIATE, None),
        "iban": (FieldClass.PII_IMMEDIATE, ""),
        "coords_lon": (FieldClass.PII_IMMEDIATE, None),
        "coords_lat": (FieldClass.PII_IMMEDIATE, None),
        "address": (FieldClass.TOMBSTONE, "Gelöscht"),
        "zip_code": (FieldClass.TOMBSTONE, "00000"),
        "city": (FieldClass.TOMBSTONE, "Gelöscht"),
        "country": (FieldClass.PII_IMMEDIATE, None),
    },
    # ----------------------------------------------------------------
    # commissioning.UserInvitation — historic invitations. The
    # token + status + timestamps stay so the audit trail
    # "an invite was sent on <date>" remains, but the recipient
    # email is anonymized.
    # ----------------------------------------------------------------
    "commissioning.UserInvitation": {
        "email": (
            FieldClass.PII_IMMEDIATE,
            lambda i: f"deleted_{i.user_id}@deleted.invalid",
        ),
    },
    # ----------------------------------------------------------------
    # notifications.EmailLog — every email ever sent to the subject.
    # Recipient is the search key + the PII. ``subject`` is rendered
    # free text from tenant-editable templates — it can carry the
    # person's name ("Rechnung Mai für Anna Müller") and we can't
    # police what tenants put there, so it gets tombstoned; the
    # ``template`` + ``purpose`` columns keep the operational signal
    # ("which kind of email was this"). ``error`` text can echo the
    # recipient address back, so it goes too.
    # ----------------------------------------------------------------
    "notifications.EmailLog": {
        "recipient": (FieldClass.PII_IMMEDIATE, "deleted@deleted.invalid"),
        "subject": (FieldClass.TOMBSTONE, "Gelöscht"),
        "error": (FieldClass.PII_IMMEDIATE, ""),
    },
    # ----------------------------------------------------------------
    # commissioning.ConsentRecord — one row per consent act with a
    # forensic IP + user-agent capture. The row STAYS (legal audit trail of
    # "consent given on <date> for <document>" survives), but the
    # IP + UA are PII linked to the member and get scrubbed, and so does the
    # free-text reason of a withdrawal, whose date is proof enough.
    # ----------------------------------------------------------------
    "commissioning.ConsentRecord": {
        "ip_address": (FieldClass.PII_IMMEDIATE, None),
        "user_agent": (FieldClass.PII_IMMEDIATE, ""),
        "revoked_reason": (FieldClass.PII_IMMEDIATE, ""),
    },
}


def get_classification(model_label: str) -> dict[str, tuple[FieldClass, Replacement]]:
    """Return the field-classification dict for a model (by
    ``Model._meta.label``), or an empty dict if not classified."""
    return FIELD_CLASSIFICATION.get(model_label, {})


def resolve_replacement(replacement: Replacement, instance: Any) -> Any:
    """Evaluate the replacement value for a given instance.

    Static values pass through unchanged; callables are invoked with
    the instance so they can build per-row placeholders
    (``f"deleted_{instance.pk}@deleted.invalid"`` etc.).
    """
    if callable(replacement):
        return replacement(instance)
    return replacement
