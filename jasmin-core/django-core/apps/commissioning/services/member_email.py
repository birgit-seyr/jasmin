"""SSOT for scheduling member-lifecycle emails after commit.

Every commissioning "member state changed → email the member" flow
(welcome / approval / rejection / cancellation / trial-conversion)
shares the same plumbing: the recipient is ``member.email``, the
related object is the member, the log reference is ``member=<id>``, and
the mail renders in the member's stored language when known.
Only the template ``slug``, the context, and the per-site log-event
names differ.

:func:`schedule_member_email` centralises that plumbing and delegates
the transaction-aware dispatch (fire on ``transaction.on_commit``
so a rolled-back state change never emails the member) to
:func:`apps.shared.deferred_email.schedule_deferred_email`.

Every email scheduled here is sent with ``EmailCategory.MEMBER_LIFECYCLE``, so
onboarding mode suppresses it, also for ``accounts.welcome_user``, a slug login
flows share.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from django.db.models import Q

from apps.shared.deferred_email import schedule_deferred_email
from apps.shared.tenants.onboarding_emails import EmailCategory

if TYPE_CHECKING:
    from ..models import Member


def schedule_member_email(
    member: Member,
    *,
    slug: str,
    context: dict[str, Any],
    logger: logging.Logger,
    log_error_event: str,
    log_not_sent_event: str,
    language: str | None = None,
    post_send_callback: Callable[[], None] | None = None,
) -> None:
    """Schedule one member-lifecycle email via ``on_commit``, best-effort.

    Fills in the member-derived arguments every such email shares — the
    recipient (``member.email``), the ``related_object`` (the member),
    the ``log_ref`` (``member=<id>``), and the recipient-language
    fallback (the member's linked user language, else the tenant
    default) — then hands off to :func:`schedule_deferred_email`.

    ``context`` is passed through untouched: callers flatten their own
    ``member.*`` fields to scalars before calling (never hand a live ORM
    instance to the tenant-editable renderer). Pass ``language`` to
    override the derived recipient language. ``post_send_callback`` runs
    only after a genuinely successful send (e.g. stamping a tracker).
    """
    member_id = member.id
    # Render in the linked user's stored language when known
    # (captured as a plain scalar before the on_commit closure; None →
    # tenant-language fallback inside send_email).
    recipient_language = language
    if recipient_language is None:
        user = member.user
        if user is not None:
            recipient_language = user.user_language or None
    schedule_deferred_email(
        slug=slug,
        to_emails=[member.email],
        context=context,
        related_object_type="member",
        related_object_id=str(member_id),
        language=recipient_language,
        category=EmailCategory.MEMBER_LIFECYCLE,
        logger=logger,
        log_error_event=log_error_event,
        log_not_sent_event=log_not_sent_event,
        log_ref=f"member={member_id}",
        post_send_callback=post_send_callback,
    )


def member_email_log_filter(member: Member) -> Q:
    """The email-log rows of ``member``.

    Those logged for the member, its login or one of its subscriptions,
    whatever address they went to, and those sent to the member's or the
    login's address in any spelling. A row logged for another member, another
    member's login or another member's subscription is left out even when the
    address matches, since two members may share one inbox. Rows of every other
    kind follow the address alone.
    """
    from ..models import Member, Subscription

    user = member.user
    own_subscriptions = Subscription.objects.filter(member=member).values("pk")
    own = Q(related_object_type="member", related_object_id=str(member.pk)) | Q(
        related_object_type="subscription", related_object_id__in=own_subscriptions
    )
    addresses = {member.email}
    if user is not None:
        own |= Q(related_object_type="user", related_object_id=str(user.pk))
        addresses.add(user.email)
    addressed = Q()
    for address in addresses:
        if address:
            addressed |= Q(recipient__iexact=address)
    # An empty Q matches every row, so without an address only the links count.
    if not addressed:
        return own
    other_members_logins = (
        Member.objects.exclude(pk=member.pk)
        .filter(user__isnull=False)
        .values("user_id")
    )
    another_persons = (
        Q(related_object_type__in=["member", "subscription"]) & ~own
    ) | Q(related_object_type="user", related_object_id__in=other_members_logins)
    return own | (addressed & ~another_persons)
