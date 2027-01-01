from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.db.models import (
    Count,
    Q,
    QuerySet,
)
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrMember,
    RolePermissionsMixin,
)
from apps.shared.query_params import parse_body_bool
from apps.shared.request_utils import auth_user, body, client_ip
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from ..errors import (
    SubscriptionAlreadyConfirmed,
    SubscriptionAlreadyRejected,
    SubscriptionConfirmedImmutable,
    SubscriptionPriceInvalid,
    SubscriptionPriceMissing,
    SubscriptionRejectedKept,
)
from ..models import (
    ShareDelivery,
    ShareTypeVariation,
    Subscription,
)
from ..schemas import (
    catalogue_param,
)
from ..scoping import enforce_privileged, scope_to_member
from ..serializers import (
    SubscriptionCreateRequestSerializer,
    SubscriptionSerializer,
)
from ..services import ConsentService, SubscriptionService
from ..services.onboarding_policy import (
    assert_departed_member_subscription_confirmable,
    assert_member_email_action_allowed,
    onboarding_mode_enabled,
)
from ..services.renewal import decline_renewal, term_predecessor
from ..services.subscription_emails import cancel_and_notify
from ..services.subscription_rejection import reject_subscription
from ..services.waiting_list_offer_service import (
    filter_declined_or_expired_offers,
    offer_price_fits_column,
)
from ..utils.query_params import validate_query_params
from ..utils.validation_utils import parse_body_date, parse_bulk_ids
from .base_viewsets import RefetchForResponseMixin

logger = logging.getLogger(__name__)


def _renewal_outcomes(name: str) -> drf_serializers.BaseSerializer:
    return inline_serializer(
        name=name,
        many=True,
        fields={
            "id": drf_serializers.CharField(),
            "label": drf_serializers.CharField(),
            "reason": drf_serializers.CharField(),
        },
    )


def _build_subscription_queryset(
    request: Request, *, filtered: bool
) -> QuerySet[Subscription]:
    """Return the annotated Subscription queryset, narrowed by the list filters
    when ``filtered`` is set.

    Only the list route passes ``filtered=True`` — a detail route addresses one
    subscription by id, and ``refetch_for_response`` re-reads the row a write
    just saved, so a list filter there would 404 a row that exists.

    Read-only display fields (member name, share type strings, payment-
    cycle name, etc.) are resolved by `SubscriptionSerializer` via
    `source=` / `SerializerMethodField`. The select_related chain below
    must cover every relation the serializer touches to avoid N+1.
    """
    filters = (
        validate_query_params(
            request,
            optional=[
                "member",
                "share_type_variation",
                "is_trial",
                "share_option",
                "active_at_date",
                "on_waiting_list",
                "waiting_list_offer_declined_or_expired",
            ],
        )
        if filtered
        else {}
    )
    member = filters.get("member")
    share_type_variation = filters.get("share_type_variation")
    is_trial = filters.get("is_trial")
    share_option = filters.get("share_option")
    active_at_date = filters.get("active_at_date")
    on_waiting_list = filters.get("on_waiting_list")

    if active_at_date is not None:
        queryset: QuerySet[Subscription] = Subscription.current.active_at_date(
            active_at_date
        )
    else:
        queryset = Subscription.objects.all()

    queryset = queryset.select_related(
        "member",
        "share_type_variation__share_type",
        "payment_cycle",
        "default_delivery_station_day__delivery_day",
        "default_delivery_station_day__delivery_station",
        "admin_confirmed_by",
        "created_by",
        # Serializer renders ``cancelled_by_name`` (source=cancelled_by.username)
        # — without this, every cancelled row lazy-loads one JasminUser (N+1).
        "cancelled_by",
    ).annotate(
        # ``deliveries_count`` counts materialised ``ShareDelivery``
        # rows for this subscription, excluding joker-taken weeks.
        # Source of truth for the "Lieferungen" column on Subscriptions.tsx (calendar
        # arithmetic would double-count fortnightly cycles and ignore
        # jokers).
        #
        # Zero is a meaningful value: a not-yet-confirmed
        # subscription has no ShareDelivery rows yet (materialisation
        # happens in ``SubscriptionService._post_confirm``), so a
        # draft row legitimately shows ``0×``. The office reads that
        # as "needs admin-confirmation".
        #
        # Opt-outs for on-off variations are excluded too, so Subscriptions.tsx agrees
        # with the demand pipeline / preparation lists — this is a PRODUCTION
        # count (``ShareDelivery.delivery_counts_q``), NOT a billed count: it also
        # excludes donation jokers (billed but not produced), which billing keeps.
        deliveries_count=Count(
            "sharedelivery",
            filter=ShareDelivery.delivery_counts_q(prefix="sharedelivery__"),
        ),
        # Jokers TAKEN for this subscription = materialised ShareDelivery
        # rows flagged ``joker_taken``. Counted here (over the same
        # ``sharedelivery`` reverse join as ``deliveries_count``, so it's a
        # single JOIN + two FILTERed counts — no row multiplication) and read
        # by ``SubscriptionSerializer.jokers_taken``. The allowance (the "/Y")
        # is the share type's ``amount_of_jokers`` (per-share-type joker
        # system), surfaced via ``SubscriptionSerializer.amount_of_jokers``.
        jokers_taken=Count(
            "sharedelivery",
            filter=Q(sharedelivery__joker_taken=True),
        ),
        # Donation jokers taken — same pattern (a third FILTERed count over the
        # one sharedelivery join, so no row multiplication). Allowance is the
        # share type's ``amount_of_donation_jokers``.
        donation_jokers_taken=Count(
            "sharedelivery",
            filter=Q(sharedelivery__donation_joker_taken=True),
        ),
    )

    if member is not None:
        try:
            queryset = queryset.filter(member=member)
        except ValueError:
            return Subscription.objects.none()

    if share_type_variation is not None:
        try:
            queryset = queryset.filter(share_type_variation=share_type_variation)
        except ValueError:
            return Subscription.objects.none()

    if share_option is not None:
        try:
            queryset = queryset.filter(
                share_type_variation__share_type__share_option=share_option
            )
        except ValueError:
            return Subscription.objects.none()

    if is_trial is not None:
        queryset = queryset.filter(is_trial=is_trial)
    if on_waiting_list is not None:
        queryset = queryset.filter(on_waiting_list=on_waiting_list)
    queryset = filter_declined_or_expired_offers(
        queryset, filters.get("waiting_list_offer_declined_or_expired")
    )

    return scope_to_member(queryset, request, path="member")


def _validated_offer_price(raw: Any) -> Any:
    """Return the waiting-list offer price unchanged once it fits the column.

    The offer price is read straight from the request body instead of going
    through a serializer, so a value that isn't a number at all is rejected
    here, at the edge. The column bound itself is the offer service's rule,
    applied to every caller; running it here too keeps an unparseable body and
    an unstorable amount answering with the same error. Coercion stays in the
    service.
    """
    if raw is None or raw == "":
        return raw
    try:
        amount = Decimal(str(raw).strip())
    except InvalidOperation, ValueError, TypeError:
        raise SubscriptionPriceInvalid(raw) from None
    if not offer_price_fits_column(amount):
        raise SubscriptionPriceInvalid(raw)
    return raw


@extend_schema_view(
    # ``retrieve`` is inherited (no override) and would be guessed; the viewset's
    # ``serializer_class`` / ``_build_subscription_queryset`` return a single
    # ``SubscriptionSerializer`` row.
    retrieve=extend_schema(responses={200: SubscriptionSerializer}),
)
class SubscriptionViewSet(
    RefetchForResponseMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsOfficeOrMember
    write_permission = IsOffice
    serializer_class = SubscriptionSerializer
    pagination_class = OptionalLimitOffsetPagination

    def get_serializer_context(self):
        """Surface ``min_weeks_to_cancel_before_ending`` on the
        serializer context so ``SubscriptionSerializer.get_automatically_renewed_at``
        doesn't fetch ``TenantSettings.get_current_settings`` per row
        (~1000+ row queries on the Abos page otherwise). One fetch
        per response covers every row.

        Writes also carry ``onboarding_mode`` from the tenant flag, so
        ``SubscriptionSerializer`` lets the office enter a start date inside
        the lead time or in the past. Schema generation (``swagger_fake_view``)
        has no tenant and leaves it out.
        """
        ctx = dict(super().get_serializer_context())
        from apps.shared.tenants.models import TenantSettings
        from core.tenant_db import connection

        tenant = connection.tenant
        if tenant.schema_name != "public":
            settings = TenantSettings.get_current_settings(tenant)
            if settings is not None:
                ctx["min_weeks_to_cancel_before_ending"] = (
                    settings.min_weeks_to_cancel_before_ending
                )
        if self.action in {"create", "update", "partial_update"} and not getattr(
            self, "swagger_fake_view", False
        ):
            ctx["onboarding_mode"] = onboarding_mode_enabled()
        return ctx

    @extend_schema(
        parameters=[
            catalogue_param("member", required=False),
            catalogue_param("share_type_variation", required=False),
            catalogue_param("share_option", required=False),
            catalogue_param("is_trial", required=False),
            catalogue_param("active_at_date"),
            catalogue_param(
                "on_waiting_list",
                required=False,
                description="Filter by waiting list status",
            ),
            catalogue_param("waiting_list_offer_declined_or_expired", required=False),
        ],
        # Stock DRF list — returns the annotated ``_build_subscription_queryset``
        # rows serialized as ``SubscriptionSerializer``. Pagination is opt-in via
        # ``?limit=`` (``OptionalLimitOffsetPagination``).
        responses={200: SubscriptionSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Subscription]:
        return _build_subscription_queryset(
            self.request, filtered=self.action == "list"
        )

    @extend_schema(
        description=(
            "Create a draft (unconfirmed) subscription. While a subscription "
            "contract is in force, ``subscription_contract_document`` must name "
            "it; the member's consent is recorded with the subscription. In "
            "onboarding mode a subscription starting the day after a term of the "
            "same member and share type ends is linked as that term's renewal; "
            "it is refused when that term already has its next term "
            "(``subscription.term_already_renewed``) or several terms qualify "
            "(``subscription.term_predecessor_ambiguous``)."
        ),
        request=SubscriptionCreateRequestSerializer,
        # Returns the created row (re-fetched through the annotated
        # ``_build_subscription_queryset``) at 201.
        responses={
            201: SubscriptionSerializer,
            # ``SubscriptionContractAgreementRequired`` and field errors.
            400: ErrorResponseSerializer,
            # ``SubscriptionTermAlreadyRenewed`` /
            # ``SubscriptionTermPredecessorAmbiguous`` (onboarding mode).
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = SubscriptionCreateRequestSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        validated_data = dict(serializer.validated_data)
        contract = ConsentService.accepted_subscription_contract(
            validated_data.pop("subscription_contract_document", None)
        )

        service = SubscriptionService()
        with transaction.atomic():
            if onboarding_mode_enabled() and not validated_data.get("is_trial"):
                predecessor = self._term_predecessor(validated_data)
                if predecessor is not None:
                    validated_data["previous_subscription"] = predecessor
            # ``created_by`` is read-only on the serializer — stamp it here.
            subscription = service.create_bare_subscription(
                {**validated_data, "created_by": auth_user(request)}
            )
            if contract is not None:
                # Recorded by the office on the member's behalf, like a
                # consent the office enters through the consents endpoint.
                ConsentService.record(
                    member=subscription.member,
                    document=contract,
                    ip_address=client_ip(request) or None,
                    user_agent=request.headers.get("user-agent", ""),
                )

        created_subscription = self.refetch_for_response(subscription)
        response_serializer = self.get_serializer(created_subscription)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _term_predecessor(validated_data: dict[str, Any]) -> Subscription | None:
        """The term a subscription entered from an earlier system continues
        (``term_predecessor``): left unlinked, the renewal sweep would draft a
        second next term for that one. An unknown variation is left to the
        create, which refuses it."""
        share_type_id = (
            ShareTypeVariation.objects.filter(pk=validated_data["share_type_variation"])
            .values_list("share_type_id", flat=True)
            .first()
        )
        if share_type_id is None:
            return None
        return term_predecessor(
            member_id=validated_data["member"],
            share_type_id=share_type_id,
            valid_from=validated_data["valid_from"],
        )

    @extend_schema(
        description=(
            "Update a subscription. Only allowed while the subscription is "
            "still a draft (admin_confirmed=False). To end a confirmed "
            "subscription early, use the `cancel` action."
        ),
        responses={
            200: SubscriptionSerializer,
            # ``SubscriptionConfirmedImmutable`` / ``SubscriptionRejectedKept``.
            409: ErrorResponseSerializer,
        },
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self._save_subscription(request, partial=False)

    @extend_schema(
        description=(
            "Partially update a subscription. Only allowed while the "
            "subscription is still a draft (admin_confirmed=False)."
        ),
        responses={
            200: SubscriptionSerializer,
            # ``SubscriptionConfirmedImmutable`` / ``SubscriptionRejectedKept``.
            409: ErrorResponseSerializer,
        },
    )
    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self._save_subscription(request, partial=True)

    @extend_schema(
        responses={
            204: None,
            # ``SubscriptionConfirmedImmutable`` / ``SubscriptionRejectedKept``.
            409: ErrorResponseSerializer,
        },
    )
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        with transaction.atomic():
            # The two rows this writes, in the pk order a member exit locks them in.
            draft = self.get_object()
            written = Subscription.objects.filter(
                pk__in=[draft.pk, draft.previous_subscription_id]
            )
            list(written.select_for_update().order_by("pk"))
            draft = self._lock_draft(
                "Confirmed subscriptions cannot be deleted. Use the "
                "`cancel` action instead."
            )
            decline_renewal(draft)
            return super().destroy(request, *args, **kwargs)

    def _lock_draft(self, confirmed_message: str) -> Subscription:
        """The subscription under a row lock, refused unless it is still a
        draft: a confirm or reject that took the lock first has decided it."""
        subscription = Subscription.objects.select_for_update().get(
            pk=self.get_object().pk
        )
        if subscription.admin_confirmed:
            raise SubscriptionConfirmedImmutable(confirmed_message)
        if subscription.admin_rejected_at is not None:
            raise SubscriptionRejectedKept(
                "Rejected subscriptions are kept and cannot be edited or deleted."
            )
        return subscription

    def _save_subscription(self, request: Request, *, partial: bool) -> Response:
        with transaction.atomic():
            instance = self._lock_draft(
                "Confirmed subscriptions cannot be edited. Use the "
                "`cancel` action to end them early."
            )
            serializer = self.get_serializer(
                instance, data=request.data, partial=partial
            )
            serializer.is_valid(raise_exception=True)
            SubscriptionService().update_draft_subscription(
                instance, serializer.validated_data
            )

        updated_subscription = self.refetch_for_response(instance)
        return Response(
            self.get_serializer(updated_subscription).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        description=(
            "Admin-confirm a subscription. Materialises Shares, ShareDeliveries "
            "and the PLANNED ChargeSchedule for the term. Idempotent: re-running "
            "only fills missing rows; ISSUED/PAID/FAILED/WAIVED charges are "
            "never touched. A subscription of a member who has left is refused; "
            "in onboarding mode it is confirmed when the member is already "
            "confirmed and the subscription ends by the exit date."
        ),
        # No body — without ``request=None`` spectacular would infer a full
        # required Subscription requestBody the view never reads.
        request=None,
        responses={
            200: SubscriptionSerializer,
            # ``SubscriptionPriceMissing``; in onboarding mode
            # ``SubscriptionMemberNotAdmitted`` / ``SubscriptionEndsAfterMemberExit``.
            400: ErrorResponseSerializer,
            # ``SubscriptionAlreadyConfirmed`` / ``SubscriptionAlreadyRejected`` /
            # ``MemberAlreadyRejected`` / ``DeliveryStationOverCapacity`` /
            # ``SubscriptionPredecessorCancelled``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        from ..errors import MemberAlreadyCancelled

        subscription: Subscription = self.get_object()

        # All-or-nothing: ``confirm`` flips ``admin_confirmed`` then materialises
        # shares/deliveries, which can raise ``DeliveryStationOverCapacity``
        # (a reserved slot lapsed and was taken). Wrap so the flag rolls back
        # with it instead of leaving a confirmed-but-empty subscription.
        with transaction.atomic():
            # Re-fetch under a row lock before checking ``admin_confirmed``:
            # two concurrent confirms would both read False on the unlocked
            # instance and double-materialise shares/deliveries/charges. The
            # second request blocks on the lock and then sees the flipped flag.
            subscription = Subscription.objects.select_for_update().get(
                pk=subscription.pk
            )

            if subscription.admin_confirmed:
                raise SubscriptionAlreadyConfirmed("Subscription is already confirmed")
            # A reject that took the lock first has decided it: confirmed, the
            # subscription would be billed while it shows as rejected.
            if subscription.admin_rejected_at is not None:
                raise SubscriptionAlreadyRejected("Subscription has been rejected")

            # A member who has initiated their exit gets no new deliveries or
            # PLANNED charges. Onboarding mode records subscriptions that
            # already ran, so it lets one through when the member is confirmed
            # and the subscription ends by the exit date.
            member = subscription.member
            if member.cancelled_at is not None:
                if not onboarding_mode_enabled():
                    raise MemberAlreadyCancelled(
                        "Cannot confirm a subscription for a cancelled member."
                    )
                assert_departed_member_subscription_confirmable(subscription)
            # An imported subscription may come without a price; confirmed, it
            # would bill nothing.
            if subscription.price_per_delivery is None:
                raise SubscriptionPriceMissing()

            subscription.confirm(admin_user=auth_user(request), save=True)

        updated = self.refetch_for_response(subscription)
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Offer a freed spot to a queued waiting-list member: holds both "
            "capacity axes (station-day reservation + status-counted variation "
            "hold) for the response window and emails the member a magic link "
            "to accept/decline without logging in. Optional "
            "``price_per_delivery`` lets the office set the price at offer time "
            "(a waiting_list entry may be a year old). Only a PENDING or EXPIRED "
            "entry can be offered; a capacity 409 means the slot filled up "
            "between the office's view and the click. Refused with 409 while "
            "the tenant's onboarding mode is on, because no member emails are "
            "sent then: no capacity is held and no magic link is minted. "
            "Refused with 409 for a member without an email address, whom "
            "the offer would never reach."
        ),
        request=inline_serializer(
            name="OfferSpotRequest",
            fields={
                "price_per_delivery": drf_serializers.DecimalField(
                    max_digits=8,
                    decimal_places=2,
                    required=False,
                    allow_null=True,
                    min_value=Decimal("0"),
                ),
            },
        ),
        responses={
            200: SubscriptionSerializer,
            # No pending or expired entry, term over, station day not covering
            # it, waiting list off, or an invalid, below-floor or missing price.
            400: ErrorResponseSerializer,
            # Capacity full, ``EmailActionBlockedInOnboardingMode``,
            # ``EmailSendingNotSetUp`` (no SMTP host of the tenant's own),
            # ``WaitingListOfferMemberHasNoEmail``, or
            # ``WaitingListOfferEntryClosed`` (entry or member cancelled/rejected).
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="offer_spot")
    def offer_spot(self, request: Request, pk: str | None = None) -> Response:
        from ..services.waiting_list_offer_service import WaitingListOfferService

        subscription: Subscription = self.get_object()
        assert_member_email_action_allowed()
        WaitingListOfferService.offer_spot(
            subscription,
            price_per_delivery=_validated_offer_price(
                body(request).get("price_per_delivery")
            ),
        )
        updated = self.refetch_for_response(subscription)
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Reject a pending subscription application. Stamps "
            "``admin_rejected_at`` + ``admin_rejection_reason`` so the "
            "office UI surfaces the decision; ``admin_confirmed`` "
            "stays False, no shares / deliveries / charges are "
            "materialised. Idempotent on already-rejected rows."
        ),
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                },
            }
        },
        responses={
            200: SubscriptionSerializer,
            # ``SubscriptionAlreadyConfirmed``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may reject subscriptions.")
        subscription = reject_subscription(
            self.get_object(),
            admin_user=auth_user(request),
            reason=body(request).get("reason"),
        )
        updated = self.refetch_for_response(subscription)
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Cancel a confirmed subscription with effect from `effective_at` "
            "(YYYY-MM-DD). Truncates the term, deletes future ShareDeliveries, "
            "drops PLANNED charges past the new end and re-plans the rest. "
            "ISSUED/PAID/FAILED/WAIVED charges are never touched. An unconfirmed "
            "renewal is deleted; a confirmed one is withdrawn only with "
            "`cancel_renewal`."
        ),
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "effective_at": {"type": "string", "format": "date"},
                    "reason": {"type": "string"},
                    "cancel_renewal": {"type": "boolean", "default": False},
                },
                "required": ["effective_at"],
            }
        },
        responses={
            200: SubscriptionSerializer,
            # ``CommissioningError`` — effective_at missing / malformed.
            400: ErrorResponseSerializer,
            # ``FinalizedError`` — cancelling a draft subscription.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        from ..errors import FinalizedError

        subscription: Subscription = self.get_object()
        if not subscription.admin_confirmed:
            raise FinalizedError(
                "Draft subscriptions cannot be cancelled — delete them instead.",
                code="subscription.cancel_draft",
            )

        effective_at = parse_body_date(
            request,
            "effective_at",
            required_code="subscription.cancel.effective_at_required",
            format_code="subscription.cancel.effective_at_format",
        )

        cancel_and_notify(
            subscription,
            cancelled_by=request.user,
            effective_at=effective_at,
            reason=body(request).get("reason"),
            cancel_renewal=parse_body_bool(body(request), "cancel_renewal"),
        )

        updated = self.refetch_for_response(subscription)
        return Response(self.get_serializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Bulk-renew the selected subscriptions — same per-subscription logic "
            "as the daily auto-renewal sweep. Creates an UNCONFIRMED renewal draft "
            "for each eligible row (the office reviews + confirms downstream). "
            "Ineligible rows (trial / cancelled / cancelled member / already "
            "renewed / open-ended) are skipped; a row with no same-size variation "
            "covering the new term is counted as failed. One bad row never aborts "
            "the batch."
        ),
        request=inline_serializer(
            name="BulkRenewRequest",
            fields={
                "subscription_ids": drf_serializers.ListField(
                    child=drf_serializers.CharField(), allow_empty=False
                ),
                # Optional common end date for every renewal in the batch (the
                # modal sends the office's chosen Sunday). Omitted, each ends by
                # the farm's end rule (season end or one year), and only
                # without a rule keeps its predecessor's term length.
                "valid_until": drf_serializers.DateField(
                    required=False, allow_null=True
                ),
            },
        ),
        responses={
            200: inline_serializer(
                name="BulkRenewResult",
                fields={
                    "created": drf_serializers.IntegerField(),
                    # Per-row reasons so the office sees which selected
                    # subscriptions did NOT renew and why. ``reason`` is a code
                    # (e.g. trial / cancelled / open_ended / already_renewed /
                    # no_variation / dsd_coverage) the frontend localizes.
                    "skipped": _renewal_outcomes("BulkRenewSkipped"),
                    "failed": _renewal_outcomes("BulkRenewFailed"),
                    # Renewed, counted in ``created``, but the station is full.
                    "without_slot": _renewal_outcomes("BulkRenewWithoutSlot"),
                },
            ),
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"], url_path="bulk_renew")
    def bulk_renew(self, request: Request) -> Response:
        from ..errors import CommissioningError
        from ..services.renewal import bulk_renew as bulk_renew_service

        # Each renewal runs variation/price resolution + an INSERT with
        # full_clean (station-day coverage query included) synchronously in this
        # request — an unbounded list is a gateway-timeout / mild-DoS vector.
        # Capped ahead of the shared parser, whose own ceiling is higher and
        # answers with a different code.
        requested = body(request).get("subscription_ids")
        if isinstance(requested, list) and len(requested) > 500:
            raise CommissioningError(
                "At most 500 subscriptions can be renewed per request.",
                field="subscription_ids",
                code="subscription.bulk_renew.too_many_ids",
            )
        ids = parse_bulk_ids(request, field="subscription_ids")

        # Optional common end date for the whole batch (the modal's chosen date);
        # omitted, each renewal ends by the farm's end rule.
        new_valid_until = parse_body_date(
            request,
            "valid_until",
            format_code="subscription.bulk_renew.invalid_valid_until",
        )

        result = bulk_renew_service(ids, new_valid_until=new_valid_until)
        return Response(result, status=status.HTTP_200_OK)
