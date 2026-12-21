from django.db.models import Max
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from ..errors import SharesDeliveryDayToursReducedWhileInUse
from ..models import (
    DeliveryStationDay,
    OrdersDeliveryDay,
    PaymentCycle,
    SharesDeliveryDay,
    Subscription,
)
from ..utils.deletion_utils import bulk_deletable_pks, can_delete_instance
from .serializers_mixin import DeletableMixin


class _DeliveryStationEntrySerializer(serializers.Serializer):
    """Shape of one entry in `SharesDeliveryDaySerializer.delivery_stations`.

    Defined as a Serializer (not a TypedDict) so drf-spectacular emits a
    proper OpenAPI schema for the list items.
    """

    id = serializers.CharField()
    short_name = serializers.CharField()
    tour_number = serializers.IntegerField(allow_null=True)
    stop_order = serializers.IntegerField(allow_null=True)


class _UsedToursField(serializers.ListField):
    """The distinct tour numbers of a delivery day's station days.

    Only present with ``need_info_on_tours``, which annotates the queryset;
    without the annotation the key is left out of the row, and the schema
    lists it as optional (``core.openapi.SOMETIMES_ABSENT_FIELDS``). With it, a
    day without station days carries null.
    """

    def get_attribute(self, instance):
        if not hasattr(instance, "used_tours"):
            raise serializers.SkipField()
        return super().get_attribute(instance)


class SharesDeliveryDayListSerializer(serializers.ListSerializer):
    """Bulk-precomputes ``can_be_deleted`` for the delivery-day list.

    The per-instance path runs ``can_delete_instance`` (a reverse-relation walk)
    PLUS one ``Subscription`` 2-hop ``.exists()`` per row — an O(N) N+1 on the
    list endpoint. This collapses both to a fixed number of queries: one
    ``bulk_deletable_pks`` pass plus ONE ``Subscription`` query for the page.
    Falls back to the child's per-instance path when ``bulk_deletable_pks``
    reports it can't batch a relation, so behaviour stays identical.
    """

    _deletable_pks: set | None = None
    _bulk_failed: bool = False
    _subscription_in_use_day_ids: set | None = None

    def to_representation(self, data):
        instances = list(data)
        if instances:
            self._compute_bulk(instances)
        return super().to_representation(instances)

    def _compute_bulk(self, instances: list) -> None:
        pks = [obj.pk for obj in instances]
        deletable, failed = bulk_deletable_pks(
            SharesDeliveryDay,
            pks,
            exclude_models=list(getattr(self.child, "deletable_exclude", ())),
        )
        self._bulk_failed = failed
        if not failed:
            self._deletable_pks = deletable
        # 2-hop usage the deletion helper can't see: Subscription
        # .default_delivery_station_day -> DeliveryStationDay -> delivery_day.
        # One query for the whole page (default_delivery_station_day is nullable,
        # so NULL rows simply don't match).
        self._subscription_in_use_day_ids = set(
            Subscription.objects.filter(
                default_delivery_station_day__delivery_day_id__in=pks
            ).values_list("default_delivery_station_day__delivery_day_id", flat=True)
        )


class SharesDeliveryDaySerializer(serializers.ModelSerializer):
    # The day's own station days go with it: neither the flag nor the delete's
    # own check counts them (the delete checks what points at them instead).
    deletable_exclude = ("DeliveryStationDay",)
    can_be_deleted = serializers.SerializerMethodField()
    delivery_stations = serializers.SerializerMethodField()
    used_tours = _UsedToursField(
        child=serializers.IntegerField(),
        read_only=True,
        required=False,
        allow_null=True,
    )

    @extend_schema_field(_DeliveryStationEntrySerializer(many=True))
    def get_delivery_stations(self, obj):
        if hasattr(obj, "active_delivery_stations"):
            return [
                {
                    "id": station.delivery_station.id,
                    "short_name": station.delivery_station.short_name,
                    "tour_number": station.tour_number,
                    "stop_order": station.stop_order,
                }
                for station in obj.active_delivery_stations
            ]
        return []

    def get_can_be_deleted(self, obj) -> bool:
        """Check if this instance can be deleted.

        On the LIST path, read the parent ListSerializer's bulk-precomputed sets
        (one batch + one Subscription query for the whole page). The detail /
        create / update path (no list parent, or a bulk-batch failure) falls
        through to the per-instance check — identical result.
        """
        parent = self.parent
        if (
            isinstance(parent, SharesDeliveryDayListSerializer)
            and not parent._bulk_failed
            and parent._deletable_pks is not None
            and parent._subscription_in_use_day_ids is not None
        ):
            return (
                obj.pk in parent._deletable_pks
                and obj.pk not in parent._subscription_in_use_day_ids
            )

        can_delete, _ = can_delete_instance(
            obj, exclude_models=list(self.deletable_exclude), include_hidden=True
        )
        if not can_delete:
            return False

        # Additional check: subscriptions using this delivery day
        has_subscriptions = Subscription.objects.filter(
            default_delivery_station_day__delivery_day=obj
        ).exists()

        return not has_subscriptions

    class Meta:
        model = SharesDeliveryDay
        fields = "__all__"
        # List path bulk-precomputes deletability (one batch per reverse
        # relation + one Subscription query) instead of per-row N+1.
        list_serializer_class = SharesDeliveryDayListSerializer

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # The number of tours is the columns the tours page offers, so it may
        # not be lowered below a tour the day's stations sit on today or later.
        # An unchanged or raised count passes even when the stations sit on
        # more tours: the table sends it back with every edit of the row. An
        # empty count is read as one tour everywhere, so it counts as one here.
        if self.instance is not None and "number_of_tours" in attrs:
            new_tours = attrs["number_of_tours"] or 1
            current_tours = self.instance.number_of_tours or 1
            if new_tours < current_tours:
                highest_tour = (
                    DeliveryStationDay.current.active_at_date_or_future(
                        timezone.localdate()
                    )
                    .filter(delivery_day=self.instance)
                    .aggregate(highest=Max("tour_number"))["highest"]
                )
                if highest_tour is not None and new_tours < highest_tour:
                    raise SharesDeliveryDayToursReducedWhileInUse(
                        current_tours=current_tours,
                        new_tours=new_tours,
                        highest_tour=highest_tour,
                    )
        return attrs


class OrdersDeliveryDaySerializer(DeletableMixin, serializers.ModelSerializer):
    class Meta:
        model = OrdersDeliveryDay
        fields = "__all__"


class PaymentCycleSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentCycle
        fields = "__all__"
