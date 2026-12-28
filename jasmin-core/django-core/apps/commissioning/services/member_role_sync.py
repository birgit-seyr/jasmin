"""Explicit Member ↔ JasminUser.roles synchronisation.

No ``post_save`` / ``pre_delete`` signal handlers — project convention is
explicit service calls over signals. Called from ``Member.save()`` and
``Member.delete()``, the single funnel every instance-level
create/update/delete path goes through.

Queryset bulk operations (``Member.objects.filter(...).delete()`` /
``.update(user=...)``) bypass model methods entirely — unlike a ``pre_delete``
signal, which also fires on queryset deletes. The only
such call site is the demo-seed ``_clean`` command
(``seed_user_status_demo``), where the skipped role retraction is moot
because it deletes the linked JasminUser rows immediately afterwards.
Any new queryset bulk call site must call these functions itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from apps.authz.roles import Role

if TYPE_CHECKING:
    from apps.accounts.models import JasminUser


def ensure_member_role(user: JasminUser) -> None:
    """Grant ``Role.MEMBER`` to the user linked to a Member row."""
    roles = list(user.roles or [])
    if Role.MEMBER in roles:
        return
    roles.append(Role.MEMBER)
    user.roles = roles
    user.save(update_fields=["roles", "updated_at"])


def retract_member_role(user: JasminUser) -> None:
    """Remove ``Role.MEMBER`` after the linked Member row is deleted.

    A user left with no roles AND no reseller link has nothing left to do on
    the platform. Their open invitations are cancelled, so a mailed link no
    longer activates the login. One that was never active and never signed in
    is deleted, which frees its address for a new application; any other is
    deactivated, so they cannot log in until an admin re-grants a role.
    """
    roles = [role for role in (user.roles or []) if role != Role.MEMBER]
    if roles == (user.roles or []):
        return
    user.roles = roles
    update_fields = ["roles", "updated_at"]
    if roles or getattr(user, "linked_reseller", None):
        user.save(update_fields=update_fields)
        return

    from apps.shared.invitations import cancel_invitation

    with transaction.atomic():
        # The login before its invitations, the order accepting one locks them
        # in, and read as committed: an invitation may just have been accepted.
        stored = type(user).objects.select_for_update().get(pk=user.pk)
        cancel_invitation(user=user)
        # A login from before activations were stamped can be active without
        # a stamp, so the status counts too.
        if (
            stored.last_login is None
            and stored.activated_at is None
            and stored.account_status != "active"
        ):
            user.delete()
            return
        user.account_status = "inactive"
        user.save(update_fields=[*update_fields, "account_status"])
