from __future__ import annotations

import logging
from copy import copy
from datetime import date
from typing import Any

from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone
from drf_spectacular.utils import (
    extend_schema,
    inline_serializer,
)
from isoweek import Week
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsStaff,
    IsStaffOrMember,
    RolePermissionsMixin,
    has_any_role,
)
from apps.authz.scoping import enforce_owner
from apps.shared.host_capabilities import host_capabilities
from apps.shared.iso_week_filters import iso_week_bound
from core.serializers import ErrorResponseSerializer

from ..errors import (
    DeliveryDayNotFound,
    DeliveryDayValidFromInPast,
    DeliveryDayValidFromMoveIntoPast,
    DeliveryExceptionPeriodLocked,
    DeliveryStationDayInUse,
    DeliveryStationDayReferenced,
    DeliveryStationDayShorteningStrandsChildren,
    DeliveryStationDayStartMoveStrandsChildren,
)
from ..models import (
    DeliveryExceptionPeriod,
    DeliveryStation,
    DeliveryStationDay,
    ShareDelivery,
    SharesDeliveryDay,
    Subscription,
)
from ..schemas import catalogue_param
from ..serializers import (
    DeliveryExceptionPeriodSerializer,
    DeliveryStationDaySerializer,
    DeliveryStationSerializer,
    DeliveryTourResponseSerializer,
    DeliveryToursUpdateSerializer,
)
from ..services import ResellerAndDeliveryStationService
from ..services.delivery_day_windows import (
    refuse_end_after_delivery_day,
    refuse_start_before_delivery_day,
    refuse_successor_this_week,
    stranded_after,
    stranded_before,
)
from ..services.delivery_exceptions import (
    resync_delivery_exception,
)
from ..services.delivery_tours import tour_plan, update_tours
from ..services.imported_demand_release import release_imported_demand_after
from ..services.onboarding_policy import onboarding_mode_enabled
from ..services.station_day_planning import plan_newly_covered_weeks
from ..services.station_day_succession import (
    inherited_tour_placement,
    migrate_succession_children,
)
from ..services.subscription_term import subscriptions_running_on
from ..utils import get_contact_annotations
from ..utils.iso_week_utils import previous_monday, weeks_in_range
from ..utils.lookup import get_or_404
from ..utils.query_params import validate_query_params
from .base_viewsets import CanBeDeletedDestroyMixin

logger = logging.getLogger(__name__)


# Contact fields whose rewrite needs a fresh identity proof.
_STEP_UP_CONTACT_FIELDS = ("iban",)


def _payload_sets_a_step_up_field(request: Request | None) -> bool:
    """True when the write body puts a non-empty value on a gated contact field.

    An empty string or ``null`` sets no bank account, so it is not a value the
    step-up challenge is there to protect.
    """
    data = getattr(request, "data", None) or {}
    return any(str(data.get(field) or "").strip() for field in _STEP_UP_CONTACT_FIELDS)


def _station_days_running(
    on_date: date | None, from_date: date | None
) -> QuerySet[DeliveryStationDay]:
    """The station-days running on ``on_date``, or on ``from_date`` or later;
    every one without either."""
    if on_date is not None:
        return DeliveryStationDay.current.active_at_date(on_date)
    if from_date is not None:
        return DeliveryStationDay.current.active_at_date_or_future(from_date)
    return DeliveryStationDay.objects.all()


def _subscribed_station_ids(member):
    """The stations a member collects from — the default station of every
    subscription still running today, a cancelled one until it ends.

    ``default_delivery_station_day`` has ``related_name="+"`` (no reverse
    accessor), so this filters FORWARD from Subscription into a distinct
    station-id subquery rather than reverse-joining, which also keeps a
    caller's queryset free of row multiplication.
    """
    return (
        subscriptions_running_on(timezone.localdate())
        .filter(member=member, default_delivery_station_day__isnull=False)
        .values_list("default_delivery_station_day__delivery_station", flat=True)
        .distinct()
    )


class DeliveryStationViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    # Members may READ delivery stations (their own page's stations card shows
    # pickup info / messenger link / map). Writes stay office-only.
    read_permission = IsStaffOrMember
    write_permission = IsOffice
    serializer_class = DeliveryStationSerializer

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.service = ResellerAndDeliveryStationService()

    def get_permissions(self):
        from apps.accounts.permissions import requires_step_up_for_fields

        # A station writes through to its ContactEntity, the same row a linked
        # reseller shares — so rewriting the IBAN here redirects money just as
        # it does on the reseller, and trips the same step-up modal. Every
        # other station edit passes unprompted. On an update the gate compares
        # the submitted value with the stored one, so an unchanged IBAN is
        # free; a create has nothing to compare against and the gate there
        # fires on the key alone, so it is only attached when the payload
        # carries an actual bank account — a blank or null ``iban`` sets none.
        permissions = super().get_permissions()
        if self.action in {"update", "partial_update"} or (
            self.action == "create" and _payload_sets_a_step_up_field(self.request)
        ):
            permissions.append(requires_step_up_for_fields(*_STEP_UP_CONTACT_FIELDS)())
        return permissions

    def get_serializer_context(self):
        """Tell the serializer which stations this caller collects from.

        Staff read every station's operational block (door code, host's direct
        line); a member gets it only for their own stops. The serializer can't
        determine that per row without a query each, so resolve the whole set
        once — and only for non-staff callers, since staff never consult it.
        """
        context = super().get_serializer_context()
        request = self.request
        if not has_any_role(request, *IsStaff.required_roles):
            member = getattr(request.user, "member_profile", None)
            context["own_station_ids"] = (
                frozenset(_subscribed_station_ids(member)) if member else frozenset()
            )
        return context

    @extend_schema(
        parameters=[
            catalogue_param("is_active"),
            catalogue_param("delivery_day", required=False),
            catalogue_param(
                "active_at_date",
                description=(
                    "Only stations with a station-day running on this date; with "
                    "delivery_day, one on that day."
                ),
            ),
            catalogue_param(
                "active_at_date_or_future",
                description=(
                    "Only stations with a station-day running on this date or "
                    "starting later; with delivery_day, one on that day."
                ),
            ),
            catalogue_param("member", required=False),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[DeliveryStation]:
        # drf-spectacular sets ``swagger_fake_view`` while introspecting
        # the URL conf to build the OpenAPI schema. That introspection
        # runs on the public schema where tenant tables like
        # ``commissioning_sharesdeliveryday`` don't exist, so the
        # contact-annotation join below would crash. Returning an empty
        # queryset is the documented opt-out; the serializer class still
        # gets discovered via ``self.serializer_class``.
        if getattr(self, "swagger_fake_view", False):
            return DeliveryStation.objects.none()

        # ``linked_reseller`` (forward OneToOne) is dereferenced per row by
        # ``DeliveryStationSerializer.get_linked_reseller_can_be_deleted``;
        # select_related it so that access is query-free (otherwise it's an
        # extra query per station). Deletability itself is bulk-precomputed
        # by ``DeliveryStationListSerializer`` — locked by
        # apps/commissioning/tests/tests_viewsets/test_delivery_station_query_count.py.
        queryset = DeliveryStation.objects.select_related(
            "contact", "linked_reseller"
        ).annotate(**get_contact_annotations())
        # What follows are the list page's filters. A detail route and the
        # re-read after a write reach this method too, and must not be narrowed
        # by a query param that happens to be on the URL.
        if self.action != "list":
            return queryset

        params = validate_query_params(
            self.request,
            optional=[
                "is_active",
                "delivery_day",
                "active_at_date",
                "active_at_date_or_future",
                "member",
            ],
        )
        is_active = params["is_active"]
        delivery_day = params["delivery_day"]
        running_on = params["active_at_date"]
        running_from = params["active_at_date_or_future"]
        member = params["member"]
        # A non-staff member may only scope to their OWN stations — reject a
        # crafted ?member=<other id> so the member↔station association can't be
        # read cross-member. Staff (office/admin/…) bypass and may target anyone.
        # No ``member`` param = the plain (member-visible) station catalogue, so
        # only enforce when one is supplied.
        if member is not None:
            enforce_owner(
                self.request,
                member,
                user_attr="member_profile",
                privileged_roles=IsStaff.required_roles,
            )

        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)

        if delivery_day is not None or running_on or running_from:
            station_days = _station_days_running(running_on, running_from)
            if delivery_day is not None:
                station_days = station_days.filter(delivery_day=delivery_day)
            queryset = queryset.filter(
                id__in=station_days.values("delivery_station_id")
            )

        # Scope to the stations the member is subscribed to.
        if member is not None:
            queryset = queryset.filter(id__in=_subscribed_station_ids(member))

        return queryset

    @extend_schema(
        description="Create a delivery station with optional linked contact/reseller."
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        delivery_station = self.service.create_delivery_station(
            serializer.validated_data
        )
        updated_instance = self.get_queryset().get(pk=delivery_station.pk)
        response_serializer = self.get_serializer(updated_instance)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        description="Update a delivery station and its linked contact/reseller."
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        updated_instance = self.service.update_delivery_station(
            instance, serializer.validated_data
        )
        annotated_instance = self.get_queryset().get(pk=updated_instance.pk)
        response_serializer = self.get_serializer(annotated_instance)
        return Response(response_serializer.data)

    @extend_schema(
        description="Delete a delivery station, cleaning up orphaned contacts/resellers.",
        responses={204: None, 409: ErrorResponseSerializer},
    )
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()
        self.service.delete_delivery_station(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeliveryToursViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """ViewSet for managing delivery tour orders and positions."""

    read_permission = IsStaff
    write_permission = IsOffice
    # Pure ViewSet — every @action below has its own @extend_schema.
    # Class-level placeholder silences spectacular's "unable to guess
    # serializer" warning without affecting the actual schema.
    serializer_class = DeliveryTourResponseSerializer

    @extend_schema(
        parameters=[
            catalogue_param("delivery_day", required=True),
        ],
        responses=DeliveryTourResponseSerializer(many=True),
        description=(
            "Get the delivery tours of a delivery day from next week on, grouped "
            "by tour number."
        ),
    )
    def list(self, request: Request) -> Response:
        params = validate_query_params(request, required=["delivery_day"])
        # Serialize through the declared serializer so the response is enforced
        # against the documented schema rather than shipping raw dicts.
        serializer = DeliveryTourResponseSerializer(
            tour_plan(params["delivery_day"]), many=True
        )
        return Response(serializer.data)

    @extend_schema(
        request=DeliveryToursUpdateSerializer,
        responses={
            200: inline_serializer(
                name="UpdateToursResponse",
                fields={"message": drf_serializers.CharField()},
            ),
            400: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
        description=(
            "Replace a delivery day's tour plan from next week on. Weeks up to "
            "this one keep their tours."
        ),
    )
    @action(detail=False, methods=["post"])
    def update_tours(self, request: Request) -> Response:
        serializer = DeliveryToursUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        delivery_day_id: str = data["delivery_day"]
        tours: list[dict[str, Any]] = data["tours"]

        shares_delivery_day = get_or_404(
            SharesDeliveryDay,
            delivery_day_id,
            "Delivery day",
            error_cls=DeliveryDayNotFound,
        )
        update_tours(shares_delivery_day, tours)

        return Response(
            {"message": "Tours updated successfully"},
            status=status.HTTP_200_OK,
        )


def _bound_station_day(serializer: Any) -> DeliveryStationDay:
    """The station-day a BOUND serializer is updating.

    DRF types ``BaseSerializer.instance`` as ``Any | None`` because one
    serializer class serves both create (unbound) and update (bound).
    ``perform_update`` only ever runs bound, so the read is safe — taken once
    here, typed, instead of at every attribute access below.
    """
    return serializer.instance


class DeliveryStationDayViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    # Members read this to pick their delivery station + day combo in
    # the subscription flow on their MemberDetail page. Write stays
    # office-only (the schedule itself is configured by staff).
    read_permission = IsStaffOrMember
    write_permission = IsOffice
    # Public registration wizard lists pickup stations + days (name, address,
    # coords, advisory capacity) to prospective anonymous members. LIST only —
    # retrieve/write stay member/office-gated. No PII beyond public pickup info.
    public_read_actions = frozenset({"list"})
    serializer_class = DeliveryStationDaySerializer
    not_deletable_error = DeliveryStationDayReferenced

    @transaction.atomic
    def perform_create(self, serializer: DeliveryStationDaySerializer) -> None:
        valid_from = serializer.validated_data["valid_from"]
        today = timezone.localdate()
        if valid_from < today:
            raise DeliveryDayValidFromInPast(
                "Cannot create a station-day with valid_from in the past.",
                field="valid_from",
            )
        refuse_successor_this_week(DeliveryStationDay, serializer.validated_data)

        # A station-day lives inside its delivery day's window (the same rule
        # perform_update applies to a move): outside it, it would be active on
        # weeks the day does not run. Enforced here too because the office
        # picker bounds the date at today only — and once the row is saved the
        # office UI locks both fields, so an out-of-window row could not be
        # repaired from there.
        delivery_day = serializer.validated_data["delivery_day"]
        label = f"{serializer.validated_data.get('delivery_station')} - {delivery_day}"
        refuse_start_before_delivery_day(label, delivery_day, valid_from)
        refuse_end_after_delivery_day(
            label,
            delivery_day,
            valid_from,
            serializer.validated_data.get("valid_until"),
        )

        # A successor of the station's row on the day keeps its tour stop
        # unless the request places it itself.
        placement = (
            {}
            if {"tour_number", "stop_order"} & serializer.validated_data.keys()
            else inherited_tour_placement(
                serializer.validated_data["delivery_station"].id,
                delivery_day.id,
                valid_from,
            )
        )
        # Read before the save, which closes it: the weeks it covered are
        # planned already, the others the station joins get their contents.
        predecessor = DeliveryStationDay.objects.filter(
            delivery_station=serializer.validated_data["delivery_station"],
            delivery_day=delivery_day,
            valid_until__isnull=True,
        ).first()
        station_day = serializer.save(**placement)
        plan_newly_covered_weeks(station_day, before=predecessor)

        # Creating a station-day for an EXISTING (station, day) pair runs
        # TimeBoundMixin.handle_succession, which CLOSES the open predecessor at
        # valid_from-1 — but nothing re-points the future ShareDeliveries /
        # CapacityReservations already materialized against it. Occupancy is
        # strictly delivery_station_day_id-keyed, so a stranded row would count
        # under the closed id while the new DSD shows the slot free (over-book).
        # Migrate post-boundary children onto the per-week-active successor.
        migrate_succession_children(station_day, valid_from)

    @transaction.atomic
    def perform_update(self, serializer: DeliveryStationDaySerializer) -> None:
        # Mirror the SharesDeliveryDay guard for station-days: a standalone
        # close/shorten via a direct
        # PATCH would strand this DSD's future ShareDeliveries / CapacityReservations
        # — the create/succession path migrates them (perform_create above), a bare
        # close does not. Block it; the office should succeed via a NEW station-day.
        # (In perform_update, not clean(), because the create path closes the
        # predecessor via handle_succession→save()→clean() BEFORE the migration
        # runs — guarding clean() would break legitimate succession.)
        instance = _bound_station_day(serializer)
        new_valid_until = serializer.validated_data.get(
            "valid_until", instance.valid_until
        )
        is_closing_or_shortening = new_valid_until is not None and (
            instance.valid_until is None or new_valid_until < instance.valid_until
        )
        if is_closing_or_shortening:
            if not host_capabilities()["manual_share_import"]:
                release_imported_demand_after(
                    new_valid_until, delivery_station_day_id=instance.pk
                )
            stranded = stranded_after(instance, new_valid_until)
            if stranded:
                raise DeliveryStationDayShorteningStrandsChildren(
                    station_day=str(instance),
                    new_valid_until=new_valid_until,
                    stranded_count=stranded,
                )

        # Moving the start into a past week re-opens weeks that have already
        # been delivered and billed, so it is refused — except while the tenant
        # is onboarding, where the office enters a pickup schedule that has been
        # running on paper for a while. The flag is read here rather than in the
        # model: recomputes must keep behaving the same when it flips. Only a
        # CHANGED start is judged, so editing the capacity or the pickup times
        # of a long-running row stays possible.
        current_valid_from = instance.valid_from
        new_valid_from = serializer.validated_data.get("valid_from", current_valid_from)
        if (
            new_valid_from != current_valid_from
            and new_valid_from < previous_monday(timezone.localdate())
            and not onboarding_mode_enabled()
        ):
            raise DeliveryDayValidFromMoveIntoPast(
                "Cannot move a station-day's valid_from into a past week.",
                field="valid_from",
            )

        # A station-day lives inside its delivery day's window: outside it, it
        # would be active on weeks the day does not run. The no-overlap check is
        # scoped to (station, delivery_day), so a row moved earlier can shadow a
        # sibling on an OLDER delivery-day row without tripping it. Judged only
        # when the request moves the start or the end outward or repoints the
        # day, in every mode — an already-out-of-window historical row stays
        # editable.
        delivery_day = serializer.validated_data.get(
            "delivery_day", instance.delivery_day
        )
        moved = (
            delivery_day.pk != instance.delivery_day_id
            or new_valid_from != current_valid_from
        )
        end_widened = (
            new_valid_until != instance.valid_until and not is_closing_or_shortening
        )
        if moved:
            refuse_start_before_delivery_day(
                str(instance), delivery_day, new_valid_from
            )
        if moved or end_widened:
            refuse_end_after_delivery_day(
                str(instance), delivery_day, new_valid_from, new_valid_until
            )

        # Mirror at the other end of the window: moving valid_from LATER leaves
        # what lies before the new start with no station-day covering it. It
        # keeps pointing at this row (the migration runs only on the
        # create/succession path), so it is orphaned rather than re-homed.
        # Moving the start EARLIER only widens the window, in every mode.
        if new_valid_from > current_valid_from:
            stranded = stranded_before(instance, new_valid_from)
            if stranded:
                raise DeliveryStationDayStartMoveStrandsChildren(
                    station_day=str(instance),
                    new_valid_from=new_valid_from,
                    stranded_count=stranded,
                )

        # A row moved to another pair covers none of that pair's weeks yet.
        # Copied, because the save changes the instance.
        station = serializer.validated_data.get(
            "delivery_station", instance.delivery_station
        )
        same_pair = (station.pk, delivery_day.pk) == (
            instance.delivery_station_id,
            instance.delivery_day_id,
        )
        before = copy(instance) if same_pair else None
        serializer.save()
        if moved or end_widened or not same_pair:
            plan_newly_covered_weeks(instance, before=before)

    def refuse_if_not_deletable(self, instance: DeliveryStationDay) -> None:
        # ShareDelivery.delivery_station_day CASCADEs — deleting a used pickup
        # day would silently wipe the deliveries that back billing/history with
        # no recompute. Refused first, naming the deliveries (mirrors the
        # close/shorten guard in perform_update, which blocks the milder op).
        delivery_count = ShareDelivery.objects.filter(
            delivery_station_day=instance
        ).count()
        if delivery_count:
            raise DeliveryStationDayInUse(
                station_day=str(instance), delivery_count=delivery_count
            )
        super().refuse_if_not_deletable(instance)

    @extend_schema(
        parameters=[
            catalogue_param("active_at_date"),
            catalogue_param("active_at_date_or_future"),
            catalogue_param("delivery_station"),
            catalogue_param("delivery_day", required=False),
            catalogue_param("member", required=False),
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param(
                "num_weeks",
                required=False,
                description="Number of weeks to return capacity for (default: 52)",
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[DeliveryStationDay]:
        params = validate_query_params(
            self.request,
            optional=[
                "active_at_date",
                "active_at_date_or_future",
                "delivery_station",
                "delivery_day",
                "member",
            ],
        )
        active_at_date = params["active_at_date"]
        active_at_date_or_future = params["active_at_date_or_future"]
        delivery_station = params["delivery_station"]
        delivery_day = params["delivery_day"]
        member = params["member"]

        if self.action == "list":
            # The capacity window (year / delivery_week / num_weeks) is read by
            # the SERIALIZER, once per row. On a week with no rows nothing ever
            # looks at it, so a malformed value passes silently there while the
            # same call against a populated week 400s. Validate it here, where
            # the answer doesn't depend on how many rows come back.
            validate_query_params(
                self.request, optional=["year", "delivery_week", "num_weeks"]
            )
        # A non-staff member may only scope to their OWN station-days — reject a
        # crafted ?member=<other id>. Staff bypass. ``member is None`` (the
        # subscription-selector's "list all station-days" call) is allowed.
        if member is not None:
            enforce_owner(
                self.request,
                member,
                user_attr="member_profile",
                privileged_roles=IsStaff.required_roles,
            )

        _select = ("delivery_station", "delivery_day", "delivery_station__contact")

        if active_at_date is not None:
            queryset = (
                DeliveryStationDay.current.active_at_date(active_at_date)
                .select_related(*_select)
                .all()
            )
        elif active_at_date_or_future is not None:
            queryset = (
                DeliveryStationDay.current.active_at_date_or_future(
                    active_at_date_or_future
                )
                .select_related(*_select)
                .all()
            )
        else:
            queryset = DeliveryStationDay.objects.select_related(*_select).all()

        # Visitors pick a station for a subscription: one that takes deliveries,
        # on a day that hasn't ended.
        if not self.request.user.is_authenticated:
            queryset = queryset.filter(
                Q(valid_until__isnull=True) | Q(valid_until__gte=timezone.localdate()),
                delivery_station__is_active=True,
            )

        if delivery_station is not None:
            queryset = queryset.filter(delivery_station_id=delivery_station)

        if delivery_day is not None:
            queryset = queryset.filter(delivery_day=delivery_day)

        # Scope to the station-days a member is assigned to (their MemberDetail
        # "delivery stations" card lists these station×weekday combos). Two
        # sources, unioned:
        #   (a) the ``default_delivery_station_day`` of their running/upcoming
        #       subscriptions (a cancelled one until it ends), and
        #   (b) any station-day they reassigned on an individual UPCOMING
        #       ShareDelivery (a per-delivery override of the subscription
        #       default — the member changed where one week's box goes).
        # ``default_delivery_station_day`` has related_name="+" (no reverse
        # accessor), so filter FORWARD from Subscription for (a).
        if member is not None:
            today = timezone.localdate()
            running_subscriptions = subscriptions_running_on(today).filter(
                member=member
            )
            subscription_station_day_ids = running_subscriptions.filter(
                default_delivery_station_day__isnull=False
            ).values_list("default_delivery_station_day", flat=True)
            current_week = Week.withdate(today)
            delivery_override_station_day_ids = (
                ShareDelivery.objects.filter(subscription__in=running_subscriptions)
                .filter(
                    iso_week_bound(
                        (current_week.year, current_week.week), "gte", prefix="share__"
                    )
                )
                .filter(delivery_station_day__isnull=False)
                .values_list("delivery_station_day", flat=True)
            )
            queryset = queryset.filter(
                Q(id__in=subscription_station_day_ids)
                | Q(id__in=delivery_override_station_day_ids)
            )

        queryset = queryset.annotate(
            delivery_station_short_name=F("delivery_station__short_name"),
            delivery_station_is_active=F("delivery_station__is_active"),
            delivery_day_number=F("delivery_day__day_number"),
        )
        return queryset.order_by("delivery_day__day_number", "-valid_from")


class DeliveryExceptionPeriodViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    """CRUD for delivery exceptions ("Lieferpausen"). Office writes; members
    read (so a member can see the pauses that affect their subscription).

    Every mutation resyncs the ALREADY-confirmed subscriptions of the affected
    variation: a created/extended pause deletes their future deliveries in the
    newly-paused weeks; a deleted/shortened pause re-materialises them in the
    freed weeks. Both recompute the affected shares and re-plan charges (future
    weeks only — an issued/paid week is never retro-edited).
    """

    read_permission = IsStaffOrMember
    write_permission = IsOffice
    # The subscription modal (incl. public registration) lists a chosen
    # variation's Lieferpausen. LIST is public but only returns rows for an
    # explicit ``?share_type_variation=`` filter (see get_queryset); the
    # unfiltered catalogue stays member/office-scoped.
    public_read_actions = frozenset({"list"})
    serializer_class = DeliveryExceptionPeriodSerializer

    @extend_schema(
        parameters=[catalogue_param("share_type_variation", required=False)],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[DeliveryExceptionPeriod]:
        # Validate the filter through the central catalogue (matches the sibling
        # delivery viewsets) instead of a raw query_params.get.
        params = validate_query_params(self.request, optional=["share_type_variation"])
        # select_related through to share_type: the serializer builds the
        # "ShareType - Size" label per row (an N+1 lazy load otherwise).
        queryset = DeliveryExceptionPeriod.objects.select_related(
            "share_type_variation__share_type"
        ).order_by("-valid_from")
        variation_id = params["share_type_variation"]
        if variation_id:
            # An explicit single-variation query (the subscription modal showing
            # the pauses for the variation being chosen, incl. the public
            # registration flow) is not a catalogue leak — return it regardless
            # of role/membership.
            return queryset.filter(share_type_variation_id=variation_id)

        # ``IsStaffOrMember`` lets a member read, but the UNFILTERED row set must
        # be scoped to their OWN subscriptions' variations — otherwise a member
        # sees the entire cross-variation pause catalogue plus each pause's
        # office note. Staff (office/admin/…) see everything.
        if not has_any_role(self.request, *IsStaff.required_roles):
            member = getattr(self.request.user, "member_profile", None)
            subscribed_variation_ids = (
                Subscription.objects.filter(member=member).values_list(
                    "share_type_variation_id", flat=True
                )
                if member is not None
                else Subscription.objects.none().values_list(
                    "share_type_variation_id", flat=True
                )
            )
            queryset = queryset.filter(
                share_type_variation_id__in=subscribed_variation_ids
            )
        return queryset

    @transaction.atomic
    def perform_create(self, serializer: DeliveryExceptionPeriodSerializer) -> None:
        period = serializer.save()
        resync_delivery_exception(
            share_type_variation_id=period.share_type_variation_id,
            newly_paused_weeks=weeks_in_range(period.valid_from, period.valid_until),
            freed_weeks=set(),
        )

    @transaction.atomic
    def perform_update(self, serializer: DeliveryExceptionPeriodSerializer) -> None:
        instance = serializer.instance
        # A started (active/past) pause is frozen. The serializer.validate lock
        # already rejects this, but guard the mutation point too so the invariant
        # can't be bypassed by a code path that skips validation.
        if instance.has_started():
            raise DeliveryExceptionPeriodLocked(
                "This delivery pause has already started and can no longer be changed."
            )
        old_weeks = weeks_in_range(instance.valid_from, instance.valid_until)
        old_variation_id = instance.share_type_variation_id

        period = serializer.save()
        new_weeks = weeks_in_range(period.valid_from, period.valid_until)

        # A variation change frees every old week on the old variation and
        # pauses every new week on the new one (disjoint resyncs).
        if period.share_type_variation_id != old_variation_id:
            resync_delivery_exception(
                share_type_variation_id=old_variation_id,
                newly_paused_weeks=set(),
                freed_weeks=old_weeks,
            )
            resync_delivery_exception(
                share_type_variation_id=period.share_type_variation_id,
                newly_paused_weeks=new_weeks,
                freed_weeks=set(),
            )
            return

        resync_delivery_exception(
            share_type_variation_id=period.share_type_variation_id,
            newly_paused_weeks=new_weeks - old_weeks,
            freed_weeks=old_weeks - new_weeks,
        )

    @transaction.atomic
    def perform_destroy(self, instance: DeliveryExceptionPeriod) -> None:
        # A started (active/past) pause is frozen — its already-materialised
        # deliveries/billing stand; only future pauses may be deleted (which
        # re-installs their future weeks' deliveries via the resync below).
        if instance.has_started():
            raise DeliveryExceptionPeriodLocked(
                "This delivery pause has already started and can no longer be deleted."
            )
        variation_id = instance.share_type_variation_id
        freed = weeks_in_range(instance.valid_from, instance.valid_until)
        instance.delete()
        resync_delivery_exception(
            share_type_variation_id=variation_id,
            newly_paused_weeks=set(),
            freed_weeks=freed,
        )
