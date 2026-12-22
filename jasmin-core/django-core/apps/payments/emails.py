"""The email that confirms a SEPA mandate to the member."""

from __future__ import annotations

import logging

from apps.commissioning.services.member_email import schedule_member_email
from apps.shared.display_formats import DisplayFormats
from apps.shared.pii_masking import mask_iban
from apps.shared.tenant_urls import tenant_name
from core.tenant_db import connection

from .models import BillingProfile

logger = logging.getLogger(__name__)


def usable_mandate(profile: BillingProfile) -> tuple[str, str | None] | None:
    """What identifies the mandate the member is debited under: the account and
    the reference. ``None`` while nothing can be collected."""
    if not profile.is_sepa_ready:
        return None
    return profile.iban, profile.sepa_mandate_reference


def send_sepa_mandate_email(profile: BillingProfile) -> None:
    """Confirm the profile's mandate to the member. Sent on commit; nothing for
    a member without an email address or a mandate that can't be collected."""
    member = profile.member
    if not member.email or usable_mandate(profile) is None:
        return
    schedule_member_email(
        member,
        slug="payments.sepa_mandate_confirmed",
        context={
            "tenant_name": tenant_name(),
            "member": {"first_name": member.first_name or ""},
            "mandate_reference": profile.sepa_mandate_reference,
            "creditor_id": connection.tenant.sepa_creditor_id.strip(),
            "iban_masked": mask_iban(profile.iban),
            "signed_at": DisplayFormats.current().format_date(
                profile.sepa_mandate_signed_at
            ),
        },
        logger=logger,
        log_error_event="sepa_mandate.email_failed",
        log_not_sent_event="sepa_mandate.email_not_sent",
    )
