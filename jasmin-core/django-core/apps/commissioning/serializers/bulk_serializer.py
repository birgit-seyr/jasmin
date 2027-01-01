"""Canonical request bodies for bulk-by-IDs endpoints.

The single home for the ``{"ids": [...]}`` shape shared across the finalize,
inventory, forecast-copy, offer/reminder-send and set-to-paid endpoints.
Runtime extraction/validation goes through
:func:`apps.commissioning.utils.validation_utils.parse_bulk_ids`; these
serializers exist to document the shape for the generated frontend client.
"""

from rest_framework import serializers


class BulkIdsRequestSerializer(serializers.Serializer):
    """Request body carrying only a non-empty list of IDs: ``{"ids": [...]}``."""

    ids = serializers.ListField(child=serializers.CharField(), min_length=1)


class BulkIdsWithDateRequestSerializer(BulkIdsRequestSerializer):
    """``BulkIdsRequestSerializer`` plus an optional ``date``."""

    date = serializers.DateField(required=False, allow_null=True)


class BulkEmailSendResultSerializer(serializers.Serializer):
    """What a bulk email endpoint sent within the request, where the deployment
    runs no background jobs. The counts cover this request only; the client
    sends another one with ``remaining_ids`` until none are left.

    ``results`` and ``errors`` hold the rows a background job's ``result`` has:
    one per reseller for offers, per order for documents and reminders. Payment
    receipts have one per invoice."""

    total_processed = serializers.IntegerField()
    successful = serializers.IntegerField()
    failed = serializers.IntegerField()
    results = serializers.ListField(child=serializers.DictField())
    remaining_ids = serializers.ListField(child=serializers.CharField())

    def get_fields(self) -> dict[str, serializers.Field]:
        # As an attribute of the class it would clash with ``Serializer.errors``.
        errors = serializers.ListField(child=serializers.DictField())
        return {**super().get_fields(), "errors": errors}
