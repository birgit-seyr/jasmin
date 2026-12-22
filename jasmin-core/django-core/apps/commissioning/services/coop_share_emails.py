"""The emails a member gets about their coop shares: one when the office confirms
further shares, one when it records their payback."""

from __future__ import annotations

import logging

from apps.shared.display_formats import DisplayFormats
from apps.shared.tenant_urls import tenant_name

from ..models import CoopShare
from .member_email import schedule_member_email

logger = logging.getLogger(__name__)


def _schedule(coop_share: CoopShare, *, event: str, details: dict[str, str]) -> None:
    member = coop_share.member
    # A row that takes shares away, from a transfer, is neither confirmed to the
    # member nor paid back.
    if not member.email or coop_share.amount_of_coop_shares <= 0:
        return
    schedule_member_email(
        member,
        slug=f"commissioning.{event}",
        context={
            "tenant_name": tenant_name(),
            "member": {"first_name": member.first_name or ""},
            # A whole number, stored with two decimals.
            "amount_of_coop_shares": f"{coop_share.amount_of_coop_shares.normalize():f}",
            **details,
        },
        logger=logger,
        log_error_event=f"{event}.email_failed",
        log_not_sent_event=f"{event}.email_not_sent",
    )


def send_coop_shares_confirmed_email(coop_share: CoopShare) -> None:
    """Confirm further coop shares to a member. Sent on commit."""
    total = coop_share.amount_of_coop_shares * coop_share.value_one_coop_share
    _schedule(
        coop_share,
        event="coop_shares_confirmed",
        details={"total_value": DisplayFormats.current().format_money(total)},
    )


def send_coop_shares_repaid_email(coop_share: CoopShare) -> None:
    """Tell a former holder that their coop shares were paid back. Sent on
    commit."""
    _schedule(
        coop_share,
        event="coop_shares_repaid",
        details={
            "paid_back_date": DisplayFormats.current().format_date(
                coop_share.paid_back_date
            )
        },
    )
