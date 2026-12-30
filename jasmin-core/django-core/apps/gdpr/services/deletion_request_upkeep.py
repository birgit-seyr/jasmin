"""Nightly upkeep of the deletion requests of the current schema."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from dateutil.relativedelta import relativedelta
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.gdpr.models import DeletionRequest, DeletionRequestState
from apps.shared.ops_alerts import alert_operator
from apps.shared.retention import (
    DELETION_REQUEST_IP_RETENTION_DAYS,
    DELETION_REQUEST_RETENTION_YEARS,
)

log = logging.getLogger("gdpr")

# A request this old leaves the office about one week of its month.
WAITING_REQUEST_ALERT_AGE = timedelta(weeks=3)


def alert_on_waiting_deletion_requests(tenant) -> int:
    """Email the operator the requests that have waited three weeks or longer
    for the office's decision, at most once a day per tenant. Returns their
    number.

    Only ``pending_admin`` waits on the office: an unconfirmed request expires
    by itself and an approval executes at once. The mail names request ids and
    dates, never the person.
    """
    waiting = list(
        DeletionRequest.objects.filter(
            state=DeletionRequestState.PENDING_ADMIN,
            requested_at__lte=timezone.now() - WAITING_REQUEST_ALERT_AGE,
        ).order_by("requested_at")
    )
    if not waiting:
        return 0
    today = timezone.localdate()
    lines = []
    for deletion_request in waiting:
        due_on = deletion_request.due_on
        overdue = due_on < today
        log.warning(
            "gdpr.deletion_request_waiting request_id=%s tenant=%s due_on=%s "
            "overdue=%s",
            deletion_request.pk,
            tenant.schema_name,
            due_on.isoformat(),
            overdue,
        )
        made_on = timezone.localtime(deletion_request.requested_at).date()
        overdue_mark = " (OVERDUE)" if overdue else ""
        lines.append(
            f"- request {deletion_request.pk}, made on {made_on.isoformat()}, "
            f"answer due by {due_on.isoformat()}{overdue_mark}"
        )
    listing = "\n".join(lines)
    alert_operator(
        f"{tenant.name}: {len(waiting)} deletion request(s) waiting for the office",
        f"Tenant '{tenant.name}' (schema {tenant.schema_name}) has deletion "
        "requests the office has not decided for three weeks or longer. "
        "Art. 12(3) GDPR gives one month from the request to approve or "
        f"reject it:\n{listing}\nThe office decides them on its "
        "data-protection page (/members/data-protection).",
        throttle_key=f"gdpr.deletion_request_waiting:{tenant.schema_name}",
        throttle_seconds=20 * 3600,
    )
    return len(waiting)


def _ended_without_erasure(cutoff: datetime) -> QuerySet[DeletionRequest]:
    """The requests that ended without an erasure on or before ``cutoff``.

    An unconfirmed request ends when its link expires. Its state turns to
    ``expired`` only if someone opens the link after that, so a row still
    ``pending_email`` counts as well. Requests waiting for the office and
    executed ones are never among them.
    """
    return DeletionRequest.objects.filter(
        Q(state=DeletionRequestState.REJECTED, admin_confirmed_at__lte=cutoff)
        | Q(state=DeletionRequestState.CANCELLED, superseded_at__lte=cutoff)
        | Q(
            state__in=(
                DeletionRequestState.EXPIRED,
                DeletionRequestState.PENDING_EMAIL,
            ),
            token_expires_at__lte=cutoff,
        )
    )


def prune_deletion_requests() -> tuple[int, int]:
    """Delete the requests that ended without an erasure once they are past
    their retention, and empty the IP addresses of the younger ones past theirs.
    Returns how many were deleted and how many were emptied."""
    now = timezone.now()
    deleted, _ = _ended_without_erasure(
        now - relativedelta(years=DELETION_REQUEST_RETENTION_YEARS)
    ).delete()
    emptied = (
        _ended_without_erasure(now - timedelta(days=DELETION_REQUEST_IP_RETENTION_DAYS))
        .filter(Q(requested_ip__isnull=False) | Q(email_confirmed_ip__isnull=False))
        .update(requested_ip=None, email_confirmed_ip=None)
    )
    if deleted or emptied:
        log.info(
            "gdpr.deletion_requests_pruned deleted=%s ips_emptied=%s",
            deleted,
            emptied,
        )
    return deleted, emptied
