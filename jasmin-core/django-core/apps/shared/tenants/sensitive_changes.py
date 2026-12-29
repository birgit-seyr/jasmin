"""The trail of a change to a tenant's bank details or mail server.

Both live in the public schema, out of django-auditlog's reach, and both decide
where money or mail goes: a changed IBAN is printed on the next invoices, and
whoever runs the SMTP server reads every password-reset link. A stolen admin
session can make either change, so each one is written to the security log with
the old and the new value and sent to the platform operator, whose mailbox
outlives the container log. A value that names an account is masked; a secret
or a login name is only reported as changed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from rest_framework.request import Request

from apps.shared.ops_alerts import alert_operator
from apps.shared.pii_masking import mask_account_holder, mask_iban
from apps.shared.request_utils import auth_user, client_ip, request_tenant

# The "authz" logger routes to the security log, which takes WARNING and above.
_security_log = logging.getLogger("authz")

BANK_FIELDS = ("iban", "sepa_creditor_id", "sepa_creditor_name", "sepa_creditor_bic")


def _masked_bank_value(field: str, value: object) -> str:
    """Enough of a bank field to recognise the account or creditor, never the
    whole value. A BIC names a bank, not an account, and stays as it is."""
    text = str(value or "")
    if field == "sepa_creditor_bic":
        masked = text
    elif field == "sepa_creditor_name":
        masked = mask_account_holder(text)
    else:
        masked = mask_iban(text)
    return masked or "-"


def bank_changes(
    tenant: Any, validated_data: Mapping[str, Any], changed_fields: Iterable[str]
) -> dict[str, str]:
    """``field -> "old->new"``, masked, for the bank fields among
    ``changed_fields``. Call it before the save: it reads the old values off
    ``tenant``."""
    return {
        field: "->".join(
            _masked_bank_value(field, value)
            for value in (getattr(tenant, field, ""), validated_data[field])
        )
        for field in changed_fields
        if field in BANK_FIELDS
    }


def mail_server_changes(
    config: Any, validated_data: Mapping[str, Any], changed_fields: Iterable[str]
) -> dict[str, str]:
    """The SMTP host old and new; a changed user name or password only as
    such. Call it before the save: it reads the old host off ``config``."""
    changes: dict[str, str] = {}
    for field in changed_fields:
        if field == "smtp_host":
            old, new = config.smtp_host or "-", validated_data[field] or "-"
            changes[field] = f"{old}->{new}"
        elif field in ("smtp_username", "smtp_password"):
            changes[field] = "changed"
    return changes


def _on_one_line(text: str) -> str:
    """``text`` with every control character replaced. A stored value is free
    text (an SMTP host is saved as typed), and a line break in it would start a
    line of its own in the log and in the mail: a forged second entry."""
    return "".join(character if character.isprintable() else "?" for character in text)


def report_sensitive_change(
    request: Request, *, event: str, subject: str, changes: Mapping[str, str]
) -> None:
    """Write ``changes`` to the security log and mail them to the operator,
    with the request's admin and tenant. Nothing happens for an empty mapping.
    The mail leaves out the client's address: it is in the log line."""
    if not changes:
        return
    actor_id = auth_user(request).id
    schema_name = request_tenant(request).schema_name
    described = sorted(
        f"{field}:{_on_one_line(change)}" for field, change in changes.items()
    )
    _security_log.warning(
        "%s actor=%s tenant=%s ip=%s changes=%s",
        event,
        actor_id,
        schema_name,
        client_ip(request),
        "; ".join(described),
    )
    message = "\n".join(
        [
            f"An admin of the tenant {schema_name} (user id {actor_id}) changed:",
            "",
            *(f"  {line}" for line in described),
            "",
            f"The security log has the line '{event}' with the address it came "
            "from. If the farm didn't mean to make this change, its admin login "
            "is in someone else's hands.",
        ]
    )
    alert_operator(f"{subject}: {schema_name}", message)
