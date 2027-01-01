"""Response shapes of the packing list, the packing boxes matrix and the
delivery-station member matrix."""

from rest_framework import serializers

from .box_matrix_columns_serializer import PackingBoxesMatrixColumnSerializer


class PackingListRowSerializer(serializers.Serializer):
    """Stable fields of a ``PackingListService.get_packing_list`` row — one
    object per ``(share_article, unit, size)`` (grouped by packing station).

    Dynamic ``variation_<share_type_variation_id>`` amount keys are read by
    iteration on the frontend and are left OUT here.
    """

    id = serializers.CharField()
    share_article = serializers.CharField()
    share_article_name = serializers.CharField()
    unit = serializers.CharField()
    size = serializers.CharField()
    note = serializers.CharField(allow_blank=True)
    backup_share_article = serializers.CharField(allow_null=True)
    backup_share_article_name = serializers.CharField(allow_null=True)
    backup_share_article_unit = serializers.CharField(allow_null=True)
    backup_share_article_size = serializers.CharField(allow_blank=True)
    packing_station = serializers.IntegerField()


class PackingBackupSerializer(serializers.Serializer):
    """The article planned to replace a matrix row's own should it run out.

    ``amounts`` holds its amount under the row's column keys; a column without
    a backup is absent."""

    share_article_id = serializers.CharField()
    share_article_name = serializers.CharField()
    unit = serializers.CharField(allow_blank=True)
    size = serializers.CharField(allow_blank=True)
    amounts = serializers.DictField(
        child=serializers.FloatField(allow_null=True),
        help_text="null where the delivery stations get different amounts.",
    )


class PackingBulkBackupSerializer(serializers.Serializer):
    """The article planned to replace a loose row's own should it run out, at
    the station's total with the row's buffer."""

    share_article_id = serializers.CharField()
    share_article_name = serializers.CharField()
    unit = serializers.CharField(allow_blank=True)
    size = serializers.CharField(allow_blank=True)
    total_amount = serializers.FloatField()


class PackingBoxesMatrixRowSerializer(serializers.Serializer):
    """Stable fields of a packing boxes matrix row — one per
    ``(share_article, unit, size)``. Dynamic ``combo_<signature>`` per-box
    quantity keys are read by iteration on the frontend and are left OUT here
    (mirrors the ``variation_<id>`` pattern in ``PackingListRowSerializer``).
    """

    id = serializers.CharField()
    share_article_id = serializers.CharField()
    share_article_name = serializers.CharField()
    unit = serializers.CharField(allow_blank=True)
    size = serializers.CharField(allow_blank=True)
    note = serializers.CharField(allow_blank=True)
    backups = PackingBackupSerializer(many=True)


class PackingBoxesMatrixSerializer(serializers.Serializer):
    """Full packing boxes matrix payload: combination columns + article rows."""

    columns = PackingBoxesMatrixColumnSerializer(many=True)
    rows = PackingBoxesMatrixRowSerializer(many=True)


class StationMemberMatrixRowSerializer(serializers.Serializer):
    """One member of a delivery station. Dynamic ``combo_<signature>`` integer
    keys carry the member's box count of that combination (read by iteration on
    the frontend, left OUT of the typed schema like the ``variation_<id>``
    pattern)."""

    id = serializers.CharField()
    name = serializers.CharField(allow_blank=True)


class StationMemberMatrixSerializer(serializers.Serializer):
    """Delivery-station member × combination matrix: the SAME combination
    columns as the packing boxes matrix, one row per member."""

    columns = PackingBoxesMatrixColumnSerializer(many=True)
    rows = StationMemberMatrixRowSerializer(many=True)
