from __future__ import annotations

from typing import Any

from django.db.models import Case, CharField, F, QuerySet, Value, When
from django.db.models.functions import Concat
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin
from core.pagination import OptionalLimitOffsetPagination

from ..models import ShareDelivery
from ..schemas import catalogue_param
from ..serializers import ShareDeliveryOverviewSerializer
from ..serializers.shares_serializer import (
    ShareDeliveryDetailsRowSerializer,
    StationMemberMatrixSerializer,
)
from ..services import PackingListBoxesMatrixService
from ..utils.query_params import validate_query_params
from ..utils.size_label import size_label_expression


class ShareDeliveryDetailsViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsStaff
    write_permission = IsOffice
    # Read-only GET behind the isStaff-gated delivery-station details page.
    read_actions = frozenset({"matrix"})
    serializer_class = ShareDeliveryOverviewSerializer
    # Read-only: the UI consumes only the aggregated ``list`` grid below. The
    # inherited create/update/destroy verbs would mutate demand-driving
    # ShareDelivery fields (delivery_station_day / joker_taken / is_opted_in)
    # WITHOUT a recompute — close that latent gap by disabling them. Editing
    # goes through the recompute-aware ShareDeliveryViewSet /
    # ShareDeliveryOverviewViewSet.
    http_method_names = ["get", "head", "options"]
    # A station pickup sheet is one row per member, and a big tenant's week has
    # thousands. ``?limit=`` bounds the payload; a caller that sends neither
    # limit nor offset still gets the plain array.
    pagination_class = OptionalLimitOffsetPagination

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=True),
            catalogue_param("delivery_station"),
        ],
        responses={200: ShareDeliveryDetailsRowSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        rows: dict[str, dict[str, Any]] = {}
        for delivery in self.get_queryset():
            member_name = delivery.name
            row = rows.setdefault(member_name, {"id": delivery.id, "name": member_name})
            row[f"variation_{delivery.share_type_variation_id}"] = delivery.quantity

        # Paginate the MERGED rows rather than the deliveries behind them: one
        # row is one member, so ``count`` and the page size mean what the
        # caller actually receives.
        merged = list(rows.values())
        page = self.paginate_queryset(merged)
        if page is not None:
            return self.get_paginated_response(page)
        return Response(merged)

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=True),
            catalogue_param("delivery_station", required=True),
        ],
        responses={200: StationMemberMatrixSerializer},
        description=(
            "Member × box-combination matrix for one delivery station: one row "
            "per member, one column per box combination (a base box plus its "
            "packed-in add-ons), each cell the member's box count of that "
            "combination. Uses the SAME combination columns as the packing "
            "boxes matrix."
        ),
    )
    @action(detail=False, methods=["get"], url_path="matrix")
    def matrix(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "day_number", "delivery_station"],
        )
        result = PackingListBoxesMatrixService.get_station_member_matrix(
            year=params["year"],
            delivery_week=params["delivery_week"],
            day_number=params["day_number"],
            delivery_station=params["delivery_station"],
        )
        return Response(result, status=status.HTTP_200_OK)

    def get_queryset(self) -> QuerySet[ShareDelivery]:
        # Schema generation calls this with no request behind it, where the
        # required week scope below would raise.
        if getattr(self, "swagger_fake_view", False):
            return ShareDelivery.objects.none()

        # Only deliveries that actually ship belong on a station pickup sheet —
        # ``.shippable()`` excludes jokered + opted-out (on-off) rows via the
        # canonical ship predicate, the same rule demand/billing enforce.
        # Without it a jokered or not-confirmed delivery prints at full quantity.
        queryset = ShareDelivery.objects.shippable()
        list_route = self.action == "list"
        params = validate_query_params(
            self.request,
            # The week scope is required on the list route, as the schema
            # declares it: a pickup sheet without one is every shippable
            # delivery in the tenant merged by member name. A detail route
            # reaches this method with no query string, so there it stays open.
            required=["year", "delivery_week", "day_number"] if list_route else [],
            optional=(
                ["delivery_station"]
                if list_route
                else ["year", "delivery_week", "day_number", "delivery_station"]
            ),
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]
        delivery_station = params["delivery_station"]

        # Each filter narrows on its own, so a partial scope returns the
        # subset that was asked for rather than every station in the tenant.
        if year is not None:
            queryset = queryset.filter(share__year=year)
        if delivery_week is not None:
            queryset = queryset.filter(share__delivery_week=delivery_week)
        if day_number is not None:
            queryset = queryset.filter(share__delivery_day__day_number=day_number)
        if delivery_station:
            queryset = queryset.filter(
                delivery_station_day__delivery_station=delivery_station
            )
        # Ordered unconditionally: a page of an unordered queryset is an
        # arbitrary slice, so pagination needs this even when no filter ran.
        queryset = queryset.order_by(
            "subscription__member__last_name",
            "subscription__member__first_name",
        )

        queryset = queryset.annotate(
            name=Case(
                When(
                    subscription__member__pickup_name__isnull=False,
                    then=F("subscription__member__pickup_name"),
                ),
                default=Concat(
                    F("subscription__member__last_name"),
                    Value(" "),
                    F("subscription__member__first_name"),
                    output_field=CharField(),
                ),
                output_field=CharField(),
            ),
            share_type_variation_id=F("subscription__share_type_variation__id"),
            share_type_variation_string=Concat(
                F("subscription__share_type_variation__share_type__name"),
                Value(" - "),
                size_label_expression("subscription__share_type_variation"),
                output_field=CharField(),
            ),
            quantity=F("subscription__quantity"),
        )

        return queryset
