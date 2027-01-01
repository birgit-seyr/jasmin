from __future__ import annotations

from typing import Any

from django.db import models, transaction
from django.db.models import (
    CharField,
    Count,
    F,
    IntegerField,
    OuterRef,
    QuerySet,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce, Concat
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrMember,
    IsStaff,
    RolePermissionsMixin,
)
from apps.shared.iso_week_filters import iso_week_bound
from apps.shared.request_utils import auth_user, body
from core.errors import ForbiddenError
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from ..errors import CommissioningError, InvalidQueryParam, RequiredFieldMissing
from ..models import Share, ShareDelivery
from ..schemas import catalogue_param
from ..scoping import enforce_privileged, is_privileged, scope_to_member
from ..serializers import (
    ShareDeliveryOverviewSerializer,
    ShareDeliverySerializer,
    WeeklyComboMatrixResponseSerializer,
)
from ..serializers.shares_serializer import DeliveryExceptionGapSerializer
from ..services import PackingListBoxesMatrixService, ShareDeliveryService
from ..services.delivery_day_windows import refuse_delivery_outside_windows
from ..services.share_delivery_service import JokerScope
from ..services.subscription_deliveries import lock_before_delivery_change
from ..utils.iso_week_utils import week_day_to_date
from ..utils.query_params import validate_query_params
from ..utils.size_label import size_label_expression
from .member_delivery_change_viewsets import MemberDeliveryChangeMixin


class _ShareDeliveryWriteChoreographyMixin:
    """Shared write choreography for the ShareDelivery-editing viewsets.

    Every write on a ShareDelivery runs the same sequence inside one
    transaction: lock the subscription (``lock_before_delivery_change``) ->
    capacity guard (create/move only) -> write ->
    ``notify_subscription_changed`` (payments re-plans the charge schedule)
    -> ``recompute_shares`` (planning rebuild).
    ``perform_create``/``perform_destroy`` are identical
    for both viewsets and live here in full; ``perform_update`` stays on
    each viewset (divergent extras: ``apply_to_future`` propagation on
    ShareDeliveryViewSet, share reassignment on ShareDeliveryOverviewViewSet)
    and composes the helpers below.
    """

    def perform_create(self, serializer):
        from ..services.recompute import recompute_shares

        subscription = serializer.validated_data.get("subscription")
        with transaction.atomic():
            lock_before_delivery_change([subscription.pk if subscription else None])
            self._assert_new_delivery_fits(serializer)
            instance = serializer.save()
            # Adding a delivery changes the billable set — without the notify
            # the new delivery under-bills until some other change happens to
            # re-trigger charge regeneration.
            self._notify_subscription_changed_for(instance)
            recompute_shares([instance.share_id])

    def perform_destroy(self, instance):
        from apps.shared.subscription_hooks import notify_subscription_changed

        from ..services.recompute import recompute_shares

        share_id = instance.share_id
        # Capture before delete — only the ShareDelivery is removed; the
        # subscription row survives and still needs its charges re-planned.
        subscription = instance.subscription
        with transaction.atomic():
            lock_before_delivery_change([instance.subscription_id])
            instance.delete()
            if subscription is not None:
                notify_subscription_changed(subscription)
            recompute_shares([share_id])

    @staticmethod
    def _assert_new_delivery_fits(serializer) -> None:
        """Block creating a delivery outside its station-day's and its
        subscription's windows, or (harvest) onto a full station-day: a fresh
        slot, ``moving_delivery_id=None``; ``select_for_update`` inside is
        race-safe."""
        from ..services import CapacityReservationService

        data = serializer.validated_data
        share = data["share"]
        target_delivery_station_day = data.get("delivery_station_day")
        refuse_delivery_outside_windows(
            target_delivery_station_day, share, data.get("subscription")
        )
        if target_delivery_station_day is not None:
            CapacityReservationService.assert_share_delivery_fits(
                delivery_station_day_id=target_delivery_station_day.id,
                year=share.year,
                week=share.delivery_week,
                is_additional_share_type=(
                    share.share_type_variation.share_type.is_additional_share_type
                ),
                moving_delivery_id=None,
            )

    @staticmethod
    def _assert_delivery_move_fits(
        instance, target_delivery_station_day, share
    ) -> None:
        """Block moving an existing delivery outside its station-day's and its
        subscription's windows, or into a full station-day/week slot (race-safe,
        harvest only).

        The office grid can re-point either half of a delivery's slot of
        (station-day, year, week): ``delivery_station_day`` or ``share`` (the
        week), and either lands on a different slot. ``share`` is the Share the
        save will write. No-op when neither half changes or the station-day is
        unset. Call BEFORE ``serializer.save()``, with ``instance`` still
        holding the stored delivery."""
        from ..services import CapacityReservationService

        if target_delivery_station_day is None:
            return

        station_day_changed = (
            target_delivery_station_day.id != instance.delivery_station_day_id
        )
        week_changed = (share.year, share.delivery_week) != (
            instance.share.year,
            instance.share.delivery_week,
        )
        if not (station_day_changed or week_changed):
            return
        refuse_delivery_outside_windows(
            target_delivery_station_day, share, instance.subscription, week_changed
        )

        CapacityReservationService.assert_share_delivery_fits(
            delivery_station_day_id=target_delivery_station_day.id,
            year=share.year,
            week=share.delivery_week,
            is_additional_share_type=(
                share.share_type_variation.share_type.is_additional_share_type
            ),
            moving_delivery_id=instance.pk,
        )

    @staticmethod
    def _notify_subscription_changed_for(instance) -> None:
        """``joker_taken`` / ``is_opted_in`` / adding a delivery change which
        deliveries count toward this period's bill — notify payments (via the
        shared hook) to re-plan the charge schedule so a jokered/skipped week
        isn't still charged. Mirrors OptinService.toggle. Unconditional notify
        is safe: the charge service diffs + preserves locked rows.
        """
        from apps.shared.subscription_hooks import notify_subscription_changed

        if instance.subscription_id:
            notify_subscription_changed(instance.subscription)

    @staticmethod
    def _share_for_delivery_day(share, target_delivery_day):
        """The shared planning unit (``Share``) for the same (year, week,
        variation) but a possibly different ``delivery_day``. Moving a delivery
        to a station-day on another weekday means its Share must move too (a
        Share is per year/week/day/variation) — get-or-create the target day's
        Share, creating it the first time a delivery lands on that day."""
        if share.delivery_day_id == target_delivery_day.id:
            return share
        new_share, _ = Share.get_or_create_for_delivery(
            year=share.year,
            delivery_week=share.delivery_week,
            delivery_day=target_delivery_day,
            share_type_variation=share.share_type_variation,
        )
        return new_share


class ShareDeliveryViewSet(
    MemberDeliveryChangeMixin,
    _ShareDeliveryWriteChoreographyMixin,
    RolePermissionsMixin,
    viewsets.ModelViewSet,
):
    """CRUD for a subscription's per-week ShareDelivery rows, plus the
    member-facing opt-in actions. Writes re-plan charges and rebuild the
    week's planning data."""

    # Member-owned data: the office reads any member's deliveries, a member
    # their own, and the crew tier — no member profile — none.
    read_permission = IsOfficeOrMember
    # Read-only GETs routed through ``read_permission``. ``pending_optin`` and
    # ``exception_gaps`` show one member's deliveries and scope in their bodies
    # like the share-delivery list does: the default bypass set (office, admin,
    # management) reads any member, a member only themselves.
    read_actions = frozenset({"pending_optin", "exception_gaps"})
    # Members may ONLY reach the opt-in actions (see get_permissions). All
    # standard CRUD + the office @actions require IsOffice. IsOfficeOrMember on
    # every write verb would let a member POST/PATCH/DELETE arbitrary
    # ShareDelivery rows — bypassing OptinService's
    # deadline checks, pointing rows at any tenant subscription, and silently
    # dropping deliveries they're owed (breaking billing materialisation).
    write_permission = IsOffice
    serializer_class = ShareDeliverySerializer
    pagination_class = OptionalLimitOffsetPagination

    # The member-reachable writes: ``toggle_optin`` and ``member_change``
    # self-scope the member to their OWN delivery — without being listed here
    # the member is rejected by write_permission = IsOffice before that
    # self-check can run. Everything else falls through to IsOffice.
    _MEMBER_ACTIONS = frozenset({"toggle_optin", "member_change"})

    def get_permissions(self):
        base = [permission() for permission in self.permission_classes]
        if self.action in self._MEMBER_ACTIONS:
            return [*base, IsOfficeOrMember()]
        if self.action == "box_combination_matrix":
            # The packing page's whole-tenant matrix: the crew reads it, and a
            # member doesn't — neither of the viewset's two gates fits.
            return [*base, IsStaff()]
        return super().get_permissions()

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=False),
            catalogue_param("member"),
            catalogue_param("share_type", required=False),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[ShareDelivery]:
        # drf-spectacular introspects get_queryset with a fake request carrying
        # no query params; the year-required validation below would raise and
        # emit a "Failed to obtain model" schema warning. Short-circuit it.
        if getattr(self, "swagger_fake_view", False):
            return ShareDelivery.objects.none()
        queryset = ShareDelivery.objects.select_related(
            "share",
            "share__delivery_day",
            "share__share_type_variation__share_type",
            "subscription__member",
            "subscription__share_type_variation__share_type",
            "delivery_station_day__delivery_station",
        ).prefetch_related(
            "share__sharecontent_set",
            "share__sharecontent_set__share_article",
            # The serializer derefs ``seller.name_for_member_pages`` per
            # ShareContent; without this prefetch each non-null seller FK
            # lazy-loads (one query per row).
            "share__sharecontent_set__seller",
        )
        # ``year`` is required when LISTING (a week-scoped list, matching the
        # @extend_schema); the retrieve/detail path looks up by pk and the
        # shared get_queryset must not 400 it.
        is_list = self.action == "list"
        params = validate_query_params(
            self.request,
            required=["year"] if is_list else [],
            optional=(
                ["delivery_week", "member", "share_type"]
                if is_list
                else ["year", "delivery_week", "member", "share_type"]
            ),
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        member = params["member"]
        share_type = params["share_type"]

        if year is not None:
            queryset = queryset.filter(share__year=year)

        if delivery_week is not None:
            queryset = queryset.filter(share__delivery_week=delivery_week)

        if member is not None:
            queryset = queryset.filter(subscription__member=member)

        if share_type is not None:
            queryset = queryset.filter(
                subscription__share_type_variation__share_type=share_type
            )

        return scope_to_member(
            queryset,
            self.request,
            path="subscription__member",
        )

    # ---- On-off opt-in actions ----------------------------------- #

    @extend_schema(
        description=(
            "Toggle the on-off opt-in flag on a single ShareDelivery. "
            'Body: ``{"opt_in": true | false}``. Permissions: office '
            "OR the delivery's owning member. Refuses on non-on-off "
            "variations (use ``joker_taken`` for those) and after the "
            "variation's configured deadline."
        ),
        request=inline_serializer(
            name="ToggleOptinRequest",
            fields={"opt_in": drf_serializers.BooleanField()},
        ),
        responses={
            200: ShareDeliverySerializer,
            # ``OptinNotApplicable`` (non-on-off variation) / missing flag.
            400: ErrorResponseSerializer,
            # ``OptinDeadlinePassed``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="toggle_optin")
    def toggle_optin(self, request: Request, pk: str | None = None) -> Response:
        from apps.commissioning.services.optin_service import OptinService

        share_delivery: ShareDelivery = self.get_object()
        # ``get_object`` already runs the queryset's
        # ``scope_to_member`` filter — a member can only fetch their
        # own deliveries, so reaching this point means the actor is
        # office or the row's owning member. No extra permission
        # check needed.

        opt_in = body(request).get("opt_in")
        if not isinstance(opt_in, bool):
            raise RequiredFieldMissing(
                "'opt_in' (boolean) is required.", field="opt_in"
            )

        OptinService.toggle(share_delivery, opt_in=opt_in, actor=auth_user(request))
        return Response(
            self.get_serializer(share_delivery).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        description=(
            "Upcoming on-off deliveries this member can still toggle "
            "(variation has ``requires_optin=True`` AND deadline is "
            "today or later). Office, admin and management may pass "
            "``?member=`` for any member; everyone else MUST ask for "
            "themselves only — a cross-member request returns 403."
        ),
        parameters=[catalogue_param("member", required=False)],
        responses={
            200: ShareDeliverySerializer(many=True),
            # Caller is staff without a linked Member and passed no ?member=.
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"], url_path="pending_optin")
    def pending_optin(self, request: Request) -> Response:
        from apps.commissioning.models import Member
        from apps.commissioning.services.optin_service import OptinService

        # Resolve the requesting user's own Member row (None when the
        # caller is staff without a linked Member).
        self_member = Member.objects.filter(user=auth_user(request)).first()
        # The default bypass set (office, admin, management), as on the
        # share-delivery list; see ``read_actions``.
        privileged = is_privileged(request)

        member_id = validate_query_params(request, optional=["member"])["member"]
        if member_id:
            # Everyone else can ONLY ask for their own member id — a
            # cross-member request is a permission leak.
            if not privileged and (
                self_member is None or str(self_member.pk) != str(member_id)
            ):
                raise ForbiddenError("You may only request your own opt-in deliveries.")
            member = Member.objects.filter(pk=member_id).first()
            if member is None:
                return Response([], status=status.HTTP_200_OK)
        else:
            # Member-scoped fallback: derive Member from request.user.
            if self_member is None:
                raise CommissioningError(
                    "No member context.", code="optin.no_member_context"
                )
            member = self_member

        rows = OptinService.list_pending_for_member(member)
        return Response(
            self.get_serializer(rows, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        parameters=[
            catalogue_param("member", required=True),
            catalogue_param("year", required=True),
        ],
        responses={
            200: DeliveryExceptionGapSerializer(many=True),
            400: ErrorResponseSerializer,
        },
        description=(
            "Weeks this member's confirmed subscriptions WOULD deliver but "
            "don't, because a delivery exception (Lieferpause) removed the "
            "ShareDelivery. Returns pseudo-deliveries for ``year`` and "
            "``year+1`` so the deliveries card can surface the paused weeks — "
            "there is no ShareDelivery row for them."
        ),
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="exception_gaps",
        pagination_class=None,
    )
    def exception_gaps(self, request: Request) -> Response:
        from apps.commissioning.models import Member
        from apps.commissioning.services.delivery_exceptions import (
            member_exception_gaps,
        )

        params = validate_query_params(request, required=["member", "year"])
        member_id = params["member"]
        year = params["year"]

        # Same scoping as ``pending_optin``: the default bypass set asks for
        # anyone, everyone else only for their own gaps.
        privileged = is_privileged(request)
        if not privileged:
            self_member = Member.objects.filter(user=auth_user(request)).first()
            if self_member is None or str(self_member.pk) != str(member_id):
                raise ForbiddenError("You may only request your own delivery gaps.")

        gaps = member_exception_gaps(member_id, years={year, year + 1})
        if not privileged:
            # The note is the office's own, as in DeliveryExceptionPeriodSerializer.
            gaps = [{**gap, "note": ""} for gap in gaps]
        return Response(
            DeliveryExceptionGapSerializer(gaps, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("for_tours", required=False),
            catalogue_param("for_stations", required=False),
            catalogue_param("is_packed_bulk", required=False),
            catalogue_param("joker", required=False),
            catalogue_param("donation_joker", required=False),
        ],
        responses={
            200: WeeklyComboMatrixResponseSerializer,
            400: ErrorResponseSerializer,
        },
        description=(
            "Whole-week matrix for AmountShareTypeVariations: one row per "
            "delivery day (or day×tour / day×station). Subscription tenants get "
            "box-combination columns (combo_<key>, each cell the box count); "
            "import (external-demand) tenants get flat per-variation columns "
            "(variation_<id>) sourced from weekly demand. Both render through "
            "the same frontend hook. ``joker=true`` counts the boxes skipped via "
            "a taken joker instead of the shipping ones; ``donation_joker=true`` "
            "counts the boxes donated via a donation joker (same columns). Send "
            "at most one of ``joker`` / ``donation_joker`` and at most one of "
            "``for_tours`` / ``for_stations`` — each pair is mutually exclusive "
            "and sending both halves of one is refused with HTTP 400."
        ),
    )
    @action(detail=False, methods=["get"], pagination_class=None)
    def box_combination_matrix(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week"],
            optional=[
                "for_tours",
                "for_stations",
                "is_packed_bulk",
                "joker",
                "donation_joker",
            ],
        )
        # Each pair selects one answer, so asking for both halves has no single
        # answer: the row axis is day × tour OR day × station, and a box is
        # counted as either jokered or donation-jokered. Keyed on an explicit
        # true, so an explicit false stays the "not asked for" it parses to.
        # ``details`` echoes the RAW spellings rather than the parsed booleans:
        # both parsed to true by definition here, so only the wire text tells
        # the caller which of the accepted spellings its request actually sent.
        if params["for_stations"] is True and params["for_tours"] is True:
            raise InvalidQueryParam(
                "Parameters 'for_stations' and 'for_tours' are mutually "
                "exclusive; request at most one.",
                field="for_tours",
                details={
                    "for_stations": request.query_params.get("for_stations"),
                    "for_tours": request.query_params.get("for_tours"),
                },
            )
        if params["joker"] is True and params["donation_joker"] is True:
            raise InvalidQueryParam(
                "Parameters 'joker' and 'donation_joker' are mutually "
                "exclusive; request at most one.",
                field="donation_joker",
                details={
                    "joker": request.query_params.get("joker"),
                    "donation_joker": request.query_params.get("donation_joker"),
                },
            )

        mode = "day"
        if params["for_stations"]:
            mode = "stations"
        elif params["for_tours"]:
            mode = "tours"

        joker = params["joker"]
        donation_joker = params["donation_joker"]

        # Import (external-demand) tenants have no ShareDelivery rows, so their
        # matrix is FLAT per-variation columns (from the demand port); everyone
        # else gets the real box combinations. Both render through the same
        # frontend hook, so AmountShareTypeVariations stays one code path.
        from ..services.share_demand_service import (
            ExternalDemandBackend,
            _resolve_backend,
        )

        if isinstance(_resolve_backend(), ExternalDemandBackend):
            result = ShareDeliveryService.get_weekly_variation_count_matrix(
                year=params["year"],
                delivery_week=params["delivery_week"],
                mode=mode,
                is_packed_bulk=params["is_packed_bulk"],
                jokers=JokerScope(joker=joker, donation_joker=donation_joker),
            )
        else:
            result = PackingListBoxesMatrixService.get_weekly_combination_matrix(
                year=params["year"],
                delivery_week=params["delivery_week"],
                mode=mode,
                is_packed_bulk=params["is_packed_bulk"],
                joker=joker,
                donation_joker=donation_joker,
            )
        serializer = WeeklyComboMatrixResponseSerializer(result)
        return Response(serializer.data)

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # ShareDelivery rows are system-managed; only staff may create them.
        enforce_privileged(request, "Staff only.")
        return super().create(request, *args, **kwargs)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Members may not delete their own deliveries.
        enforce_privileged(request, "Staff only.")
        return super().destroy(request, *args, **kwargs)

    def perform_update(self, serializer):
        from ..models import DeliveryStationDay
        from ..services import CapacityReservationService
        from ..services.recompute import recompute_shares

        instance = serializer.instance
        target_delivery_station_day = serializer.validated_data.get(
            "delivery_station_day", instance.delivery_station_day
        )
        # Same share type across the subscription → one flag drives the capacity
        # check for the primary delivery and any future ones.
        is_additional_share_type = (
            instance.share.share_type_variation.share_type.is_additional_share_type
        )
        # The serializer's BooleanField has already parsed the flag, so
        # "false"/0/"no" are False here; reading the raw body instead would
        # propagate the station change on any non-empty string. Read before
        # ``save()``, which pops the write-only field off validated_data.
        apply_to_future = serializer.validated_data.get("apply_to_future", False)

        with transaction.atomic():
            lock_before_delivery_change([instance.subscription_id])

            # The delivery's ORIGINAL Share, captured before any re-point: the
            # apply-to-future scan finds the member's other deliveries on its
            # weekday, and it is always recomputed, having lost this delivery.
            original_share = instance.share
            affected_share_ids: set = {original_share.id}

            # The Share the save will write: an explicit reassignment in the
            # body wins, otherwise the row keeps its current one.
            target_share = serializer.validated_data.get("share") or original_share

            # Cross-day move: the target station-day is on another weekday, so
            # re-point THIS delivery's Share to that day's planning unit BEFORE
            # saving — otherwise ``ShareDelivery.clean`` refuses the mismatch.
            # The re-point derives from ``target_share``, so a body that ALSO
            # reassigns the week lands in the week it asked for, and the
            # capacity gate below sees the slot the save actually writes.
            if (
                target_delivery_station_day
                and target_delivery_station_day.delivery_day_id
                != target_share.delivery_day_id
            ):
                target_share = self._share_for_delivery_day(
                    target_share, target_delivery_station_day.delivery_day
                )
                # The client round-trips the ORIGINAL ``share`` id back in the
                # PATCH body, so ``serializer.save()`` would re-set instance.share
                # to the old day's Share (via update()) and ShareDelivery.clean
                # would then reject the day mismatch. Force the re-pointed Share
                # into validated_data so the save persists the move, not the echo.
                serializer.validated_data["share"] = target_share

            self._assert_delivery_move_fits(
                instance, target_delivery_station_day, target_share
            )

            instance = serializer.save()
            affected_share_ids.add(instance.share_id)

            new_delivery_station_day = instance.delivery_station_day
            if (
                not apply_to_future
                or instance.subscription_id is None
                or not new_delivery_station_day
            ):
                self._notify_subscription_changed_for(instance)
                recompute_shares(affected_share_ids)
                return

            # Matched by weekday, not by delivery-day row: a delivery day that is
            # succeeded partway through the term continues under another row.
            future_deliveries = (
                ShareDelivery.objects.filter(
                    iso_week_bound(
                        (original_share.year, original_share.delivery_week),
                        "gte",
                        prefix="share__",
                    ),
                    subscription=instance.subscription,
                    share__delivery_day__day_number=(
                        original_share.delivery_day.day_number
                    ),
                )
                .exclude(pk=instance.pk)
                .select_related("share", "share__delivery_day")
            )

            # Hoist the per-delivery DeliveryStationDay lookup out of the loop:
            # every future delivery resolves within the station's rows for the
            # weekday we're moving TO (another one for a cross-day move). Fetch
            # them once and resolve each delivery's week in Python, as
            # station_day_succession.repoint_succession_children does.
            station_day_chain = list(
                DeliveryStationDay.objects.filter(
                    delivery_station=new_delivery_station_day.delivery_station,
                    delivery_day__day_number=(
                        new_delivery_station_day.delivery_day.day_number
                    ),
                )
                .select_related("delivery_day")
                .order_by("-valid_from")
            )

            def _resolve_station_day(on_date):
                for station_day in station_day_chain:
                    if station_day.valid_from <= on_date and (
                        station_day.valid_until is None
                        or station_day.valid_until >= on_date
                    ):
                        return station_day
                return None

            for delivery in future_deliveries:
                delivery_date = week_day_to_date(
                    delivery.share.year,
                    delivery.share.delivery_week,
                    delivery.share.delivery_day.day_number,
                )

                matching_delivery_station_day = _resolve_station_day(delivery_date)
                if matching_delivery_station_day:
                    if (
                        matching_delivery_station_day.id
                        != delivery.delivery_station_day_id
                    ):
                        CapacityReservationService.assert_share_delivery_fits(
                            delivery_station_day_id=matching_delivery_station_day.id,
                            year=delivery.share.year,
                            week=delivery.share.delivery_week,
                            is_additional_share_type=is_additional_share_type,
                            moving_delivery_id=delivery.pk,
                        )
                    # Re-point the Share too when that week's delivery day is
                    # another one.
                    delivery_day = matching_delivery_station_day.delivery_day
                    if delivery.share.delivery_day_id != delivery_day.id:
                        affected_share_ids.add(delivery.share_id)
                        delivery.share = self._share_for_delivery_day(
                            delivery.share, delivery_day
                        )
                    delivery.delivery_station_day = matching_delivery_station_day
                    delivery.save(update_fields=["delivery_station_day", "share"])
                    affected_share_ids.add(delivery.share_id)

            # The renewal and a week restored after a pause take the station
            # from here. The station day that ran when the term began, if there
            # is one, so the whole chain covers the term.
            subscription = instance.subscription
            _set_default_station_day(
                subscription,
                _resolve_station_day(subscription.valid_from)
                or new_delivery_station_day,
            )

            # Only now: a move to another weekday can take a later delivery
            # into another billing period.
            self._notify_subscription_changed_for(instance)
            recompute_shares(affected_share_ids)


def _set_default_station_day(subscription, station_day) -> None:
    """Save the station day a subscription delivers to by default.

    Skips ``Subscription.clean``: it wants a station day that covers the whole
    term, and a member may move to a station that opened during it. ``save()``
    of the base model still sends the signal the audit log listens to.
    """
    if subscription.default_delivery_station_day_id == station_day.pk:
        return
    subscription.default_delivery_station_day = station_day
    models.Model.save(subscription, update_fields=["default_delivery_station_day"])


def _subscription_joker_counts() -> dict[str, Coalesce]:
    """Annotations for a delivery row: how many deliveries of its subscription
    carry each joker flag, in any week and at any station, as the member's own
    limit counts them. The office grid compares them with the share type's
    allowance, and a list narrowed to one week has no other rows to count
    from. A delivery without a subscription counts 0."""

    def taken(flag: str) -> Coalesce:
        per_subscription = (
            ShareDelivery.objects.filter(
                subscription_id=OuterRef("subscription_id"), **{flag: True}
            )
            .order_by()
            .values("subscription_id")
            .annotate(taken=Count("pk"))
            .values("taken")
        )
        return Coalesce(Subquery(per_subscription, output_field=IntegerField()), 0)

    return {
        "jokers_taken": taken("joker_taken"),
        "donation_jokers_taken": taken("donation_joker_taken"),
    }


class ShareDeliveryOverviewViewSet(
    _ShareDeliveryWriteChoreographyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    """Office grid over ShareDeliveries (Abos > ShareDeliveries): list with
    year, week, member and station filters and full CRUD, including moving a
    delivery to another share/week. Writes re-plan charges and rebuild the
    week's planning data."""

    read_permission = IsStaff
    write_permission = IsOffice
    serializer_class = ShareDeliveryOverviewSerializer

    @extend_schema(
        parameters=[
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("member"),
            catalogue_param("delivery_station", required=False),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_update(self, serializer):
        from ..services.recompute import recompute_shares

        instance = serializer.instance
        # Capture the pre-save share: the serializer is fields="__all__", so a
        # PATCH can also reassign ``share`` — both the old and the new share
        # then need a rebuild (the old one lost a delivery, the new one gained).
        old_share_id = instance.share_id
        target_delivery_station_day = serializer.validated_data.get(
            "delivery_station_day", instance.delivery_station_day
        )
        # Effective share after save: an explicit ``share`` reassignment in the
        # body wins, otherwise the row keeps its current Share. The grid
        # round-trips the current ``share`` id back with a station-day edit, so
        # moving a delivery to a station-day on ANOTHER weekday would leave the
        # old-weekday Share on the row and trip ShareDelivery.clean
        # ("Delivery day of Share and DeliveryStationDay must match"). Re-point
        # the Share to the target station-day's weekday (get-or-create) so the
        # move persists — the physical delivery slot drives the day.
        effective_share = serializer.validated_data.get("share") or instance.share
        if (
            target_delivery_station_day
            and target_delivery_station_day.delivery_day_id
            != effective_share.delivery_day_id
        ):
            effective_share = self._share_for_delivery_day(
                effective_share, target_delivery_station_day.delivery_day
            )
            serializer.validated_data["share"] = effective_share
        with transaction.atomic():
            lock_before_delivery_change([instance.subscription_id])
            self._assert_delivery_move_fits(
                instance, target_delivery_station_day, effective_share
            )
            instance = serializer.save()
            self._notify_subscription_changed_for(instance)
            # delivery_station_day / joker_taken / is_opted_in are all demand
            # inputs — rebuild the share's theoreticals + SHARECONTENT movements
            # so harvest/packing/stock match the edit. Without it the office's
            # edits on the Abos > ShareDeliveries grid leave planning stale.
            # recompute_shares drops None + dedups, so {old, new} is safe.
            recompute_shares({old_share_id, instance.share_id})
            # The answer is built from ``instance``, whose joker counts were
            # read before the save.
            counts = (
                ShareDelivery.objects.filter(pk=instance.pk)
                .annotate(**_subscription_joker_counts())
                .values("jokers_taken", "donation_jokers_taken")
                .get()
            )
            for name, taken in counts.items():
                setattr(instance, name, taken)

    def get_queryset(self) -> QuerySet[ShareDelivery]:
        queryset = ShareDelivery.objects.all()
        params = validate_query_params(
            self.request,
            optional=["year", "delivery_week", "member", "delivery_station"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        member = params["member"]
        delivery_station = params["delivery_station"]

        # Filter each param independently so the view works with year alone
        # (all members for that year), narrowed to a week, a member or a
        # station, or with none of them.
        if year:
            queryset = queryset.filter(share__year=year)
        if delivery_week:
            queryset = queryset.filter(share__delivery_week=delivery_week)
        if member:
            queryset = queryset.filter(subscription__member=member)
        if delivery_station:
            queryset = queryset.filter(
                delivery_station_day__delivery_station=delivery_station
            )

        # ``select_related`` because the serializer's ``get_delivery_date``
        # walks ``share`` → ``share.delivery_day`` per row — without this the
        # all-members result set is a textbook N+1.
        queryset = (
            queryset.select_related(
                "share",
                "share__delivery_day",
                # Serializer reads ``share.share_type_variation.share_type``
                # for the joker allowances — join it so the grid stays N+1-free.
                "share__share_type_variation__share_type",
            )
            .annotate(
                share_type_variation_string=Concat(
                    F("subscription__share_type_variation__share_type__name"),
                    Value(" - "),
                    size_label_expression("subscription__share_type_variation"),
                    output_field=CharField(),
                ),
                quantity=F("subscription__quantity"),
                delivery_week=F("share__delivery_week"),
                **_subscription_joker_counts(),
            )
            .order_by("share__delivery_week")
        )

        return queryset
