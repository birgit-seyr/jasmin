from __future__ import annotations

import logging
from datetime import date

from django.core.files import File
from django.db import models, transaction

from apps.shared.display_formats import DisplayFormats
from apps.shared.tenants.models import RateLimitedAction
from apps.shared.tenants.rate_limits import enforce_action_quota
from core.db_locks import acquire_advisory_xact_lock
from core.errors import ConflictError

from ..constants import crates_should_be_on_documents
from ..errors import CommissioningError, OrderNotFound
from ..models import (
    CrateDeliveryNoteContent,
    CrateOrderContent,
    DeliveryNoteContent,
    DeliveryNoteReseller,
    Order,
)
from ..utils.iso_week_utils import coerce_document_date
from .einvoice_upload import delete_replaced_file
from .email_dispatch import load_pdf_attachments, send_document_email
from .finalize_utils import finalize_children, lock_open_document

logger = logging.getLogger(__name__)


class DeliveryNoteService:
    """Service for managing delivery notes."""

    @staticmethod
    @transaction.atomic
    def create_from_order(
        order: Order,
        date: date | str | None = None,
        user=None,
    ) -> DeliveryNoteReseller:
        """
        Create a DeliveryNoteReseller from an Order.

        Raises:
            ValidationError: If delivery note already exists
        """
        # The delivery-note and the order sequence first, then the order's row:
        # a finalization holding the order sequence may bump this order's number.
        # Holding the row keeps every line write out (``order_content_locks``)
        # between the copy below and the order's finalization at the end, and
        # the checks read the order as it stands, not as the caller loaded it.
        acquire_advisory_xact_lock(DeliveryNoteReseller()._advisory_lock_key())
        acquire_advisory_xact_lock(order._advisory_lock_key())
        try:
            order.refresh_from_db(from_queryset=Order.objects.select_for_update())
        except Order.DoesNotExist as exc:
            raise OrderNotFound(
                "The order was deleted meanwhile.", details={"order_id": order.pk}
            ) from exc

        if getattr(order, "delivery_note", None):
            raise ConflictError(
                "Delivery note already exists for this order",
                code="delivery_note.already_exists",
            )

        # Under the one-way finalize contract, a finalized order without a
        # delivery note is a legally inconsistent state (the DN cannot have
        # been deleted without also deleting the order). Refuse loudly
        # rather than silently re-issuing a number for an immutable order.

        crate_lines = CrateOrderContent.objects.filter(
            models.Q(order=order) | models.Q(order_content__order=order)
        )
        crates_on_documents = crates_should_be_on_documents()
        # A line set back to 0 delivers nothing. An order of only such lines gets
        # no document, which would also close the order for good.
        lines = order.ordercontent_set.exclude(amount=0)
        if (
            order.ordercontent_set.exists()
            and not lines.exists()
            and not (crates_on_documents and crate_lines.exclude(amount=0).exists())
        ):
            raise CommissioningError(
                "Every line of this order has the amount 0.",
                code="delivery_note.nothing_ordered",
            )

        delivery_note = DeliveryNoteReseller.objects.create(
            date=coerce_document_date(date, fallback_order=order),
            order=order,
            created_by=user,
        )

        for order_content in lines.select_related(
            "offer", "offer__share_article", "share_article"
        ):
            offer = order_content.offer
            share_article = (
                offer.share_article if offer else order_content.share_article
            )
            unit = offer.unit if offer else order_content.unit
            size = offer.size if offer else order_content.size

            # The line's note is between the customer and the office and
            # stays on the order.
            DeliveryNoteContent.objects.create(
                delivery_note=delivery_note,
                order_content=order_content,
                share_article=share_article,
                description=(offer.description if offer else order_content.description),
                unit=unit,
                size=size,
                price_per_unit=order_content.price_per_unit,
                sort=offer.sort if offer else order_content.sort,
                rabatt=order_content.rabatt,
                tax_rate=order_content.tax_rate,
                amount=order_content.amount,
                # Snapshot of upstream OrderContent (with offer fallback) so
                # the *_differs serializer fields are pure local comparisons.
                source_amount=order_content.amount,
                source_price_per_unit=order_content.price_per_unit,
                source_rabatt=order_content.rabatt,
                source_unit=unit,
                source_size=size,
            )

        # Create crate delivery note contents from ALL crate order contents.
        # Defence-in-depth: skip entirely when the tenant keeps crates OFF
        # documents, so even pre-existing CrateOrderContent (from before the
        # setting was turned off) never lands — priced — on a new delivery note.
        if crates_on_documents:
            for crate_content in crate_lines.select_related("crate_type").distinct():
                CrateDeliveryNoteContent.objects.create(
                    delivery_note=delivery_note,
                    crate_type=crate_content.crate_type,
                    amount=crate_content.amount,
                    price_per_unit=crate_content.price_per_unit,
                    rabatt=crate_content.rabatt,
                    tax_rate=crate_content.tax_rate,
                    note=crate_content.note,
                    # Snapshot of upstream CrateOrderContent.
                    source_amount=crate_content.amount,
                    source_price_per_unit=crate_content.price_per_unit,
                    source_rabatt=crate_content.rabatt,
                )

        if not order.is_finalized:
            from .order_service import OrderService

            OrderService.finalize_order(order, user=user)

        return delivery_note

    @staticmethod
    @transaction.atomic
    def finalize_delivery_note(
        delivery_note: DeliveryNoteReseller, user=None, *, skip_quota: bool = False
    ) -> bool:
        """
        Finalize a delivery note and cascade to items, crate items, and the order.

        ``skip_quota=True`` is passed by bulk endpoints that have already
        reserved the whole batch against the weekly cap up front, so a legitimate
        bulk finalize doesn't trip the per-minute burst cap mid-batch.
        """
        delivery_note.assert_not_finalized(
            label="Delivery note", code="delivery_note.already_finalized"
        )
        acquire_advisory_xact_lock(delivery_note._advisory_lock_key())
        lock_open_document(delivery_note)

        has_items = delivery_note.items.exists() or delivery_note.crate_items.exists()
        if not has_items:
            raise CommissioningError(
                "Cannot finalize delivery note - it has no items",
                code="delivery_note.empty",
            )

        # Volume cap on the legally-relevant finalization step (mints a
        # sequential number, becomes a sendable document). Before
        # assign_final_number so a refused call burns no number.
        if not skip_quota:
            enforce_action_quota(
                RateLimitedAction.DELIVERY_NOTE_FINALIZATION, actor=user
            )

        delivery_note.assign_final_number()
        delivery_note.save(update_fields=["number", "prefix"])

        success = delivery_note.finalize(user=user)
        if not success:
            return False

        finalize_children(delivery_note.items, delivery_note.crate_items, user=user)

        if not delivery_note.order.is_finalized:
            from .order_service import OrderService

            OrderService.finalize_order(delivery_note.order, user=user)

        return True

    @staticmethod
    @transaction.atomic
    def store_uploaded_pdf(
        delivery_note: DeliveryNoteReseller, pdf: File
    ) -> DeliveryNoteReseller:
        """Store the finalized delivery note's PDF in place of an earlier one.

        The row is locked, so of two uploads at once the second sees, and
        deletes, the first one's file."""
        locked = DeliveryNoteReseller.objects.select_for_update().get(
            pk=delivery_note.pk
        )
        replaced_pdf = locked.file.name
        locked.file = pdf
        locked.save(update_fields=["file"])
        delete_replaced_file(replaced_pdf, locked.file.name)
        return locked

    # -------------------------------------------------------------------
    # Email dispatch
    #
    # Manual, NOT auto-fired. Unlike the invoice (where upload_pdf
    # auto-triggers send_to_reseller via transaction.on_commit), the
    # delivery note's canonical artifact is the paper copy that rides
    # in the box. The email is an opt-in advance-notice / reconciliation
    # aid that an office user triggers per-DN via the
    # ``DeliveryNoteResellerViewSet.send_to_reseller`` action.
    #
    # Mirrors the InvoiceService send shape (best-effort, never raises,
    # bounded exception list, post-finalize tracker flip via
    # ALLOWED_FINALIZED_UPDATES).
    # -------------------------------------------------------------------

    @staticmethod
    def _build_delivery_note_email_context(delivery_note: DeliveryNoteReseller) -> dict:
        """Render the ``{{ var }}`` context for the
        ``commissioning.delivery_note`` template."""
        from core.tenant_db import connection

        # ``name`` is None for a contact with no company, first or last name.
        reseller_name = delivery_note.order.reseller.contact.name or ""

        # A FakeTenant under ``schema_context`` has no ``name``.
        tenant_name = getattr(connection.tenant, "name", "")

        delivery_note_number = delivery_note.full_number

        date_str = DisplayFormats.current().format_date(delivery_note.date)

        order_number = delivery_note.order.full_number

        return {
            "tenant_name": tenant_name,
            "reseller": {"name": reseller_name},
            "delivery_note": {
                "number": delivery_note_number,
                "date": date_str,
                "order_number": order_number,
            },
        }

    @staticmethod
    def send_to_reseller(delivery_note: DeliveryNoteReseller) -> bool:
        """Send the delivery-note PDF to the reseller's
        ``invoice_email`` (resellers use the same inbox for both
        invoice and DN correspondence). Flips
        ``has_been_sent_to_reseller_at`` (the derived
        ``has_been_sent_to_reseller`` @property reads True from it)
        on success.

        Idempotency is the caller's responsibility — this helper will
        happily re-send if invoked again. The viewset action checks
        the flag at the boundary; calling this directly from a
        management command would resend.

        Best-effort: returns ``False`` on any failure (no reseller
        email configured, no PDF on disk, SMTP error, template
        error). Never raises.
        """
        reseller = delivery_note.order.reseller
        if not reseller.invoice_email:
            logger.info(
                "Skipping DN-to-reseller send for DN %s: no "
                "invoice_email on reseller %s",
                delivery_note.pk,
                reseller.pk,
            )
            return False

        # No XML attachment for DNs — ZUGFeRD is invoice-only.
        attachments = load_pdf_attachments(
            delivery_note,
            default_pdf_name="lieferschein.pdf",
            log_label="delivery note",
        )
        return send_document_email(
            delivery_note,
            slug="commissioning.delivery_note",
            to_email=reseller.invoice_email,
            context_builder=lambda: (
                DeliveryNoteService._build_delivery_note_email_context(delivery_note)
            ),
            attachments=attachments,
            purpose="delivery_note:reseller",
            related_object_type="delivery_note",
            timestamp_field="has_been_sent_to_reseller_at",
            log_label="delivery note",
        )
