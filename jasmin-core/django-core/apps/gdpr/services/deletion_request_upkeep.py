"""Nightly upkeep of the deletion requests of the current schema."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from apps.gdpr.models import DeletionRequest, DeletionRequestState
from apps.shared.ops_alerts import alert_operator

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
