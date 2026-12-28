from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin
from core.serializers import ErrorResponseSerializer

from ..query_params import validate_query_params
from ..schemas import catalogue_param
from ..serializers import (
    WeeklyPlanCopyResultSerializer,
    WeeklyPlanCopySerializer,
    WeeklyPlanGridSerializer,
    WeeklyPlanReplaceSerializer,
)
from ..services import build_week_grid, copy_week, replace_week


class WeeklyPlanViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """The weekly-plan grid: a dense (category × row × weekday) matrix of
    employee assignments for one ISO week. The grid is materialized server-side
    from sparse ``WeeklyPlan`` rows; the client fetches it, edits locally, and
    writes the whole week back (replace-all)."""

    read_permission = IsStaff
    write_permission = IsOffice
    # This viewset defines no ``list``/``retrieve``, so without naming ``grid``
    # here ``read_permission`` is never consulted at all and the whole weekly
    # plan is office-only. ``create`` / ``copy`` stay on ``write_permission``.
    read_actions = frozenset({"grid"})

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("week", required=True),
        ],
        responses=WeeklyPlanGridSerializer,
    )
    @action(detail=False, methods=["get"], url_path="grid")
    def grid(self, request: Request) -> Response:
        # A named GET action (not ``list``) so the response is a single grid
        # object, not an array — drf-spectacular array-wraps the ``list`` action.
        params = validate_query_params(request, required=["year", "week"])
        grid = build_week_grid(params["year"], params["week"])
        return Response(WeeklyPlanGridSerializer(grid).data)

    @extend_schema(
        request=WeeklyPlanReplaceSerializer,
        responses={
            200: WeeklyPlanGridSerializer,
            400: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request) -> Response:
        serializer = WeeklyPlanReplaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        replace_week(
            data["year"],
            data["week"],
            data["assignments"],
            base_revision=data.get("base_revision"),
        )
        grid = build_week_grid(data["year"], data["week"])
        return Response(WeeklyPlanGridSerializer(grid).data, status=status.HTTP_200_OK)

    @extend_schema(
        request=WeeklyPlanCopySerializer,
        responses={
            200: WeeklyPlanCopyResultSerializer,
            400: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"], url_path="copy")
    def copy(self, request: Request) -> Response:
        serializer = WeeklyPlanCopySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        restoration = copy_week(
            data["year"],
            data["from_week"],
            data["to_week"],
            from_year=data.get("from_year", data["year"]),
        )
        grid = build_week_grid(data["year"], data["to_week"])
        return Response(
            WeeklyPlanCopyResultSerializer({**grid, **restoration}).data,
            status=status.HTTP_200_OK,
        )
