from typing import Any, TypedDict

from rest_framework import serializers

from apps.shared.query_params import IsoWeekBodyMixin

from ..constants import PURCHASE_DAY
from ..errors import (
    HarvestAlreadyDocumented,
    OfferGroupNotFound,
    PlotAlreadyExists,
    PlotFieldLocked,
    PurchaseAlreadyDocumented,
    PurchaseOfArticleNotPurchased,
    PurchaseWithoutSellerAlreadyDocumented,
    ShareTypeVariationNotFound,
    WasteAlreadyDocumented,
)
from ..models import (
    Forecast,
    Harvest,
    OfferGroup,
    Plot,
    Purchase,
    Reseller,
    ShareArticle,
    ShareTypeVariation,
    Waste,
)
from .serializers_mixin import (
    AUDIT_READONLY_FIELDS,
    FINALIZATION_READONLY_FIELDS,
    DeletableMixin,
    NameFieldMixin,
    ReadOnlyOnUpdateMixin,
    StorageFieldsMixin,
    UniqueConstraintErrorsMixin,
    changed_fields,
)


class _DecKwargs(TypedDict):
    """Shared ``DecimalField`` precision kwargs (see ``_DEC`` below)."""

    max_digits: int
    decimal_places: int


class PlotSerializer(
    UniqueConstraintErrorsMixin, DeletableMixin, serializers.ModelSerializer
):
    UNIQUE_CONSTRAINT_ERRORS = {
        "plot_unique_active_name": (
            PlotAlreadyExists,
            "An active plot with this name already exists; deactivate it first.",
        ),
    }

    class Meta:
        model = Plot
        fields = "__all__"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """A forecast shows its plot by name, so the name stays for as long as
        a forecast keeps the plot from being deleted."""
        attrs = super().validate(attrs)
        if (
            self.instance is not None
            and changed_fields(attrs, {"name": self.instance.name})
            and not self.get_can_be_deleted(self.instance)
        ):
            raise PlotFieldLocked(
                "The name can't change while forecasts use this plot.", field="name"
            )
        return attrs


class ForecastSerializer(
    IsoWeekBodyMixin, ReadOnlyOnUpdateMixin, NameFieldMixin, serializers.ModelSerializer
):
    NAME_FIELDS = ["share_article_name", "plot_name"]
    # The week's share contents link a forecast as the one of their article,
    # unit, size and week, so these stay as created.
    READ_ONLY_ON_UPDATE = ("share_article", "unit", "size", "year", "delivery_week")

    class Meta:
        model = Forecast
        fields = "__all__"
        # Forecasts are finalized through ``/bulk_finalize/``.
        read_only_fields = (
            *AUDIT_READONLY_FIELDS,
            *FINALIZATION_READONLY_FIELDS,
            # ``ForecastService`` persists neither column from a create/update
            # payload, so declaring them writable would advertise a write that
            # does nothing. Both stay serialized on output.
            "storage",
            "day_number",
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)

        # The link rows' foreign-key ids, not the linked objects: no route
        # prefetches the linked objects, so reaching through to one would cost
        # a query per link.
        for variation_rel in instance.forecastsharetypevariation_set.all():
            data[f"variation_{variation_rel.share_type_variation_id}"] = True

        for offer_group_rel in instance.forecastoffergroup_set.all():
            data[f"offer_group_{offer_group_rel.offer_group_id}"] = True

        return data

    def to_internal_value(self, data):
        """
        Handle incoming data with variation_ and offer_group_ fields
        """
        # Separate standard fields from dynamic fields
        standard_data = {}
        dynamic_data = {}

        for key, value in data.items():
            if key.startswith(("variation_", "offer_group_")):
                # Handle undefined/null values - treat as False
                if value is None or value == "undefined":
                    dynamic_data[key] = False
                elif isinstance(value, bool):
                    dynamic_data[key] = value
                elif isinstance(value, str):
                    dynamic_data[key] = value.lower() in ("true", "1", "yes", "on")
                else:
                    dynamic_data[key] = bool(value)
            else:
                standard_data[key] = value

        # Validate standard fields
        validated_data = super().to_internal_value(standard_data)

        # Add dynamic fields
        validated_data.update(dynamic_data)

        return validated_data

    def validate(self, data):
        """
        Custom validation for variation and offer group fields
        """
        data = super().validate(data)

        # Validate variation + offer-group ids unconditionally — a bogus id
        # must be rejected even when its flag is falsey (deselected). One
        # lookup per kind, since a payload carries a flag per variation.
        variation_ids = {
            key.removeprefix("variation_"): key
            for key in data
            if key.startswith("variation_")
        }
        if variation_ids:
            known = set(
                ShareTypeVariation.objects.filter(id__in=variation_ids).values_list(
                    "id", flat=True
                )
            )
            for variation_id, key in variation_ids.items():
                if variation_id not in known:
                    # Typed 404 with a stable code (matches the service-layer
                    # check + the sibling OfferGroupNotFound), instead of a
                    # generic 400 / a bare ValueError → 500.
                    raise ShareTypeVariationNotFound(
                        f"ShareTypeVariation with id {variation_id} does not exist",
                        field=key,
                        details={"variation_id": variation_id},
                    )

        offer_group_ids = {
            key.removeprefix("offer_group_"): key
            for key in data
            if key.startswith("offer_group_")
        }
        if offer_group_ids:
            known = set(
                OfferGroup.objects.filter(id__in=offer_group_ids).values_list(
                    "id", flat=True
                )
            )
            for offer_group_id, key in offer_group_ids.items():
                if offer_group_id not in known:
                    raise OfferGroupNotFound(
                        f"OfferGroup with id {offer_group_id} does not exist",
                        field=key,
                        details={"offer_group_id": offer_group_id},
                    )

        return data


# A new harvest or purchase landing on an empty planning placeholder fills it
# (``GenericDocumentationService.create_or_fill_placeholder``), so the
# placeholder is the row its uniqueness is checked as. A comment, not a
# docstring: the schema takes a serializer's description from the first
# docstring in its bases.
class _FillsPlaceholderMixin(UniqueConstraintErrorsMixin):
    def _unique_candidate(self, model, attrs):
        candidate = super()._unique_candidate(model, attrs)
        if getattr(self, "instance", None) is None:
            from ..services.documentation_service import GenericDocumentationService

            placeholder = GenericDocumentationService.empty_placeholder(model, attrs)
            if placeholder is not None:
                candidate.pk = placeholder.pk
                candidate._state.adding = False
        return candidate


class PurchaseSerializer(
    IsoWeekBodyMixin,
    _FillsPlaceholderMixin,
    StorageFieldsMixin,
    serializers.ModelSerializer,
):
    UNIQUE_CONSTRAINT_ERRORS = {
        "purchase_unique_year_week_day_article_unit_size_seller_storage": (
            PurchaseAlreadyDocumented,
            "This article in this unit and size is already documented as a "
            "purchase from this supplier for this week and storage.",
        ),
        "purchase_unique_no_seller_year_week_day_article_unit_size_storage": (
            PurchaseWithoutSellerAlreadyDocumented,
            "This article in this unit and size is already documented as a "
            "purchase without a supplier for this week and storage.",
        ),
    }

    # The share article's: a purchase carries its article's organic status.
    organic_status = serializers.ChoiceField(
        choices=ShareArticle.OrganicStatus.choices,
        source="share_article.organic_status",
        read_only=True,
    )

    class Meta:
        model = Purchase
        fields = "__all__"
        # ``created_by`` is stamped by ``PurchaseViewSet.create``.
        read_only_fields = AUDIT_READONLY_FIELDS
        # Uniqueness is checked by ``UniqueConstraintErrorsMixin``.
        validators: list = []

    def validate(self, attrs):
        if self.instance is None or "day_number" in attrs:
            # Purchases are weekly: each sits on the slot its plan uses, whatever
            # day a client sends. On another day it would never net against the
            # plan, and the stock would count both.
            attrs["day_number"] = PURCHASE_DAY
        article = attrs.get("share_article")
        # Checked only for a new purchase or a new article, so a purchase of an
        # article no longer marked as purchased stays editable.
        if (
            article is not None
            and not article.is_purchased
            and (self.instance is None or self.instance.share_article_id != article.pk)
        ):
            raise PurchaseOfArticleNotPurchased(
                "Only an article marked as purchased can be documented as a purchase.",
                field="share_article",
            )
        return super().validate(attrs)


class HarvestSerializer(
    IsoWeekBodyMixin,
    _FillsPlaceholderMixin,
    StorageFieldsMixin,
    serializers.ModelSerializer,
):
    UNIQUE_CONSTRAINT_ERRORS = {
        "harvest_unique_year_week_day_article_unit_size_storage": (
            HarvestAlreadyDocumented,
            "This article in this unit and size is already documented as "
            "harvest for this day and storage.",
        ),
    }

    class Meta:
        model = Harvest
        fields = "__all__"
        # Harvests are finalized through ``/bulk_finalize/``; ``created_by`` is
        # stamped by ``HarvestViewSet.create``.
        read_only_fields = (*AUDIT_READONLY_FIELDS, *FINALIZATION_READONLY_FIELDS)
        # Uniqueness is checked by ``UniqueConstraintErrorsMixin``.
        validators: list = []


class WasteSerializer(
    IsoWeekBodyMixin,
    UniqueConstraintErrorsMixin,
    StorageFieldsMixin,
    NameFieldMixin,
    serializers.ModelSerializer,
):
    NAME_FIELDS = ["share_article_name"]
    UNIQUE_CONSTRAINT_ERRORS = {
        "waste_unique_year_week_day_article_unit_size_storage": (
            WasteAlreadyDocumented,
            "This article in this unit and size is already documented as "
            "waste for this day and storage.",
        ),
    }

    class Meta:
        model = Waste
        fields = "__all__"
        # ``created_by`` is stamped by ``WasteViewSet.create``.
        read_only_fields = AUDIT_READONLY_FIELDS
        # Uniqueness is checked by ``UniqueConstraintErrorsMixin``.
        validators: list = []


class DocumentationAggregationItemSerializer(serializers.Serializer):
    """Single item in documentation aggregation response."""

    share_article_name = serializers.CharField()
    unit = serializers.CharField(help_text="Unit of measurement (kg, pieces, etc.)")
    size = serializers.CharField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=3)


class OrganicPurchaseSerializer(serializers.Serializer):
    """What was bought of one organic or in-conversion article in one ISO week
    from one seller, in one unit and size, summed over the storages. The
    seller's fields are null without a seller. The certificate is the one valid
    in that week; it may have no number, which isn't a missing certificate."""

    year = serializers.IntegerField()
    delivery_week = serializers.IntegerField()
    share_article_name = serializers.CharField()
    organic_status = serializers.ChoiceField(choices=ShareArticle.OrganicStatus.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    unit = serializers.CharField()
    size = serializers.CharField()
    seller_name = serializers.CharField(allow_null=True)
    organic_control_number = serializers.CharField(allow_null=True)
    organic_certificate_number = serializers.CharField(allow_null=True)
    organic_certificate_missing = serializers.BooleanField()


class PurchaseBulkSetAsExpectedItemSerializer(IsoWeekBodyMixin):
    id = serializers.CharField()
    # The query-param catalogue's bounds: the week is checked against the
    # read-only rule, which needs a real ISO week.
    year = serializers.IntegerField(min_value=1900, max_value=2100)
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    # The amount lands on a 2dp ``DecimalField``; taking it as a Decimal keeps
    # the stored value off the binary-float path.
    theoretical_purchase_amount = serializers.DecimalField(
        max_digits=10, decimal_places=2
    )
    theoretical_purchase_unit = serializers.CharField()
    theoretical_purchase_size = serializers.CharField()
    storage = serializers.CharField()
    # The selected row's seller (null for a row without one). Left out, the
    # slot's emptiest row is taken, whoever its seller is.
    seller = serializers.PrimaryKeyRelatedField(
        queryset=Reseller.objects.all(), required=False, allow_null=True
    )


class PurchaseBulkSetAsExpectedRequestSerializer(serializers.Serializer):
    selectedData = serializers.ListField(
        child=PurchaseBulkSetAsExpectedItemSerializer()
    )


class PurchaseBoughtElsewhereSerializer(serializers.Serializer):
    share_article_name = serializers.CharField()
    seller_name = serializers.CharField(
        allow_null=True, help_text="Null for a purchase without a supplier."
    )


class PurchaseBulkSetAsExpectedResponseSerializer(serializers.Serializer):
    bought_elsewhere = PurchaseBoughtElsewhereSerializer(many=True)


class HarvestBulkSetAsExpectedItemSerializer(IsoWeekBodyMixin):
    """Mirrors ``DocumentationSummaryService.bulk_set_as_expected`` —
    ``id`` is the share-article id of the summary row."""

    id = serializers.CharField()
    # The query-param catalogue's bounds: the week is checked against the
    # read-only rule, which needs a real ISO week.
    year = serializers.IntegerField(min_value=1900, max_value=2100)
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    day_number = serializers.IntegerField(min_value=0, max_value=6)
    # The amount lands on a 2dp ``DecimalField``; taking it as a Decimal keeps
    # the stored value off the binary-float path.
    theoretical_harvest_amount = serializers.DecimalField(
        max_digits=10, decimal_places=2
    )
    theoretical_harvest_unit = serializers.CharField()
    theoretical_harvest_size = serializers.CharField()
    storage = serializers.CharField()


class HarvestBulkSetAsExpectedRequestSerializer(serializers.Serializer):
    selectedData = serializers.ListField(child=HarvestBulkSetAsExpectedItemSerializer())


class DocumentationSummaryRowSerializer(serializers.Serializer):
    """Response shape of a ``DocumentationSummaryService.get_summary()`` row (and
    the create/update echoes via ``_summary_echo_response``).

    Schema-only: the view returns the service dict directly; this types the
    stable + per-model union fields so the generated client isn't ``any``.

    A row is one of four model variants (harvest / purchase / washamount /
    cleanamount), so the per-model amount fields are all optional — a given row
    carries only its model's set. The actual ``amount`` is a ``DecimalField``
    (rendered as a string); the computed theoretical / additional sums are
    floats (rendered as numbers). The two seeded harvest storages also add
    ``storage_<id>`` boolean keys with auto-generated ids — not statically
    declarable, read by iterating the storages on the frontend.
    """

    # A plain dict here infers as ``dict[str, int]``, which tells a type checker
    # nothing about WHICH keys are supplied — so it checks ``int`` against every
    # ``DecimalField`` parameter and reports ~10 bogus errors per call site.
    # ``_DecKwargs`` names the keys, so the splat below resolves exactly.
    _DEC: _DecKwargs = {"max_digits": 12, "decimal_places": 3}

    # ---- stable identity ----
    id = serializers.CharField()
    share_article = serializers.CharField(allow_null=True)
    share_article_name = serializers.CharField()
    unit = serializers.CharField()
    size = serializers.CharField()
    note = serializers.CharField(allow_blank=True)
    theoretical_id = serializers.CharField(allow_null=True)
    additional_id = serializers.CharField(allow_null=True)

    # ---- per-model amounts (only the row's model set is present) ----
    harvest_amount = serializers.DecimalField(**_DEC, required=False, allow_null=True)
    purchase_amount = serializers.DecimalField(**_DEC, required=False, allow_null=True)
    washamount_amount = serializers.DecimalField(
        **_DEC, required=False, allow_null=True
    )
    cleanamount_amount = serializers.DecimalField(
        **_DEC, required=False, allow_null=True
    )
    theoretical_harvest_amount = serializers.FloatField(required=False, allow_null=True)
    theoretical_purchase_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    theoretical_washamount_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    theoretical_cleanamount_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_harvest_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_purchase_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_washamount_amount = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_cleanamount_amount = serializers.FloatField(
        required=False, allow_null=True
    )

    # ---- forecast / stock ----
    forecast_plot_name = serializers.CharField(allow_null=True)
    forecast_bed_number = serializers.IntegerField(allow_null=True)
    forecast_note = serializers.CharField(allow_null=True)
    theoretical_current_stock = serializers.FloatField(allow_null=True)

    # ---- per-pu / crate / seller / price ----
    amount_per_pu = serializers.DecimalField(**_DEC, allow_null=True)
    harvesting_crate = serializers.CharField(allow_null=True)
    harvesting_crate_name = serializers.CharField(allow_null=True)
    seller = serializers.CharField(allow_null=True)
    seller_name = serializers.CharField(allow_null=True)
    price_per_unit = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True
    )
    # Purchase-only (None for other models): the share article's organic status.
    organic_status = serializers.CharField(required=False, allow_null=True)
    organic_certificate_missing = serializers.BooleanField(
        required=False,
        help_text=(
            "Purchase-only: the status is organic or in conversion, but the "
            "seller holds no organic certificate valid in the delivery week."
        ),
    )

    # ---- harvest-only extras (present only when model == "harvest") ----
    theoretical_harvest_amount_share_content = serializers.FloatField(
        required=False, allow_null=True
    )
    theoretical_harvest_amount_order_content = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_harvest_amount_share_content = serializers.FloatField(
        required=False, allow_null=True
    )
    additional_theoretical_harvest_amount_order_content = serializers.FloatField(
        required=False, allow_null=True
    )
    theoretical_current_stock_share_content = serializers.FloatField(
        required=False, allow_null=True
    )
    theoretical_current_stock_order_content = serializers.FloatField(
        required=False, allow_null=True
    )
    is_finalized = serializers.BooleanField(required=False, allow_null=True)


class ForecastRowSerializer(serializers.Serializer):
    """Response shape of a ``ForecastService.get_forecasts_with_relations()`` row
    (the flattened forecast dicts returned by ``ForecastViewSet.list`` when both
    ``?year=`` and ``?delivery_week=`` are provided).

    Schema-only: the view returns the service dict directly; this types the
    stable keys so the generated client isn't ``any``.

    The service also adds per-relation ``variation_<id>`` and ``offer_group_<id>``
    boolean keys with auto-generated ids — not statically declarable, read by
    iterating the variations / offer groups on the frontend.
    """

    id = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=3, allow_null=True)
    bed_number = serializers.IntegerField(allow_null=True)
    delivery_week = serializers.IntegerField()
    for_all_harvest_shares = serializers.BooleanField()
    for_all_harvest_shares_fruit = serializers.BooleanField()
    for_all_markets = serializers.BooleanField()
    for_all_resellers = serializers.BooleanField()
    note = serializers.CharField(allow_null=True, allow_blank=True)
    plot = serializers.CharField(allow_null=True)
    plot_name = serializers.CharField(allow_blank=True)
    share_article = serializers.CharField()
    share_article_name = serializers.CharField()
    size = serializers.CharField()
    unit = serializers.CharField()
    year = serializers.IntegerField()
    is_finalized = serializers.BooleanField()


class AdditionalTheoreticalAmountRequestSerializer(IsoWeekBodyMixin):
    """Body of the two additional-theoretical-amount actions.

    ``model`` is not declared here: it is the discriminator that picks the
    documentation model before this runs, and it keeps its own error code.
    These are the row fields ``DocumentationSummaryService`` consumes — they
    reach ORM lookups and model writes directly, so they are typed before the
    service sees them.

    The identity fields (``year``, ``delivery_week``, ``share_article``) are
    required on create and optional on update, which reads them from the
    stored row — instantiate with ``partial=True`` there. Absent keys stay
    absent from ``validated_data``: the update path distinguishes "amount was
    not sent" from "amount was set to 0", so a default would overwrite a
    figure the caller never touched.
    """

    # Matches the ``year`` / ``delivery_week`` / ``day_number`` bounds in the
    # query-param catalogue, so the same value is accepted in a body and in a
    # query string.
    year = serializers.IntegerField(min_value=1900, max_value=2100)
    delivery_week = serializers.IntegerField(min_value=1, max_value=53)
    day_number = serializers.IntegerField(
        min_value=0, max_value=6, required=False, allow_null=True
    )

    # FK ids stay strings: the service looks the rows up by id, and the
    # CharField primary keys make a model instance the wrong thing to pass.
    share_article = serializers.CharField()
    seller = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    harvesting_crate = serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )

    unit = serializers.CharField(required=False, allow_blank=True)
    size = serializers.CharField(required=False, allow_blank=True)
    note = serializers.CharField(required=False, allow_null=True, allow_blank=True)

    # Precision mirrors the columns written: the documentation amounts are
    # ``DecimalField(10, 2)``, ``Harvest.amount_per_pu`` is ``(7, 3)``.
    amount = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    # Harvest splits its additional amount into a share-content and an
    # order-content entry; every other model carries the single ``amount``.
    amount_share_content = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    amount_order_content = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    amount_per_pu = serializers.DecimalField(
        max_digits=7, decimal_places=3, required=False, allow_null=True
    )
