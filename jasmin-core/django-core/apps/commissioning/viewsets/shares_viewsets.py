from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Count, Exists, F, Max, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import NullIf, Round
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsStaff,
    IsStaffOrMember,
    RolePermissionsMixin,
)
from apps.shared.host_capabilities import host_capabilities
from core.serializers import ErrorResponseSerializer

from ..errors import (
    CommissioningError,
    ShareTypeInUse,
    ShareTypeVariationInUse,
    ShareTypeVariationNotFound,
    VirtualComponentNotPhysical,
)
from ..models import (
    ShareDelivery,
    ShareType,
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
    VirtualVariationComponent,
)
from ..models.choices import ShareOptions
from ..schemas import catalogue_param
from ..serializers import (
    ShareTypeSerializer,
    ShareTypeVariationSerializer,
    VirtualVariationComponentListItemSerializer,
    VirtualVariationComponentsRequestSerializer,
    VirtualVariationComponentsResponseSerializer,
)
from ..services.additional_share_policy import subscriptions_holding
from ..services.imported_demand_release import release_imported_demand_after
from ..services.optin_service import refuse_optin_change_in_use
from ..services.recompute import (
    recompute_chain_shares,
    recompute_chains_with_virtual_demand,
)
from ..services.target_weights import active_target_weight
from ..services.variation_windows import end_sizes_with_share_type
from ..utils.lookup import get_or_404
from ..utils.query_params import validate_query_params
from ..utils.share_type_variation_amounts import succession_chains
from ..utils.sort_order import size_order_annotation
from .base_viewsets import CanBeDeletedDestroyMixin


def _normalize_share_option(value: object) -> str | None:
    """Upper-case a ``share_option`` and check it against ``ShareOptions``.

    Returns ``None`` for anything the choices don't cover — a non-string (JSON
    number, list, object) included, so it lands as the same field-level 400 as
    an unknown option instead of an ``AttributeError`` on ``.upper()``.
    """
    if not isinstance(value, str):
        return None
    valid = {v for v, _l in ShareOptions.choices}
    upper = value.upper()
    return upper if upper in valid else None


def _body_with_normalized_share_option(request: Request) -> Any:
    """A mutable copy of the body whose ``share_option`` is upper-cased.

    The office table sends the option in whatever case the picker produced,
    while the ModelSerializer's ``ChoiceField`` is case-sensitive — hence this
    pre-pass. A value outside the choices is a field-level 400 raised here,
    before the serializer runs.
    """
    data = request.data.copy()
    if not hasattr(data, "get"):
        # Not a mapping (a list body) — let the serializer raise its canonical
        # "expected a dictionary" 400.
        return data

    raw_share_option = data.get("share_option")
    if not raw_share_option:
        return data

    normalized = _normalize_share_option(raw_share_option)
    if normalized is None:
        raise CommissioningError(
            f"ShareOption '{raw_share_option}' is not a valid choice.",
            field="share_option",
            code="share_type.invalid_share_option",
        )
    data["share_option"] = normalized
    return data


class ShareTypeViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    # Members need to read this on their MemberDetail page (the
    # subscription flow lists share types). ``ShareTypeVariation``
    # below is already ``IsStaffOrMember``; matching that here.
    read_permission = IsStaffOrMember
    write_permission = IsOffice
    # The public registration wizard lists the share catalog to prospective
    # (anonymous) members. LIST only — retrieve/write stay member/office-gated.
    # The serializer exposes catalog fields only (no PII / banking).
    public_read_actions = frozenset({"list"})
    serializer_class = ShareTypeSerializer
    not_deletable_error = ShareTypeInUse

    @extend_schema(
        parameters=[
            catalogue_param("active_at_date"),
            catalogue_param("share_option"),
            catalogue_param(
                "include_future",
                required=False,
                description="Widen the validity filter to current + future share "
                "types (active on the reference date OR starting after "
                "it), excluding only already-ended ones. Reference date "
                "= active_at_date if given, else today.",
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        queryset = self.filter_queryset(self.get_queryset())
        today = timezone.localdate().isoformat()

        # One query over the active variations instead of one per share type;
        # the serializer reads this map via context.
        sizes_by_share_type: dict[str, list[dict[str, str]]] = {}
        seen_sizes_by_share_type: dict[str, set[str]] = {}
        # Ordered by the variations' ``sort_order`` (then id) so the sizes read
        # in the configured order, not an arbitrary DB order. Dedupe in Python
        # (preserving that order) rather than ``.distinct()``, which Postgres
        # forbids alongside an ORDER BY on a non-selected column.
        active_variation_rows = (
            ShareTypeVariation.current.active_at_date(today)
            .order_by("sort_order", "id")
            .values_list("share_type_id", "size", "size_name")
        )
        for share_type_id, size, size_name in active_variation_rows:
            if not size:
                continue
            seen = seen_sizes_by_share_type.setdefault(share_type_id, set())
            if size in seen:
                continue
            seen.add(size)
            sizes_by_share_type.setdefault(share_type_id, []).append(
                {"size": size, "size_name": size_name}
            )

        # Per-share-type valid_until lower bound: the latest variation end + a
        # flag for any open-ended (never-ending) variation. One aggregate over
        # ALL variations (matching ``ShareType.clean``'s stranding query) so the
        # datepicker can disable end dates the backend would reject. Max ignores
        # NULLs; the open-ended count catches them.
        variation_bounds_by_share_type = {
            row["share_type_id"]: {
                "max_valid_until": row["max_valid_until"],
                "has_open_ended": row["open_count"] > 0,
            }
            for row in (
                ShareTypeVariation.objects.filter(share_type__in=queryset)
                .values("share_type_id")
                .annotate(
                    max_valid_until=Max("valid_until"),
                    open_count=Count("pk", filter=Q(valid_until__isnull=True)),
                )
            )
        }

        serializer = self.get_serializer(
            queryset,
            many=True,
            context={
                **self.get_serializer_context(),
                "active_sizes_by_share_type": sizes_by_share_type,
                "variation_bounds_by_share_type": variation_bounds_by_share_type,
            },
        )
        return Response(serializer.data)

    def get_queryset(self) -> QuerySet[ShareType]:
        queryset = ShareType.objects.all()

        params = validate_query_params(
            self.request,
            optional=["active_at_date", "include_future", "share_option"],
        )
        active_at_date = params["active_at_date"]  # a date (or None), 400 on bad format
        include_future = params["include_future"]
        share_option = params["share_option"]  # validated against ShareOptions, or None

        # ``include_future`` widens "active on the reference date" to "active on
        # it OR starting after it" — current + upcoming share types, excluding
        # only the already-ended ones. Reference date = ``active_at_date`` if
        # given, else today. (Mirrors ShareTypeVariationViewSet so the abos
        # picker can show future share types AND their future variations.)
        if include_future:
            reference_date = active_at_date or timezone.localdate()
            queryset = ShareType.current.active_at_date_or_future(reference_date)
        elif active_at_date:
            queryset = ShareType.current.active_at_date(active_at_date)

        if share_option:
            queryset = queryset.filter(share_option=share_option)

        holding = subscriptions_holding(OuterRef("pk"))
        return queryset.annotate(has_subscriptions=Exists(holding))

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _body_with_normalized_share_option(request)

        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(
            serializer.data, status=status.HTTP_201_CREATED, headers=headers
        )

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _body_with_normalized_share_option(request)

        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)

        if getattr(instance, "_prefetched_objects_cache", None):
            instance._prefetched_objects_cache = {}

        return Response(serializer.data)

    # A host's sync ends a share type before its sizes, so there they end with
    # it. The office's own form is refused until it has ended them itself.
    @transaction.atomic
    def perform_update(self, serializer):
        valid_until = serializer.validated_data.get("valid_until")
        if valid_until is not None and not host_capabilities()["share_types"]:
            end_sizes_with_share_type(serializer.instance, valid_until)
        serializer.save()


class ShareTypeVariationViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsStaffOrMember
    write_permission = IsOffice
    # Public registration wizard lists variations (with prices + advisory
    # per-week capacity) to prospective anonymous members. LIST only —
    # retrieve/write stay member/office-gated. Catalog fields only.
    public_read_actions = frozenset({"list"})
    serializer_class = ShareTypeVariationSerializer
    not_deletable_error = ShareTypeVariationInUse

    @extend_schema(
        parameters=[
            catalogue_param("active_at_date"),
            catalogue_param("share_option", required=False),
            catalogue_param("share_type", required=False),
            catalogue_param(
                "include_future",
                required=False,
                description="Widen the validity filter to current + future "
                "variations (active on the reference date OR starting "
                "after it), excluding only already-ended ones. Reference "
                "date = active_at_date if given, else today.",
            ),
            catalogue_param(
                "physical",
                required=False,
                description="Filter for physical variations only",
            ),
            catalogue_param(
                "virtual",
                required=False,
                description="Filter for virtual variations only",
            ),
            catalogue_param(
                "is_packed_bulk",
                required=False,
                description="Only the variations packed loose (true) or "
                "pre-packed (false); omit to return all variations.",
            ),
            # Window for the per-week ``capacity_by_week`` field (same contract
            # as the delivery-station-days endpoint). Omit all three → the field
            # is null (no term-aware capacity requested).
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param(
                "num_weeks",
                required=False,
                description="Number of weeks of per-variation capacity_by_week to "
                "return (default: 52). Needs year + delivery_week.",
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[ShareTypeVariation]:
        queryset = ShareTypeVariation.objects.select_related(
            "share_type"
        ).prefetch_related("physical_components")

        params = validate_query_params(
            self.request,
            optional=[
                "active_at_date",
                "include_future",
                "physical",
                "virtual",
                "share_option",
                "share_type",
                "is_packed_bulk",
            ],
        )
        active_at_date = params["active_at_date"]
        include_future = params["include_future"]
        physical = params["physical"]
        virtual = params["virtual"]
        share_option = params["share_option"]
        share_type = params["share_type"]
        is_packed_bulk = params["is_packed_bulk"]

        if share_option is not None:
            queryset = queryset.filter(share_type__share_option=share_option)
        if share_type is not None:
            queryset = queryset.filter(share_type=share_type)

        # ``include_future`` widens the validity filter from "active on the
        # reference date" to "active on it OR starting after it" — i.e. current
        # + upcoming variations, excluding only the already-ended ones. The
        # reference date is the explicit ``active_at_date`` if given, else today.
        if include_future:
            reference_date = active_at_date or timezone.localdate()
            queryset = queryset.filter(
                id__in=ShareTypeVariation.current.active_at_date_or_future(
                    reference_date
                ).values_list("id", flat=True)
            )
        elif active_at_date is not None:
            queryset = queryset.filter(
                id__in=ShareTypeVariation.current.active_at_date(
                    active_at_date
                ).values_list("id", flat=True)
            )

        # Truthiness, NOT ``is not None``: these are strict bools, so
        # ``?physical=false`` parses to ``False`` (present-but-false) and keying
        # on presence would wrongly restrict to PHYSICAL for it. Only an explicit
        # true opts into either filter. The two clauses are AND-ed, so asking for
        # both types at once matches nothing — a variation is one or the other.
        if physical:
            queryset = queryset.filter(
                variation_type=ShareTypeVariation.VariationType.PHYSICAL
            )
        if virtual:
            queryset = queryset.filter(
                variation_type=ShareTypeVariation.VariationType.VIRTUAL
            )
        if is_packed_bulk is not None:
            queryset = queryset.filter(is_packed_bulk=is_packed_bulk)

        queryset = queryset.annotate(share_type_name=F("share_type__name"))

        lookup_date = (
            active_at_date if active_at_date else timezone.localdate().isoformat()
        )

        # Newest-effective-wins is the caller's job (see ``active_on_date_q``):
        # without the explicit ordering the ``[:1]`` pick is non-deterministic
        # when validity windows overlap on the reference date.
        active_prices = (
            ShareTypeVariationGrossPrice.current.active_at_date(lookup_date)
            .filter(share_type_variation=OuterRef("pk"))
            .order_by("-valid_from")
        )
        active_price_subquery = active_prices.values("price_per_delivery")[:1]

        # The gross price net of its tax rate, to the cent and rounded half up
        # as the money helpers round: the planning compares it with the net
        # article prices of a share where the size has no sum of them.
        active_net_price_subquery = active_prices.annotate(
            net_price_per_delivery=Round(
                F("price_per_delivery") * 100 / NullIf(100 + F("tax_rate"), Decimal(0)),
                2,
            )
        ).values("net_price_per_delivery")[:1]

        active_price_sum_articles_subquery = (
            ShareTypeVariationGrossPrice.current.active_at_date(lookup_date)
            .filter(share_type_variation=OuterRef("pk"))
            .order_by("-valid_from")
            .values("price_sum_articles")[:1]
        )

        active_solidarity_min_subquery = (
            ShareTypeVariationGrossPrice.current.active_at_date(lookup_date)
            .filter(share_type_variation=OuterRef("pk"))
            .order_by("-valid_from")
            .values("solidarity_min_price_per_delivery")[:1]
        )

        # Trial reference price — the abos price auto-fill uses it when a
        # subscription is flagged ``is_trial`` and the tenant charges trials
        # differently. Nullable (a variation may leave it blank).
        active_price_if_trial_subquery = (
            ShareTypeVariationGrossPrice.current.active_at_date(lookup_date)
            .filter(share_type_variation=OuterRef("pk"))
            .order_by("-valid_from")
            .values("price_per_delivery_if_trial")[:1]
        )

        # Trial solidarity floor — the trial-specific counterpart of
        # ``active_solidarity_min_price_per_delivery``. When a subscription is
        # ``is_trial`` the floor is enforced against THIS, not the regular one.
        # Nullable (falls back to the trial reference on the client + server).
        active_solidarity_min_if_trial_subquery = (
            ShareTypeVariationGrossPrice.current.active_at_date(lookup_date)
            .filter(share_type_variation=OuterRef("pk"))
            .order_by("-valid_from")
            .values("solidarity_min_price_per_delivery_if_trial")[:1]
        )

        queryset = queryset.annotate(
            active_price_per_delivery=Subquery(active_price_subquery),
            active_net_price_per_delivery=Subquery(active_net_price_subquery),
            active_price_sum_articles=Subquery(active_price_sum_articles_subquery),
            active_solidarity_min_price_per_delivery=Subquery(
                active_solidarity_min_subquery
            ),
            active_price_per_delivery_if_trial=Subquery(active_price_if_trial_subquery),
            active_solidarity_min_price_per_delivery_if_trial=Subquery(
                active_solidarity_min_if_trial_subquery
            ),
            active_target_weight=active_target_weight(
                active_at_date or timezone.localdate()
            ),
            has_deliveries=Exists(
                ShareDelivery.objects.filter(share__share_type_variation=OuterRef("pk"))
            ),
        )

        queryset = queryset.annotate(
            size_order=size_order_annotation(),
        ).order_by("-valid_from", "sort_order", "size_order")

        return queryset

    # A virtual size packs as the chain member running each week, so a size
    # created, moved or deleted rebuilds its chain's shares in the same write.
    @transaction.atomic
    def perform_create(self, serializer):
        recompute_chains_with_virtual_demand({serializer.save().pk})

    @transaction.atomic
    def perform_update(self, serializer):
        old = serializer.instance
        placement = (old.share_type_id, old.size, old.valid_from, old.valid_until)
        old_chain = set(succession_chains({old.pk}))
        valid_until = serializer.validated_data.get("valid_until")
        if valid_until is not None and not host_capabilities()["manual_share_import"]:
            release_imported_demand_after(valid_until, share_type_variation_id=old.pk)
        # The dialog sends the whole row, so only a changed value is refused.
        was_optin = old.requires_optin
        if serializer.validated_data.get("requires_optin", was_optin) != was_optin:
            refuse_optin_change_in_use(old.pk)
        new = serializer.save()
        if (new.share_type_id, new.size, new.valid_from, new.valid_until) != placement:
            recompute_chains_with_virtual_demand(old_chain | {new.pk})

    @transaction.atomic
    def perform_destroy(self, instance):
        rest_of_chain = set(succession_chains({instance.pk})) - {instance.pk}
        super().perform_destroy(instance)
        recompute_chains_with_virtual_demand(rest_of_chain)


class VirtualComponentsViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """ViewSet for managing VirtualVariationComponent relationships."""

    read_permission = IsStaff
    write_permission = IsOffice

    @extend_schema(
        parameters=[
            catalogue_param(
                "virtual_variation",
                required=False,
                description="Virtual variation ID to list components for",
            ),
            catalogue_param(
                "physical_variation",
                required=False,
                description="Physical variation ID to find parent virtual variations",
            ),
        ],
        responses=VirtualVariationComponentListItemSerializer(many=True),
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        queryset = self.get_queryset()

        result = [
            {
                "id": c.id,
                "virtual_variation": c.virtual_variation_id,
                "physical_variation": c.physical_variation_id,
                "physical_variation_name": c.physical_variation.size,
                "quantity": float(c.quantity),
            }
            for c in queryset
        ]

        return Response(result)

    def get_queryset(self) -> QuerySet[VirtualVariationComponent]:
        queryset = VirtualVariationComponent.objects.all()

        params = validate_query_params(
            self.request, optional=["virtual_variation", "physical_variation"]
        )
        virtual_variation = params["virtual_variation"]
        if virtual_variation:
            queryset = queryset.filter(virtual_variation_id=virtual_variation)

        physical_variation = params["physical_variation"]
        if physical_variation:
            queryset = queryset.filter(physical_variation_id=physical_variation)

        return queryset

    @extend_schema(
        description="Bulk create/replace virtual variation components.",
        request=VirtualVariationComponentsRequestSerializer,
        responses={
            200: VirtualVariationComponentsResponseSerializer,
            201: VirtualVariationComponentsResponseSerializer,
            400: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = VirtualVariationComponentsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        virtual_variation_id = serializer.validated_data["virtual_variation"]
        components = serializer.validated_data["components"]

        virtual_variation = get_or_404(
            ShareTypeVariation,
            virtual_variation_id,
            "Share type variation",
            error_cls=ShareTypeVariationNotFound,
        )

        # The sizes whose demand this moves, and whose materialised Shares go
        # stale with it: the composed size itself, its components so far (read
        # BEFORE the rewrite) and the new ones.
        affected_variation_ids: set[str] = {
            virtual_variation.pk,
            *VirtualVariationComponent.objects.filter(
                virtual_variation_id=virtual_variation_id
            ).values_list("physical_variation_id", flat=True),
        }

        VirtualVariationComponent.objects.filter(
            virtual_variation_id=virtual_variation_id
        ).delete()

        if not components:
            virtual_variation.variation_type = ShareTypeVariation.VariationType.PHYSICAL
            virtual_variation.save()
            recompute_chain_shares(affected_variation_ids)
            return Response(
                {
                    "virtual_variation": virtual_variation_id,
                    "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
                    "components": [],
                },
                status=status.HTTP_200_OK,
            )

        virtual_variation.variation_type = ShareTypeVariation.VariationType.VIRTUAL
        virtual_variation.save()

        created_components = []
        for component_data in components:
            physical_variation_id = component_data["physical_variation"]
            # The item serializer defaults ``quantity``, so the key is always
            # present on validated data. A literal fallback here would put a
            # float on the path to a Decimal column.
            quantity = component_data["quantity"]

            try:
                physical_variation = ShareTypeVariation.objects.get(
                    id=physical_variation_id
                )
            except ShareTypeVariation.DoesNotExist as exc:
                raise CommissioningError(
                    f"ShareTypeVariation with id {physical_variation_id} does not exist",
                    code="virtual_component.physical_variation_not_found",
                ) from exc

            if (
                physical_variation.variation_type
                != ShareTypeVariation.VariationType.PHYSICAL
            ):
                raise VirtualComponentNotPhysical(
                    f"Variation {physical_variation_id} is not a physical variation"
                )

            component = VirtualVariationComponent.objects.create(
                virtual_variation=virtual_variation,
                physical_variation=physical_variation,
                quantity=quantity,
            )
            affected_variation_ids.add(physical_variation.id)
            created_components.append(
                {
                    "id": component.id,
                    "physical_variation": physical_variation_id,
                    "physical_variation_name": physical_variation.size,
                    "quantity": float(component.quantity),
                }
            )

        recompute_chain_shares(affected_variation_ids)
        return Response(
            {
                "virtual_variation": virtual_variation_id,
                "variation_type": ShareTypeVariation.VariationType.VIRTUAL,
                "components": created_components,
            },
            status=status.HTTP_201_CREATED,
        )
