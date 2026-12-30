"""Signal handlers for security/audit events on the accounts app."""

from __future__ import annotations

import logging

from axes.signals import user_locked_out
from django.dispatch import receiver

from apps.shared.ops_alerts import alert_operator
from apps.shared.request_utils import client_ip
from core.tenant_db import connection

logger = logging.getLogger("axes")


@receiver(user_locked_out)
def on_user_locked_out(sender, request, username=None, ip_address=None, **kwargs):
    ip = ip_address or client_ip(request)
    schema = connection.schema_name
    logger.warning(
        "account.locked tenant=%s user=%s ip=%s", schema, username or "-", ip
    )
    # The mail passes through a mail provider, so it names nobody; the log line
    # holds the login and the address.
    alert_operator(
        "Account locked after failed logins",
        f"django-axes locked a login of tenant '{schema}' after repeated failed "
        "sign-ins. The security log names the login and the address: "
        "account.locked. Further lockouts within the hour are only logged.",
        throttle_key="account.locked",
        throttle_seconds=3600,
    )
