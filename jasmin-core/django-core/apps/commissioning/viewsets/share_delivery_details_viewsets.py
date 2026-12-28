from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin

from ..schemas import catalogue_param
from ..serializers.packing_matrix_serializer import StationMemberMatrixSerializer
from ..services import PackingListBoxesMatrixService
from ..utils.query_params import validate_query_params


class ShareDeliveryDetailsViewSet(RolePermissionsMixin, viewsets.ViewSet):
    read_permission = IsStaff
    write_permission = IsOffice
    # Read-only GET behind the isStaff-gated delivery-station details page.
    read_actions = frozenset({"matrix"})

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
