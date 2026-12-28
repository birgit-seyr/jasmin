"""Sections of the Art. 15 bundle that come from the records kept around a
subject: a reseller's delivery notes, the purchases from a supplier, the offer
and reminder mails sent, and a login's support tickets. Each returns native
Python types, as the sections in :mod:`.subject_access` do."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from apps.commissioning.models import (
    DeliveryNoteReseller,
    OfferSending,
    Purchase,
    ReminderSending,
    Reseller,
)
from apps.shared.support.models import (
    AuthorKind,
    SupportTicket,
    SupportTicketMessage,
)
from core.tenant_db import connection

if TYPE_CHECKING:
    from apps.accounts.models import JasminUser


def reseller_delivery_notes(reseller: Reseller | None) -> list[dict]:
    """Delivery-note headers, newest first. The lines are left out as those of
    an order and an invoice are: the stored document carries them."""
    if reseller is None:
        return []
    rows = (
        DeliveryNoteReseller.objects.filter(order__reseller=reseller)
        .select_related("order")
        .order_by("-date", "-pk")
    )
    return [
        {
            "id": str(delivery_note.pk),
            "display_number": delivery_note.display_number,
            "order": delivery_note.order.display_number,
            "date": delivery_note.date,
            "file": str(delivery_note.file) if delivery_note.file else None,
            "has_been_sent_to_reseller_at": (
                delivery_note.has_been_sent_to_reseller_at
            ),
            "is_cancelled": delivery_note.is_cancelled,
            "is_finalized": delivery_note.is_finalized,
            "finalized_at": delivery_note.finalized_at,
            "created_at": delivery_note.created_at,
        }
        for delivery_note in rows
    ]


def supplier_purchases(reseller: Reseller | None) -> list[dict]:
    """What the farm recorded as bought from the subject, newest first."""
    if reseller is None:
        return []
    rows = (
        Purchase.objects.filter(seller=reseller)
        .select_related("share_article")
        .order_by("-year", "-delivery_week", "-day_number", "-pk")
    )
    return [
        {
            "id": str(purchase.pk),
            "year": purchase.year,
            "delivery_week": purchase.delivery_week,
            "day_number": purchase.day_number,
            "share_article": purchase.share_article.name,
            "amount": purchase.amount,
            "unit": purchase.unit,
            "size": purchase.size,
            "price_per_unit": purchase.price_per_unit,
            "amount_per_pu": purchase.amount_per_pu,
            "note": purchase.note,
            "created_at": purchase.created_at,
        }
        for purchase in rows
    ]


def offer_sendings(reseller: Reseller | None) -> list[dict]:
    """The weeks whose offer was mailed to the subject, newest first. The
    record stays after the email log's own row is pruned."""
    if reseller is None:
        return []
    rows = (
        OfferSending.objects.filter(reseller=reseller)
        .select_related("offer_group")
        .order_by("-year", "-delivery_week", "-pk")
    )
    return [
        {
            "id": str(sending.pk),
            "offer_group": sending.offer_group.name or str(sending.offer_group.number),
            "year": sending.year,
            "delivery_week": sending.delivery_week,
            "sent_at": sending.created_at,
        }
        for sending in rows
    ]


def reminder_sendings(reseller: Reseller | None) -> list[dict]:
    """The days a payment reminder went to the subject, newest first.
    ``invoice`` is None for a reminder recorded for the reseller as a whole."""
    if reseller is None:
        return []
    rows = (
        ReminderSending.objects.filter(reseller=reseller)
        .select_related("invoice")
        .order_by("-sent_on", "-pk")
    )
    return [
        {
            "id": str(sending.pk),
            "invoice": sending.invoice.display_number if sending.invoice else None,
            "sent_on": sending.sent_on,
        }
        for sending in rows
    ]


def support_tickets(user: JasminUser | None) -> list[dict]:
    """The support tickets the login opened, each with its whole thread, and
    the login's own messages in tickets a colleague opened. What the colleague
    and the other authors wrote there is theirs, so such a ticket carries no
    subject line, creator or client context, and no author is ever named."""
    if user is None:
        return []
    user_id = str(user.pk)
    answered = SupportTicketMessage.objects.filter(
        author_kind=AuthorKind.STAFF, author_id=user_id
    ).values("ticket_id")
    tickets = (
        SupportTicket.objects.filter(tenant_schema=connection.schema_name)
        .filter(Q(creator_id=user_id) | Q(pk__in=answered))
        .prefetch_related("messages")
        .order_by("-created_at")
    )
    return [_support_ticket(ticket, user_id) for ticket in tickets]


def _support_ticket(ticket: SupportTicket, user_id: str) -> dict:
    opened_by_subject = ticket.creator_id == user_id
    messages = []
    for message in ticket.messages.all():
        written_by_subject = (
            message.author_kind == AuthorKind.STAFF and message.author_id == user_id
        )
        if opened_by_subject or written_by_subject:
            messages.append(
                {
                    "author_kind": message.author_kind,
                    "written_by_subject": written_by_subject,
                    "body": message.body,
                    "created_at": message.created_at,
                }
            )
    return {
        "id": str(ticket.pk),
        "opened_by_subject": opened_by_subject,
        "subject": ticket.subject if opened_by_subject else "",
        "status": ticket.status,
        "priority": ticket.priority,
        "creator_name": ticket.creator_name if opened_by_subject else "",
        "creator_email": ticket.creator_email if opened_by_subject else "",
        "creator_roles": ticket.creator_roles if opened_by_subject else [],
        "client_context": ticket.context if opened_by_subject else {},
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
        "resolved_at": ticket.resolved_at,
        "messages": messages,
    }
