from __future__ import annotations

import datetime
from typing import Any

from django.db.models import F, QuerySet
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsStaff, RolePermissionsMixin
from apps.shared.iso_week_filters import iso_week_window
from core.pagination import OptionalLimitOffsetPagination

from ..schemas import catalogue_param
from ..serializers import (
    TheoreticalCleanAmountSerializer,
    TheoreticalHarvestSerializer,
    TheoreticalPurchaseSerializer,
    TheoreticalWashAmountSerializer,
)
from ..utils.query_params import validate_query_params
from .base_viewsets import serializer_model

_DEFAULT_WEEKS_BACK = 2


class _TheoreticalBaseViewSet(RolePermissionsMixin, viewsets.ReadOnlyModelViewSet):
    """Base viewset for theoretical amount models filtered by year and share article.

    Read-only: the planning services write these rows together with their stock
    movements, and a plain save here would leave the movement behind.
    """

    pagination_class = OptionalLimitOffsetPagination
    read_permission: type[BasePermission] = IsStaff
    # No write route exists; declared so every request meets a role gate.
    write_permission: type[BasePermission] = IsStaff

    def get_queryset(self) -> QuerySet:
        queryset = serializer_model(self.serializer_class).objects.all()

        params = validate_query_params(self.request, optional=["year", "share_article"])
        year = params["year"]
        share_article = params["share_article"]

        if year is not None:
            queryset = queryset.filter(year=year)

        # The recency window trims the LIST payload only — a detail route must
        # still reach a row outside it.
        if self.action == "list":
            today = timezone.localdate()
            current_year, current_week = today.isocalendar()[:2]
            if year is None:
                # Default: only return data from the last N weeks. The cutoff
                # falls in the PREVIOUS ISO year during weeks 1-N, so the window
                # has to span the year boundary — pinning it to the cutoff year
                # alone would hide every current-year row each January. It stops
                # at the current year: planning rows exist for future years and
                # this list is unpaginated unless the caller asks for a limit.
                cutoff = today - datetime.timedelta(weeks=_DEFAULT_WEEKS_BACK)
                cutoff_year, cutoff_week = cutoff.isocalendar()[:2]
                # Week 53 ends every ISO year, of 52 weeks or of 53.
                queryset = queryset.filter(
                    iso_week_window((cutoff_year, cutoff_week), (current_year, 53))
                )
            elif year == current_year:
                # Same N-week floor for an explicitly requested current year,
                # to keep payloads small.
                min_week = current_week - _DEFAULT_WEEKS_BACK
                if min_week > 0:
                    queryset = queryset.filter(delivery_week__gte=min_week)

        if share_article is not None:
            queryset = queryset.filter(share_article__id=share_article)

        # Deterministic ordering so LIMIT/OFFSET pagination can't overlap or
        # skip rows (Postgres gives no order guarantee without an ORDER BY).
        return queryset.annotate(share_article_name=F("share_article__name")).order_by(
            "year", "delivery_week", "day_number", "id"
        )

    @extend_schema(
        parameters=[
            catalogue_param("year", required=False),
            catalogue_param("share_article", required=False),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


class TheoreticalHarvestViewSet(_TheoreticalBaseViewSet):
    serializer_class = TheoreticalHarvestSerializer


class TheoreticalCleanAmountViewSet(_TheoreticalBaseViewSet):
    serializer_class = TheoreticalCleanAmountSerializer


class TheoreticalPurchaseViewSet(_TheoreticalBaseViewSet):
    serializer_class = TheoreticalPurchaseSerializer


class TheoreticalWashAmountViewSet(_TheoreticalBaseViewSet):
    serializer_class = TheoreticalWashAmountSerializer
