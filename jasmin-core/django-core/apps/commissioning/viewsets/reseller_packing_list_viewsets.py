from __future__ import annotations

from typing import Any

from django.db.models import Prefetch
from django.db.models.functions import Coalesce
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin

from ..models import Order, OrderContent
from ..schemas import catalogue_param
from ..serializers import CommissioningListResellersEntry
from ..utils.query_params import validate_query_params


class CommissioningListResellersViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """ViewSet for the RESELLER commissioning list (pick list grouped by
    reseller) — distinct from the commissioning-list PACKING view."""

    read_permission = IsStaff
    write_permission = IsOffice

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=True),
        ],
        description="Get commissioning list grouped by reseller for a given week and day_number.",
        responses={200: CommissioningListResellersEntry(many=True)},
    )
    def list(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "day_number"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]

        orders = (
            Order.objects.filter(
                year=year,
                delivery_week=delivery_week,
                day_number=day_number,
            )
            .select_related("reseller__contact")
            .prefetch_related(
                Prefetch(
                    "ordercontent_set",
                    # A line set back to 0 has nothing to pack.
                    queryset=OrderContent.objects.exclude(amount=0)
                    .select_related("share_article", "offer__share_article")
                    .order_by(
                        Coalesce("offer__share_article__name", "share_article__name"),
                        "size",
                        "id",
                    ),
                )
            )
        )

        result = [_build_commissioning_resellers_entry(order) for order in orders]
        return Response(result)


def _build_commissioning_resellers_entry(order: Order) -> dict[str, Any]:
    """Build a single commissioning list entry from an order."""
    contact = order.reseller.contact
    return {
        "id": str(order.reseller.id),
        # The company, or the person a reseller without one is registered as.
        "name": contact.name or "",
        "address": contact.address,
        "zip_code": contact.zip_code,
        "city": contact.city,
        "order": {
            "id": str(order.id),
            "number": order.display_number,
            "note": order.note or "",
            "contents": [
                _build_content_entry(content)
                for content in order.ordercontent_set.all()
            ],
        },
    }


def _build_content_entry(content: OrderContent) -> dict[str, Any]:
    """Build a single order content entry for the commissioning list.

    ``share_article`` and ``amount_per_pu`` are delegated to
    ``OrderContent.resolve_*`` so this endpoint and every other reader
    (line pricing, serializers, snapshot/movement creation) agree on the
    fallback chain. ``unit`` and ``size`` are read directly off the row
    — they are required OrderContent columns, not derived.
    """
    share_article = content.resolve_share_article()
    return {
        "id": str(content.id),
        "share_article_id": str(share_article.id) if share_article else None,
        "share_article_name": share_article.name if share_article else "",
        "organic_status": share_article.organic_status if share_article else None,
        "amount": float(content.amount) if content.amount else 0,
        "amount_per_pu": float(content.resolve_amount_per_pu()),
        "size": content.size,
        "unit": content.unit,
        "sort": content.sort,
        "note": content.note or "",
    }
