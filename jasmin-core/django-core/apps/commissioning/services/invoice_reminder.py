"""Bulk invoice-reminder send, kept out of the view layer so the Huey task can
call it without going through the HTTP layer.

One consolidated reminder email per reseller, not one per ticked invoice.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from django.db import DatabaseError
from django.utils import timezone
from django.utils.html import escape as _html_escape
from django.utils.safestring import SafeString, mark_safe

from apps.shared.display_formats import DisplayFormats
from apps.shared.tenants.email_service import (
    EmailService,
    capture_tenant_email_context,
)

from .bulk_email_job import create_send_record_idempotent, emit_progress
from .send_failures import SendFailure, order_send_failure

logger = logging.getLogger(__name__)

_REMINDER_TD = '<td style="padding: 8px; border: 1px solid #ddd;">'


def _build_invoices_table(invoices: list[dict[str, Any]], language: str) -> SafeString:
    """Pre-render the overdue-invoice rows as TRUSTED HTML (every cell
    HTML-escaped here in Python) so the template needs no Django ``{% for %}``
    loop — which the safe Mustache renderer used for tenant overrides cannot
    reproduce, silently dropping every row. The rows drop into the template's
    ``<tbody>``; the ``<thead>`` stays in the (tenant-editable) template.
    mark_safe so Django emits it raw; ``invoices_table`` is in the renderer's
    RAW_KEYS so the Mustache override path emits it raw too."""
    unit = "Tage" if language == "de" else "days"
    rows = [
        "<tr>"
        f"{_REMINDER_TD}<strong>{_html_escape(str(inv['number']))}</strong></td>"
        f"{_REMINDER_TD}{_html_escape(str(inv['total']))}</td>"
        f"{_REMINDER_TD}{_html_escape(str(inv['issue_date']))}</td>"
        f"{_REMINDER_TD}{_html_escape(str(inv['due_date']))}</td>"
        f"{_REMINDER_TD}{_html_escape(str(inv['days_overdue']))} {unit}</td>"
        "</tr>"
        for inv in invoices
    ]
    # Every cell is escaped above.
    return mark_safe("".join(rows))  # noqa: S308


def _build_invoices_text(invoices: list[dict[str, Any]], language: str) -> str:
    """Plain-text counterpart of :func:`_build_invoices_table` for the .txt body."""
    lines = []
    for inv in invoices:
        if language == "de":
            lines.append(
                f"- {inv['number']} ({inv['total']}), ausgestellt am "
                f"{inv['issue_date']}, fällig am {inv['due_date']} "
                f"({inv['days_overdue']} Tage überfällig)"
            )
        else:
            lines.append(
                f"- {inv['number']} ({inv['total']}), issued on "
                f"{inv['issue_date']}, due on {inv['due_date']} "
                f"({inv['days_overdue']} days overdue)"
            )
    return "\n".join(lines)


def _invoice_to_dict(invoice, formats: DisplayFormats) -> dict[str, Any]:
    """Flatten an ``InvoiceReseller`` into the template/registry shape the
    ``commissioning.invoice_reminder`` template expects: ``number``,
    ``total``, ``issue_date``, ``due_date``, ``days_overdue``."""
    issue_date = invoice.date
    due_date = invoice.due_date
    today = timezone.localdate()
    days_overdue = (today - due_date).days if due_date and today > due_date else 0
    return {
        "number": invoice.full_number,
        "total": formats.format_money(invoice.sum_brutto),
        "issue_date": formats.format_date(issue_date),
        "due_date": formats.format_date(due_date),
        "days_overdue": days_overdue,
    }


def _reminder_context(
    ctx: dict, formats: DisplayFormats, reseller, invoices_with_orders: list
) -> dict[str, Any]:
    """The ``commissioning.invoice_reminder`` context for one reseller.

    Pre-flattened so the template is substitution-only (no ``{% for %}``) and
    renders identically under a tenant override (safe Mustache renderer).
    """
    language = ctx["tenant_language"] or "en"
    invoice_dicts = [
        _invoice_to_dict(invoice, formats) for _order, invoice in invoices_with_orders
    ]
    return {
        "tenant_name": ctx["tenant_name"],
        # ``name`` is None for a contact with no company, first or last name.
        "reseller": {"name": reseller.contact.name or reseller.invoice_name or ""},
        "invoices_table": _build_invoices_table(invoice_dicts, language),
        "invoices_text": _build_invoices_text(invoice_dicts, language),
        "tenant": {"bank_details": ctx["bank_details"]},
    }


def _invoices_reminded_on(day, buckets: Iterable[dict[str, Any]]) -> set[str]:
    """The ids of the invoices already reminded on ``day``. A reminder row
    without an invoice records only its reseller and the day, so it counts for
    every invoice of that reseller in ``buckets``."""
    from apps.commissioning.models import ReminderSending

    reminded: set[str] = set()
    resellers_reminded: set[str] = set()
    for reseller_id, invoice_id in ReminderSending.objects.filter(
        sent_on=day
    ).values_list("reseller_id", "invoice_id"):
        if invoice_id is None:
            resellers_reminded.add(reseller_id)
        else:
            reminded.add(invoice_id)
    for bucket in buckets:
        if bucket["reseller"].id in resellers_reminded:
            reminded.update(invoice.id for _order, invoice in bucket["invoices"])
    return reminded


def _leave_out_reminded(
    invoices_with_orders: list, reminded: set[str], results: list[dict[str, Any]]
) -> list:
    """The ``(order, invoice)`` pairs whose invoice isn't in ``reminded``. Each
    other pair goes into ``results`` as a success that was already sent: it WAS
    reminded, just not now, so a re-run shows it handled, not failed."""
    due = []
    for order, invoice in invoices_with_orders:
        if invoice.id in reminded:
            results.append(
                {
                    "order_id": str(order.id),
                    "invoice_number": invoice.full_number,
                    "success": True,
                    "already_sent": True,
                }
            )
        else:
            due.append((order, invoice))
    return due


def _record_reminders(
    reseller, invoices_with_orders: list, today, reminded: set[str]
) -> None:
    """Record each invoice reminded, so a retry/re-click today leaves it out,
    and add it to ``reminded``. Guarded against a concurrent run racing on the
    same (invoice, day). An invoice covering several delivery notes comes once
    per order and is recorded once."""
    from apps.commissioning.models import ReminderSending

    for _order, invoice in invoices_with_orders:
        if invoice.id in reminded:
            continue

        def _create(invoice=invoice):
            ReminderSending.objects.create(
                reseller=reseller, invoice=invoice, sent_on=today
            )

        def _on_race(invoice=invoice):
            logger.warning(
                "remindersending.race invoice=%s — concurrent reminder send, "
                "dedup row already exists",
                invoice.id,
            )

        create_send_record_idempotent(_create, on_race=_on_race)
        reminded.add(invoice.id)


def bulk_send_invoice_reminders(
    *,
    order_ids: list[str],
    email_ctx: dict | None = None,
    progress_cb=None,
) -> dict[str, Any]:
    """Send a consolidated reminder per reseller covering all of their
    ticked overdue invoices.

    Returns the response shape ``{total_processed, successful, failed,
    results, errors}`` — so the React drawer's success handler maps
    over with no per-task knowledge.

    ``progress_cb``: optional, receives ``{processed, successful,
    failed, total}`` after each reseller bucket is dispatched.
    """
    from apps.commissioning.models import Order
    from apps.commissioning.services import InvoiceService
    from apps.commissioning.services.bulk_results import format_order_error

    orders = Order.objects.filter(id__in=order_ids).select_related(
        "delivery_note", "reseller", "reseller__contact"
    )

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    if not orders.exists():
        return {
            "total_processed": len(order_ids),
            "successful": 0,
            "failed": 0,
            "results": results,
            "errors": [
                {"order_id": order_id, **SendFailure.ORDER_NOT_FOUND.row_fields()}
                for order_id in order_ids
            ],
        }

    by_reseller: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"reseller": None, "invoices": []}
    )

    # Resolve every delivery note's invoice in one batch up front, rather than
    # a per-order get_invoice_for_delivery_note() (1-2 queries each).
    # ``delivery_note`` is the reverse OneToOne (no ``_id`` attr) — access it
    # through getattr, as it raises where there is none (select_related-cached).
    invoice_by_delivery_note = InvoiceService.get_invoices_for_delivery_notes(
        [
            delivery_note.id
            for order in orders
            if (delivery_note := getattr(order, "delivery_note", None)) is not None
        ]
    )

    for order in orders:
        try:
            delivery_note = getattr(order, "delivery_note", None)
            if not delivery_note:
                errors.append(order_send_failure(order, SendFailure.NO_DELIVERY_NOTE))
                continue
            invoice = invoice_by_delivery_note.get(delivery_note.id)
            if not invoice:
                errors.append(order_send_failure(order, SendFailure.NO_INVOICE))
                continue
            if not invoice.is_finalized:
                errors.append(
                    order_send_failure(order, SendFailure.INVOICE_NOT_FINALIZED)
                )
                continue
            if invoice.cancelled_by_invoice_id:
                # No reminders for a cancelled (storno'd) invoice — it is no
                # longer an outstanding payable.
                errors.append(order_send_failure(order, SendFailure.INVOICE_CANCELLED))
                continue
            if invoice.has_been_paid:
                # A paid invoice is no longer an outstanding payable — never dun
                # it. Defense-in-depth: the UI also disables the send button for
                # paid rows, but a TOCTOU race or direct API call could slip one
                # through.
                errors.append(order_send_failure(order, SendFailure.INVOICE_PAID))
                continue
            reseller = order.reseller
            if not reseller.invoice_email:
                errors.append(order_send_failure(order, SendFailure.NO_EMAIL_ADDRESS))
                continue
            bucket = by_reseller[str(reseller.id)]
            bucket["reseller"] = reseller
            bucket["invoices"].append((order, invoice))
        except (DatabaseError, ValueError, TypeError, AttributeError) as exc:
            errors.append(format_order_error(order, str(exc)))

    # Tenant name / language / bank details — passed from the enqueueing
    # view (real Tenant); fall back to the live tenant for synchronous
    # callers. The worker's FakeTenant can't supply these.
    ctx = email_ctx or capture_tenant_email_context()
    # On the worker this is a lookup by schema, so it runs once per batch.
    formats = DisplayFormats.current()

    total_buckets = len(by_reseller)
    processed = 0
    # Bucket-level counters so the progress snapshot is internally consistent:
    # ``processed`` / ``successful_buckets`` / ``failed_buckets`` all count
    # RESELLER buckets (one email per bucket). Deriving ``failed`` from a
    # per-invoice success count gave nonsense (successful > total, negative
    # failed) for a reseller with more than one invoice.
    successful_buckets = 0
    failed_buckets = 0

    def _emit_progress() -> None:
        emit_progress(
            progress_cb,
            processed=processed,
            successful=successful_buckets,
            failed=failed_buckets,
            total=total_buckets,
        )

    # Idempotency. Invoices already reminded TODAY (e.g. a retry after a
    # 'failed' job, or a re-click) are left out below so they aren't dunned
    # twice; another invoice of the same reseller is still reminded. The set is
    # the clean pre-check; the (invoice, sent_on) DB unique catches races /
    # concurrent runs.
    today = timezone.localdate()
    already_reminded_today = _invoices_reminded_on(today, by_reseller.values())

    # One EmailService for the whole run — its __init__ queries TenantEmailConfig
    # once, so building it per reseller bucket repeated that query N times.
    email_service = EmailService()

    for bucket in by_reseller.values():
        reseller = bucket["reseller"]
        invoices_with_orders = _leave_out_reminded(
            bucket["invoices"], already_reminded_today, results
        )
        if not invoices_with_orders:
            successful_buckets += 1
            processed += 1
            _emit_progress()
            continue

        try:
            success = email_service.send_email(
                slug="commissioning.invoice_reminder",
                to_emails=[reseller.invoice_email],
                context=_reminder_context(ctx, formats, reseller, invoices_with_orders),
                language=ctx["tenant_language"] or None,
                related_object_type="reseller",
                related_object_id=str(reseller.id),
            )
        except (DatabaseError, ValueError, TypeError, AttributeError) as exc:
            for order, _inv in invoices_with_orders:
                errors.append(format_order_error(order, str(exc)))
            failed_buckets += 1
            processed += 1
            _emit_progress()
            continue

        if success:
            successful_buckets += 1

            _record_reminders(
                reseller, invoices_with_orders, today, already_reminded_today
            )
            for order, invoice in invoices_with_orders:
                results.append(
                    {
                        "order_id": str(order.id),
                        "invoice_number": invoice.full_number,
                        "success": True,
                    }
                )
        else:
            failed_buckets += 1
            for order, _inv in invoices_with_orders:
                errors.append(order_send_failure(order, SendFailure.not_sent()))
        processed += 1
        _emit_progress()

    return {
        "total_processed": len(order_ids),
        "successful": sum(1 for r in results if r["success"]),
        "failed": len(errors),
        "results": results,
        "errors": errors,
    }
