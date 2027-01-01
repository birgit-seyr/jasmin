"""Request and response bodies of the reseller document, offer and bulk
endpoints that no model backs."""

from rest_framework import serializers

from apps.shared.query_params import IsoWeekBodyMixin

from ..models import ShareArticle

# --- Shared Bulk Operation Serializers ---


class SetOrderNoteRequestSerializer(serializers.Serializer):
    """Request body for ``PATCH set_order_note/<pk>/``.

    ``max_length`` mirrors ``Order.note`` (``CharField(max_length=500)``), so an
    over-long note is a 400 naming the field rather than a ``DataError`` raised
    by the UPDATE. ``note`` stays optional and nullable: an absent key means
    "clear it", which is what the office autosave sends for an emptied box.
    """

    note = serializers.CharField(
        max_length=500, allow_blank=True, required=False, allow_null=True
    )


class SetInvoiceNoteRequestSerializer(serializers.Serializer):
    """Request body for ``PATCH set_invoice_note/<pk>/``.

    ``max_length`` mirrors ``InvoiceReseller.note`` (``CharField(max_length=500)``
    — an internal office annotation, which is why it stays writable on a
    finalized invoice). See ``SetOrderNoteRequestSerializer``.
    """

    note = serializers.CharField(
        max_length=500, allow_blank=True, required=False, allow_null=True
    )


class BulkDocumentRequestSerializer(serializers.Serializer):
    """Shared request for bulk operations on orders: {ids, model}."""

    ids = serializers.ListField(child=serializers.CharField(), min_length=1)
    model = serializers.ChoiceField(choices=["delivery_note", "invoice"])


class BulkDocumentWithDateRequestSerializer(BulkDocumentRequestSerializer):
    """Extends BulkDocumentRequestSerializer with an optional date."""

    date = serializers.DateField(required=False, allow_null=True)


class BulkDocumentResultRowSerializer(serializers.Serializer):
    """A per-order success row from the bulk create-document endpoints.

    The delivery-note path emits order/delivery-note identity; the invoice
    path additionally emits ``invoice_id``/``invoice_number`` (see
    ``_delivery_note_result`` / ``_invoice_result`` in ``reseller_views``).
    Schema-only — the views build the dicts by hand; typing the row here is
    what gives the generated client checked ``invoice_id``/``delivery_note_id``
    reads instead of ``{[key: string]: unknown}``."""

    order_id = serializers.CharField()
    order_number = serializers.CharField()
    delivery_note_id = serializers.CharField()
    delivery_note_number = serializers.CharField()
    success = serializers.BooleanField()
    # invoice path only
    invoice_id = serializers.CharField(required=False)
    invoice_number = serializers.CharField(required=False)


class BulkOrderErrorRowSerializer(serializers.Serializer):
    """A per-order failure row in a bulk response.

    Produced by ``format_order_error`` (and the inline error rows in the
    set-to-paid handler, which additionally carry ``invoice_number``)."""

    order_id = serializers.CharField()
    # Null for an id that names no order.
    order_number = serializers.CharField(allow_null=True)
    error = serializers.CharField()
    code = serializers.CharField(required=False)
    details = serializers.DictField(required=False)
    success = serializers.BooleanField()
    # Only the set-to-paid "already paid" / "not paid, cannot undo" rows carry this.
    invoice_number = serializers.CharField(required=False)


class BulkOperationResponseSerializer(serializers.Serializer):
    """Shared response shape for bulk operations."""

    model = serializers.CharField(required=False)
    total_processed = serializers.IntegerField()
    successful = serializers.IntegerField()
    failed = serializers.IntegerField()
    results = serializers.ListField(child=BulkDocumentResultRowSerializer())
    errors = serializers.ListField(child=BulkOrderErrorRowSerializer(), required=False)


class BulkDeleteResultRowSerializer(serializers.Serializer):
    """A per-order success row from BulkDeleteDocumentsView.

    delivery_note path emits order_id/order_number/delivery_note_number; the
    invoice path additionally emits delivery_note_id + invoice_number."""

    order_id = serializers.CharField()
    order_number = serializers.CharField()
    delivery_note_number = serializers.CharField()
    success = serializers.BooleanField()
    # invoice path only
    delivery_note_id = serializers.CharField(required=False)
    invoice_number = serializers.CharField(required=False)


class BulkDeleteResponseSerializer(serializers.Serializer):
    """Response shape for BulkDeleteDocumentsView (built by _build_bulk_response)."""

    model = serializers.CharField(required=False)
    total_processed = serializers.IntegerField()
    successful = serializers.IntegerField()
    failed = serializers.IntegerField()
    results = serializers.ListField(child=BulkDeleteResultRowSerializer())
    errors = serializers.ListField(child=BulkOrderErrorRowSerializer(), required=False)


class BulkSetToPaidResultRowSerializer(serializers.Serializer):
    """A per-order success row from BulkSetToPaidDocumentsView.

    Both paid/unpaid paths emit the full id/number set + action; ``paid_at``
    (ISO-8601 string, nullable) is present only on the "paid" path."""

    order_id = serializers.CharField()
    order_number = serializers.CharField()
    delivery_note_id = serializers.CharField()
    delivery_note_number = serializers.CharField()
    invoice_id = serializers.CharField()
    invoice_number = serializers.CharField()
    action = serializers.CharField()
    success = serializers.BooleanField()
    # "paid" path only; serialized via Invoice.paid_at.isoformat().
    paid_at = serializers.DateTimeField(required=False, allow_null=True)


# --- Copy Offers ---


class BulkCopyOffersToOfferGroupRequestSerializer(IsoWeekBodyMixin):
    ids = serializers.ListField(child=serializers.CharField(), min_length=1)
    year = serializers.IntegerField()
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    offer_group = serializers.CharField()


class BulkCopyOffersResponseSerializer(serializers.Serializer):
    total_requested = serializers.IntegerField()
    total_copied = serializers.IntegerField()
    skipped_count = serializers.IntegerField()
    copied_offers = serializers.ListField(child=serializers.CharField())


# --- Summary Invoice ---


class SummaryInvoiceOrderRowSerializer(serializers.Serializer):
    """One order a summary invoice bills, with its delivery note."""

    order_id = serializers.CharField()
    order_number = serializers.CharField()
    delivery_note_id = serializers.CharField()
    delivery_note_number = serializers.CharField()


class BulkCreateSummaryInvoiceResponseSerializer(serializers.Serializer):
    invoice_id = serializers.CharField()
    invoice_number = serializers.CharField()
    sum_netto = serializers.CharField()
    sum_brutto = serializers.CharField()
    total_orders_included = serializers.IntegerField()
    total_line_items = serializers.IntegerField()
    included_orders = serializers.ListField(child=SummaryInvoiceOrderRowSerializer())
    success = serializers.BooleanField()
    errors = serializers.ListField(child=serializers.DictField(), required=False)
    partial_success = serializers.BooleanField(required=False)


# --- Create Offers ---


class CreateOffersRequestSerializer(IsoWeekBodyMixin):
    year = serializers.IntegerField()
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)


class CreateOffersResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    message = serializers.CharField()
    created_count = serializers.IntegerField()
    skipped_count = serializers.IntegerField()
    skipped_offers = serializers.ListField(
        child=serializers.DictField(), required=False
    )


# --- Set To Paid ---


class BulkSetToPaidResponseSerializer(serializers.Serializer):
    model = serializers.CharField()
    action = serializers.CharField()
    total_processed = serializers.IntegerField()
    successful = serializers.IntegerField()
    failed = serializers.IntegerField()
    results = serializers.ListField(child=BulkSetToPaidResultRowSerializer())
    errors = serializers.ListField(child=BulkOrderErrorRowSerializer(), required=False)
    remaining_receipt_ids = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text=(
            "Invoices whose receipt the request had no time to send, for "
            "``bulk_send_payment_receipts_via_email``. Left out when there are none."
        ),
    )


# --- Offer Sending Status ---


class OfferSendingStatusSerializer(serializers.Serializer):
    id = serializers.CharField()
    # Null for resellers without a contact entity.
    name = serializers.CharField(allow_null=True)
    address = serializers.CharField(allow_null=True, required=False)
    zip_code = serializers.CharField(allow_null=True, required=False)
    city = serializers.CharField(allow_null=True, required=False)
    country = serializers.CharField(allow_null=True, required=False)
    uid = serializers.CharField(allow_null=True, required=False)
    sent = serializers.BooleanField()
    sent_at = serializers.DateTimeField(allow_null=True)
    # Null until the email is out, and for one sent without a PDF.
    sent_pdf = serializers.URLField(allow_null=True)


# --- Bulk Send Offers ---


class UploadOfferPdfRequestSerializer(IsoWeekBodyMixin):
    offer_group = serializers.CharField()
    reseller = serializers.CharField()
    year = serializers.IntegerField(min_value=1900, max_value=2100)
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    file = serializers.FileField()


class BulkSendOffersRequestSerializer(IsoWeekBodyMixin):
    reseller_ids = serializers.ListField(child=serializers.CharField(), min_length=1)
    year = serializers.IntegerField()
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    offer_group = serializers.CharField()


class CreateStornoRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(help_text="Reason for the storno")


class DocumentSentToResellerSerializer(serializers.Serializer):
    """Response of the invoice and delivery-note ``send_to_reseller`` actions.
    ``sent`` is False when the email did not go out: the mail server refused
    it (its EmailLog row holds the error), or the tenant has no SMTP host, or
    the PDF or template could not be loaded (logged server-side)."""

    sent = serializers.BooleanField()
    # The last successful send; null while the document has never gone out.
    has_been_sent_to_reseller_at = serializers.DateTimeField(allow_null=True)


class InvoiceSentToAccountingSerializer(serializers.Serializer):
    """Response of the invoice ``send_to_accounting`` action, shaped like
    :class:`DocumentSentToResellerSerializer`."""

    sent = serializers.BooleanField()
    has_been_sent_to_accounting_at = serializers.DateTimeField(allow_null=True)


# --- Commissioning List for RESELLERS (grouped by reseller, per week + day) ---
#
# The reseller pick list — distinct from the commissioning-list PACKING view
# (harvest-share-planning based). Response shape for
# ``GET /api/commissioning/commissioning_lists_resellers/?year=…
# &delivery_week=…&day_number=…``.


class CommissioningListResellersOrderContent(serializers.Serializer):
    id = serializers.CharField()
    # Null when the article can't be resolved (see _build_content_entry).
    share_article_id = serializers.CharField(allow_null=True)
    share_article_name = serializers.CharField()
    organic_status = serializers.ChoiceField(
        choices=ShareArticle.OrganicStatus.choices, allow_null=True
    )
    amount = serializers.FloatField()
    amount_per_pu = serializers.FloatField()
    # Sourced from OrderContent.size / .unit (CharField + choices, size
    # defaults to "M") — never null/blank, so don't over-declare nullability.
    size = serializers.CharField()
    unit = serializers.CharField()
    sort = serializers.CharField(allow_null=True, allow_blank=True)
    note = serializers.CharField(allow_blank=True)


class CommissioningListResellersOrder(serializers.Serializer):
    id = serializers.CharField()
    number = serializers.CharField(allow_null=True)
    note = serializers.CharField(allow_blank=True)
    contents = CommissioningListResellersOrderContent(many=True)


class CommissioningListResellersEntry(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    address = serializers.CharField(allow_blank=True)
    zip_code = serializers.CharField(allow_blank=True)
    city = serializers.CharField(allow_blank=True)
    order = CommissioningListResellersOrder()


class BackgroundJobEnqueueResponseSerializer(serializers.Serializer):
    """Shape returned by the bulk-send endpoints that enqueue a background
    job — the frontend polls ``GET /api/jobs/{job_id}/`` until status is
    ``done`` or ``failed``. Defined here (not imported from notifications)
    to keep commissioning's one-way isolation; the background-job infra
    itself remains a documented extraction blocker.
    """

    job_id = serializers.UUIDField(read_only=True)
    kind = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
