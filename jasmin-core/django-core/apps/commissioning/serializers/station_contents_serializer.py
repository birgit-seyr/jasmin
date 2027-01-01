"""Response serializers of the station contents, the members' notice at a
delivery station."""

from rest_framework import serializers

from ..models import ShareArticle


class StationContentsBackupSerializer(serializers.Serializer):
    """The article that replaces a share's planned one should it run out, at
    the amount one share gets of it then."""

    share_article_name = serializers.CharField()
    amount = serializers.DecimalField(max_digits=5, decimal_places=3)
    unit = serializers.CharField(allow_blank=True)
    size = serializers.CharField(allow_blank=True)
    organic_status = serializers.ChoiceField(choices=ShareArticle.OrganicStatus.choices)


class StationContentsItemSerializer(serializers.Serializer):
    """One article of a share, at the amount one share holds."""

    id = serializers.CharField()
    share_article_id = serializers.CharField()
    share_article_name = serializers.CharField()
    amount = serializers.DecimalField(max_digits=5, decimal_places=3)
    unit = serializers.CharField(allow_blank=True)
    size = serializers.CharField(allow_blank=True)
    note = serializers.CharField(allow_blank=True)
    seller_name_for_member_pages = serializers.CharField(
        allow_blank=True,
        help_text="The name the article's seller shows members; blank without one.",
    )
    organic_status = serializers.ChoiceField(choices=ShareArticle.OrganicStatus.choices)
    backup = StationContentsBackupSerializer(allow_null=True)


class StationContentsShareSerializer(serializers.Serializer):
    """One physical share type variation collected at the station."""

    variation_id = serializers.CharField()
    size = serializers.CharField(allow_blank=True)
    size_name = serializers.CharField(allow_blank=True)
    share_type_id = serializers.CharField()
    share_type_name = serializers.CharField(allow_blank=True)
    is_packed_bulk = serializers.BooleanField(
        help_text=(
            "Whether the variation is packed loose rather than pre-packed; "
            "the farm's packing mode follows from its variations'."
        )
    )
    items = StationContentsItemSerializer(many=True)


class StationContentsSerializer(serializers.Serializer):
    shares = StationContentsShareSerializer(many=True)
