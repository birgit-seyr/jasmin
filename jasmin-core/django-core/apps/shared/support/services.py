"""Support-app operations (function-only, no Service class → plain name)."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.shared.retention import (
    SUPPORT_TICKET_RETENTION_DAYS,
    UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS,
)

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
    """Delete the tickets past their retention window: a resolved or closed one
    after the shorter window, any other after the longer.

    Both count from the last activity, a message or a change of status, as the
    operator's reply leaves a finished ticket finished. Returns the number of
    tickets removed.
    """
    from .models import SupportTicket, TicketStatus

    now = timezone.now()
    finished_before = now - timedelta(days=SUPPORT_TICKET_RETENTION_DAYS)
    any_before = now - timedelta(days=UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS)
    _, deleted_per_model = SupportTicket.objects.filter(
        Q(
            status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED],
            updated_at__lt=finished_before,
        )
        | Q(updated_at__lt=any_before)
    ).delete()
    deleted = deleted_per_model.get(SupportTicket._meta.label, 0)
    log.info("support_ticket.prune_old.done deleted=%s", deleted)
    return deleted
