from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from ..models import ShareType, ShareTypeVariation
from ..services.composed_sizes import components_of, composed_sizes_holding
from .serializers_mixin import rows_being_serialized

# What the public list of share sizes leaves out for a visitor without a login:
# how a size is packed and composed, what its articles add up to, how long its
# subscriptions run and whether it has deliveries. The registration wizard reads
# none of them.
SHARE_SIZE_INTERNAL_FIELDS = (
    "is_component",
    "components",
    "physical_components",
    "variation_type",
    "is_packed_bulk",
    "used_crate",
    "active_price_sum_articles",
    "subscriptions_valid_until_max",
    "has_open_ended_subscription",
    "has_deliveries",
    "can_be_deleted",
)


class ShareSizeSerializer(serializers.Serializer):
    size = serializers.CharField()
    size_name = serializers.CharField(allow_blank=True)


class ShareSizeComponentSerializer(ShareSizeSerializer):
    quantity = serializers.FloatField()


class ActiveSizesMixin(serializers.Serializer):
    """The sizes a share type runs today, each once. ``ShareTypeViewSet.list``
    reads them for the whole list and hands them over in the context."""

    active_sizes = serializers.SerializerMethodField()
    # The same as one string, for browser tabs on a release that reads only this.
    share_type_variation_sizes_in_use = serializers.SerializerMethodField()

    @extend_schema_field(ShareSizeSerializer(many=True))
    def get_active_sizes(self, obj: ShareType) -> list[dict[str, str]]:
        return self.context.get("active_sizes_by_share_type", {}).get(obj.pk, [])

    def get_share_type_variation_sizes_in_use(self, obj: ShareType) -> str:
        return ", ".join(
            entry["size_name"] or entry["size"] for entry in self.get_active_sizes(obj)
        )


class SizeCompositionMixin(serializers.Serializer):
    """Whether a size is part of a composed one, which keeps it from being
    composed itself, and what a composed size consists of. Read in one go for
    the whole list."""

    is_component = serializers.SerializerMethodField()
    components = serializers.SerializerMethodField()

    def _composition(self) -> tuple[dict[str, Any], dict[str, Any]]:
        cached = getattr(self, "_composition_cache", None)
        if cached is None:
            variations = rows_being_serialized(self)
            cached = composed_sizes_holding(variations), components_of(variations)
            self._composition_cache = cached
        return cached

    def get_is_component(self, obj: ShareTypeVariation) -> bool:
        return bool(self._composition()[0].get(obj.pk))

    @extend_schema_field(ShareSizeComponentSerializer(many=True))
    def get_components(self, obj: ShareTypeVariation) -> Any:
        return ShareSizeComponentSerializer(
            self._composition()[1].get(obj.pk, []), many=True
        ).data
