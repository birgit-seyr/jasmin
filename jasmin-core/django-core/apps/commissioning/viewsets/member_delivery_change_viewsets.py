from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from core.serializers import ErrorResponseSerializer
from core.tenant_db import connection

from ..serializers.member_delivery_change_serializer import (
    ShareDeliveryMemberChangeSerializer,
)
from ..serializers.shares_serializer import ShareDeliverySerializer
from ..services.member_delivery_changes import (
    member_change_settings,
    refuse_member_change,
)
from ..services.subscription_station_move import lock_with_renewal

# A member's own change to one of their deliveries — a joker, a donation joker,
# another station day — and the deadline for it on every delivery the viewset
# returns. Mixed into ``ShareDeliveryViewSet``, whose ``perform_update`` applies
# the change and whose ``_MEMBER_ACTIONS`` lets members reach the action.
#
# Deliberately a comment, not a docstring: drf-spectacular describes a viewset
# without its own docstring by the first docstring in its MRO. Typed as a
# ModelViewSet for mypy, but a plain mixin at runtime, so it is not itself
# discovered as a view by the permission guard.
if TYPE_CHECKING:
    _MemberDeliveryChangeBase = viewsets.ModelViewSet
else:
    _MemberDeliveryChangeBase = object


class MemberDeliveryChangeMixin(_MemberDeliveryChangeBase):
    def get_serializer_context(self) -> dict[str, Any]:
        """Read the tenant's deadline days once per response for
        ``ShareDeliverySerializer.member_change_deadline``. Schema generation
        runs on the public schema, which has no tenant settings."""
        context = dict(super().get_serializer_context())
        if connection.tenant.schema_name != "public":
            context["member_changes_deadline_days"] = (
                member_change_settings().member_changes_deadline_days_before_delivery
            )
        return context

    @extend_schema(
        description=(
            "A member's own change to one of their deliveries: take or give "
            "back a joker or a donation joker, or move the delivery to another "
            "station day (with ``apply_to_future`` the following weeks too). "
            "Allowed up to and including ``member_change_deadline``; a station "
            "change only while the tenant allows it, a joker only while the "
            "subscription has one left. Office users may call it too and get "
            "the same rules."
        ),
        request=ShareDeliveryMemberChangeSerializer,
        responses={
            200: ShareDeliverySerializer,
            # Jokers not offered, a station day not running that week, or a
            # joker and a donation joker at once.
            400: ErrorResponseSerializer,
            # Station changes are off.
            403: ErrorResponseSerializer,
            # Another member's delivery.
            404: ErrorResponseSerializer,
            # Deadline passed, allowance used up, or the station day is full.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="member_change")
    def member_change(self, request: Request, pk: str | None = None) -> Response:
        # ``get_object`` runs the queryset's ``scope_to_member`` filter, so a
        # member reaches only their own deliveries.
        share_delivery = self.get_object()
        serializer = ShareDeliveryMemberChangeSerializer(
            share_delivery, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            # Before the joker count below locks the subscription on its own.
            if serializer.validated_data.get("apply_to_future") and (
                share_delivery.subscription_id is not None
            ):
                lock_with_renewal(share_delivery.subscription_id)
            refuse_member_change(
                share_delivery, serializer.validated_data, member_change_settings()
            )
            self.perform_update(serializer)
        changed = self.get_object()
        changed.renewal_kept_station = getattr(
            serializer.instance, "renewal_kept_station", None
        )
        return Response(self.get_serializer(changed).data, status=status.HTTP_200_OK)
