"""Support-app operations (function-only, no Service class → plain name)."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from apps.shared.retention import SUPPORT_TICKET_RETENTION_DAYS

log = logging.getLogger("tasks")


def prune_orphan_support_tickets() -> int:
    """Delete tickets whose tenant no longer exists.

    ``SupportTicket`` lives in the public schema with no FK to ``Tenant`` (see
    the model docstring), so a torn-down tenant (``auto_drop_schema``) leaves
    orphan rows with no cascade. This reaps them (messages cascade via the
    intra-app FK). Returns the number of tickets removed.
    """
    from apps.shared.tenants.models import Tenant

    from .models import SupportTicket

    live = set(Tenant.objects.values_list("schema_name", flat=True))
    # Guard the empty-``__in`` footgun: ``exclude(tenant_schema__in=set())``
    # matches EVERY row, which in a nightly unattended delete would wipe the
    # table. An empty tenant set means something is wrong, not "all orphaned".
    if not live:
        log.warning("support_ticket.prune_orphans.skipped no live tenants found")
        return 0
    orphans = SupportTicket.objects.exclude(tenant_schema__in=live)
    # ``delete()``'s total also counts the cascaded messages; report tickets.
    _, deleted_per_model = orphans.delete()
    deleted = deleted_per_model.get(SupportTicket._meta.label, 0)
    log.info("support_ticket.prune_orphans.done deleted=%s", deleted)
    return deleted


def prune_old_support_tickets() -> int:
    """Delete resolved and closed tickets past their retention window.

    The window counts from the last activity, as a reply doesn't reopen a
    ticket. An open ticket is kept. Returns the number of tickets removed.
    """
    from .models import SupportTicket, TicketStatus

    cutoff = timezone.now() - timedelta(days=SUPPORT_TICKET_RETENTION_DAYS)
    _, deleted_per_model = SupportTicket.objects.filter(
        status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED],
        updated_at__lt=cutoff,
    ).delete()
    deleted = deleted_per_model.get(SupportTicket._meta.label, 0)
    log.info("support_ticket.prune_old.done deleted=%s", deleted)
    return deleted
