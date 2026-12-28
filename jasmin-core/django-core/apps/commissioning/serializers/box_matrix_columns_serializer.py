"""Box-combination COLUMN serializers, shared across the packing-boxes matrix
(``packing_matrix_serializer``), the delivery-stations tour overview
(``delivery_serializer``) and the station pickup weeks
(``station_pickup_weeks_serializer``)."""

from rest_framework import serializers


class PackingBoxesMatrixAddOnSerializer(serializers.Serializer):
    """One add-on ("Zusatz") packed into a box combination."""

    variation_id = serializers.CharField()
    size = serializers.CharField(allow_blank=True)
    size_name = serializers.CharField(allow_blank=True)
    sort_order = serializers.IntegerField()
    share_type_id = serializers.CharField()
    share_type_short_name = serializers.CharField(allow_blank=True)
    share_type_sort_index = serializers.IntegerField()
    is_packed_bulk = serializers.BooleanField(
        help_text="Whether the variation is packed loose rather than pre-packed."
    )


class PackingBoxesMatrixColumnSerializer(serializers.Serializer):
    """One box combination — a base box plus its packed-in add-ons — with the
    number of such boxes in the current scope."""

    key = serializers.CharField()
    base_variation_id = serializers.CharField(allow_null=True)
    base_size = serializers.CharField(allow_blank=True)
    base_size_name = serializers.CharField(allow_blank=True)
    base_sort_order = serializers.IntegerField()
    base_share_type_id = serializers.CharField(allow_null=True)
    base_share_type_name = serializers.CharField(allow_blank=True)
    base_share_type_short_name = serializers.CharField(allow_blank=True)
    base_share_type_sort_index = serializers.IntegerField()
    base_is_packed_bulk = serializers.BooleanField(
        help_text="Whether the base variation is packed loose rather than "
        "pre-packed; false for a combination without a base."
    )
    add_ons = PackingBoxesMatrixAddOnSerializer(many=True)
    count = serializers.IntegerField()
