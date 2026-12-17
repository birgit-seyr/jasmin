from typing import Any

from django.utils import timezone
from rest_framework import serializers

from ..errors import (
    CrateAlreadyExists,
    CrateFieldLocked,
    ShareArticleAlreadyExists,
    ShareArticleFieldLocked,
    ShareArticleNetPriceEnded,
    ShareTypeVariationNotFound,
    StorageAlreadyExists,
)
from ..models import (
    Crate,
    CrateNetPrice,
    DefaultShareArticleInShare,
    Season,
    ShareArticle,
    ShareArticleNetPrice,
    ShareTypeVariation,
    Storage,
)
from ..models.choices import ShareOptions, UnitOptions
from ..utils.deletion_utils import parent_in_use
from .serializers_mixin import (
    DeletableMixin,
    InUseMixin,
    NameFieldMixin,
    UniqueConstraintErrorsMixin,
)

# Rows using an article read the name, "purchased" and organic status from it
# rather than keeping their own copy, so a change would rewrite the documents
# already made with it. Every row keeps its own unit, but a new unit would
# split the article's stock across two units.
LOCKED_WHILE_IN_USE = (
    "name",
    "default_movement_unit",
    "is_purchased",
    "organic_status",
)


class SeasonSerializer(serializers.ModelSerializer):
    class Meta:
        model = Season
        fields = "__all__"


class StorageSerializer(
    UniqueConstraintErrorsMixin, DeletableMixin, serializers.ModelSerializer
):
    UNIQUE_CONSTRAINT_ERRORS = {
        "storage_unique_active_name": (
            StorageAlreadyExists,
            "An active storage with this name already exists; deactivate it first.",
        ),
    }

    class Meta:
        model = Storage
        fields = "__all__"


class ShareArticleSerializer(
    UniqueConstraintErrorsMixin,
    InUseMixin,
    DeletableMixin,
    serializers.ModelSerializer,
):
    """A share article. While it is ``in_use``, rows outside the article use
    it, and its name, unit, bought-in flag and organic status can't change."""

    UNIQUE_CONSTRAINT_ERRORS = {
        "sharearticle_unique_active_name_unit_purchased": (
            ShareArticleAlreadyExists,
            "An active article with this name, unit and bought-in flag already "
            "exists; deactivate it first.",
        ),
    }

    share_option_list = serializers.ListField(
        child=serializers.CharField(), write_only=True, required=False
    )

    # The ``net_price_for_*`` and ``tax_rate`` fields are NOT model columns —
    # they are pulled from the active ``ShareArticleNetPrice`` row by the
    # ``?get_price_info=true`` annotation in ``ShareArticleViewSet.get_queryset``
    # (``get_price_annotations``). Without that query param the annotation never
    # runs, so the keys are absent from the response — hence
    # ``required=False, allow_null=True``.
    net_price_for_boxes_kg = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_boxes_pieces = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_boxes_bunch = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_kg_1 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_kg_2 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_kg_3 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_kg_4 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_pieces_1 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_pieces_2 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_pieces_3 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_pieces_4 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_bunch_1 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_bunch_2 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_bunch_3 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    net_price_for_orders_bunch_4 = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, required=False, allow_null=True
    )

    tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, read_only=True, required=False, allow_null=True
    )

    # Only annotated under ``?is_data_list=true`` (the F() lookups in
    # ``get_queryset``); absent otherwise.
    default_crate_harvest_name = serializers.CharField(
        read_only=True, required=False, allow_null=True
    )
    default_crate_reseller_name = serializers.CharField(
        read_only=True, required=False, allow_null=True
    )
    seller_1_name = serializers.CharField(
        read_only=True, required=False, allow_null=True
    )

    # adding the share_type fields dynamically
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Dynamically add one boolean field per share option (lowercased value).
        # These are only annotated under ``?is_data_list=true`` (the
        # ``get_share_options_annotation`` Case/When in the viewset), so they are
        # ``required=False`` — absent from the response otherwise.
        for value, _label in ShareOptions.choices:
            lowercase_field_name = value.lower()
            self.fields[lowercase_field_name] = serializers.BooleanField(
                read_only=True, required=False
            )

    class Meta:
        model = ShareArticle
        fields = "__all__"

    def to_internal_value(self, data: Any) -> Any:
        # A tab still open on an older release sends null for an article it
        # loaded without a packing station: leaving the key out keeps the
        # stored station, and a new article starts at the first.
        if hasattr(data, "get") and data.get("default_packing_station", 1) is None:
            data = data.copy()
            del data["default_packing_station"]
        return super().to_internal_value(data)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.instance is not None:
            changed = [
                field
                for field in LOCKED_WHILE_IN_USE
                if field in attrs and attrs[field] != getattr(self.instance, field)
            ]
            if changed and parent_in_use(self.instance):
                raise ShareArticleFieldLocked(
                    "The name, unit, bought-in flag and organic status can't be "
                    "changed because the article is already in use.",
                    field=changed[0],
                )
        return super().validate(attrs)


class ShareArticleNetPriceSerializer(
    DeletableMixin, NameFieldMixin, serializers.ModelSerializer
):
    # share_article_name (auto source share_article.name) via NameFieldMixin.
    NAME_FIELDS = ["share_article_name"]

    can_be_edited = serializers.SerializerMethodField()

    class Meta:
        model = ShareArticleNetPrice
        fields = "__all__"

    # Rows that use an article without a price of their own (share contents
    # from the forecast and the defaults, purchase costs) read the price valid
    # in their week. Once the article is in use, a price that has begun stays,
    # and one that has ended no longer changes either; a future one is free.

    def get_can_be_deleted(self, obj: ShareArticleNetPrice) -> bool:
        if not super().get_can_be_deleted(obj):
            return False
        if obj.valid_from > timezone.localdate():
            return True
        return not self._article_in_use(obj)

    def get_can_be_edited(self, obj: ShareArticleNetPrice) -> bool:
        return not (_has_ended(obj) and self._article_in_use(obj))

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.instance is not None and not self.get_can_be_edited(self.instance):
            raise ShareArticleNetPriceEnded()
        return super().validate(attrs)

    def _article_in_use(self, obj: ShareArticleNetPrice) -> bool:
        # Cached per article so a price list stays O(articles).
        cache = self.context.setdefault("_share_article_in_use", {})
        article_id = obj.share_article_id
        if article_id not in cache:
            cache[article_id] = parent_in_use(obj.share_article)
        return cache[article_id]


def _has_ended(price: ShareArticleNetPrice) -> bool:
    return price.valid_until is not None and price.valid_until < timezone.localdate()


class CrateSerializer(
    UniqueConstraintErrorsMixin,
    InUseMixin,
    DeletableMixin,
    serializers.ModelSerializer,
):
    """A crate. While it is ``in_use``, rows outside the crate use it, and its
    name can't change."""

    UNIQUE_CONSTRAINT_ERRORS = {
        "crate_unique_active_name": (
            CrateAlreadyExists,
            "An active crate with this name already exists; deactivate it first.",
        ),
    }

    # ``price`` and ``tax_rate`` are NOT model columns — they are pulled from
    # the ``CrateNetPrice`` row active on ``?price_date`` (today without one)
    # by the ``?get_price_info=true`` annotation in ``CrateViewSet.get_queryset``.
    # Without that query param the keys are absent — hence
    # ``required=False, allow_null=True``.
    price = serializers.DecimalField(
        max_digits=5, decimal_places=2, read_only=True, required=False, allow_null=True
    )
    tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, read_only=True, required=False, allow_null=True
    )

    class Meta:
        model = Crate
        fields = "__all__"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # Delivery notes and invoices read the name from the crate, so once
        # rows use it a new name would rewrite the documents already made.
        if (
            self.instance is not None
            and attrs.get("name", self.instance.name) != self.instance.name
            and parent_in_use(self.instance)
        ):
            raise CrateFieldLocked(
                "The name can't be changed because the crate is already in use.",
                field="name",
            )
        return super().validate(attrs)


class CrateNetPriceSerializer(DeletableMixin, serializers.ModelSerializer):
    name = serializers.CharField(source="crate.name", read_only=True)
    short_name = serializers.CharField(source="crate.short_name", read_only=True)

    class Meta:
        model = CrateNetPrice
        fields = "__all__"

    def get_can_be_deleted(self, obj: CrateNetPrice) -> bool:
        # See ShareArticleNetPriceSerializer: an ACTIVE price becomes
        # non-deletable once the priced Crate is itself in use (offers, crate
        # orders, deliveries, a variation's packing crate). Future and past
        # prices stay deletable. Cached per crate to avoid an N+1 over history.
        if not super().get_can_be_deleted(obj):
            return False
        today = timezone.localdate()
        is_active = obj.valid_from <= today and (
            obj.valid_until is None or obj.valid_until >= today
        )
        if not is_active:
            return True
        cache = self.context.setdefault("_crate_in_use", {})
        crate_id = obj.crate_id
        if crate_id not in cache:
            cache[crate_id] = parent_in_use(obj.crate)
        return not cache[crate_id]


class DefaultShareArticleInShareSerializer(NameFieldMixin, serializers.ModelSerializer):
    """Default quantity of a ``ShareArticle`` inside a ``ShareTypeVariation``.

    Used by the ``DefaultShareArticlesInShare`` configuration page (one cell
    per (share_article, share_type_variation) pair). The ``unit`` is optional
    and falls back to the share article's ``default_movement_unit``.
    """

    NAME_FIELDS = ["share_article_name"]
    share_type_variation_size = serializers.CharField(
        source="share_type_variation.size", read_only=True
    )
    share_type_id = serializers.CharField(
        source="share_type_variation.share_type_id", read_only=True
    )

    class Meta:
        model = DefaultShareArticleInShare
        fields = "__all__"


class DefaultShareArticleInShareBulkEntrySerializer(serializers.Serializer):
    """One cell in the ``bulk_upsert`` payload."""

    share_type_variation = serializers.CharField()
    quantity = serializers.DecimalField(max_digits=7, decimal_places=3, allow_null=True)
    # The column is choices-constrained and the upsert writes it without
    # ``full_clean``, so the choice check has to happen here. Blank / null falls
    # back to the share article's ``default_movement_unit``.
    unit = serializers.ChoiceField(
        choices=UnitOptions.choices, required=False, allow_null=True, allow_blank=True
    )


class DefaultShareArticleInShareBulkUpsertRequestSerializer(serializers.Serializer):
    """Payload accepted by ``DefaultShareArticleInShareViewSet.bulk_upsert``."""

    share_article = serializers.CharField()
    # Bound the item list so one authorized request can't stream an
    # unbounded number of update_or_create/delete ops through the single
    # atomic loop (soft DoS). Well above any realistic per-article variation set.
    entries = DefaultShareArticleInShareBulkEntrySerializer(many=True, max_length=2000)

    def validate_entries(self, entries: list[dict]) -> list[dict]:
        """Refuse an unknown ``share_type_variation`` on a written cell.

        The upsert assigns the id straight to the FK, where a miss surfaces as a
        generic integrity conflict; one batched existence check turns that into
        a named 404. Only cells that get written are checked — a null or
        non-positive quantity takes the delete branch, and deleting a cell whose
        variation is already gone is a no-op. The grid sends one entry per
        variation it has loaded, so a stale id there must not cost the caller
        every other cell in the row.
        """
        written_ids = {
            entry["share_type_variation"]
            for entry in entries
            if entry.get("quantity") is not None and entry["quantity"] > 0
        }
        if not written_ids:
            return entries
        known_ids = set(
            ShareTypeVariation.objects.filter(id__in=written_ids).values_list(
                "id", flat=True
            )
        )
        missing_ids = sorted(written_ids - known_ids)
        if missing_ids:
            raise ShareTypeVariationNotFound(
                f"Unknown share type variation(s): {', '.join(missing_ids)}",
                field="entries",
                details={"share_type_variation": missing_ids},
            )
        return entries
