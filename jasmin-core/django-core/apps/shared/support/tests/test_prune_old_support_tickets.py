"""``prune_old_support_tickets``: a ticket goes, with its messages, once nothing
has happened in it for its retention window, which is shorter for a resolved or
closed ticket than for any other.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from django_tenants.utils import schema_context

from apps.shared.retention import (
    SUPPORT_TICKET_RETENTION_DAYS,
    UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS,
)
from apps.shared.support.models import (
    AuthorKind,
    SupportTicket,
    SupportTicketMessage,
    TicketStatus,
)
from apps.shared.support.services import prune_old_support_tickets


def _ticket(status: str, days_since_activity: int) -> SupportTicket:
    ticket = SupportTicket.objects.create(
        tenant_schema="some_farm",
        subject="Printer",
        creator_id="C1",
        status=status,
        resolved_at=timezone.now() - timedelta(days=SUPPORT_TICKET_RETENTION_DAYS * 2),
    )
    SupportTicketMessage.objects.create(
        ticket=ticket, author_kind=AuthorKind.STAFF, body="It jams."
    )
    # ``update()`` because saving stamps ``updated_at`` with now.
    SupportTicket.objects.filter(pk=ticket.pk).update(
        updated_at=timezone.now() - timedelta(days=days_since_activity)
    )
    return ticket


@pytest.mark.django_db
class TestPruneOldSupportTickets:
    @pytest.mark.parametrize("status", [TicketStatus.RESOLVED, TicketStatus.CLOSED])
    def test_deletes_a_finished_ticket_after_the_window(self, tenant, status):
        with schema_context("public"):
            old = _ticket(status, SUPPORT_TICKET_RETENTION_DAYS + 1)

            assert prune_old_support_tickets() == 1

            assert not SupportTicket.objects.filter(pk=old.pk).exists()
            assert not SupportTicketMessage.objects.filter(ticket_id=old.pk).exists()

    def test_keeps_a_finished_ticket_with_a_recent_reply(self, tenant):
        with schema_context("public"):
            replied = _ticket(TicketStatus.CLOSED, SUPPORT_TICKET_RETENTION_DAYS - 1)

            assert prune_old_support_tickets() == 0

            assert SupportTicket.objects.filter(pk=replied.pk).exists()

    @pytest.mark.parametrize("status", [TicketStatus.OPEN, TicketStatus.IN_PROGRESS])
    def test_deletes_an_unfinished_ticket_after_a_year(self, tenant, status):
        with schema_context("public"):
            forgotten = _ticket(status, UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS + 1)

            assert prune_old_support_tickets() == 1

            assert not SupportTicket.objects.filter(pk=forgotten.pk).exists()
            assert not SupportTicketMessage.objects.filter(
                ticket_id=forgotten.pk
            ).exists()

    @pytest.mark.parametrize("status", [TicketStatus.OPEN, TicketStatus.IN_PROGRESS])
    def test_keeps_an_unfinished_ticket_within_the_year(self, tenant, status):
        with schema_context("public"):
            waiting = _ticket(status, UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS - 1)

            assert prune_old_support_tickets() == 0

            assert SupportTicket.objects.filter(pk=waiting.pk).exists()
