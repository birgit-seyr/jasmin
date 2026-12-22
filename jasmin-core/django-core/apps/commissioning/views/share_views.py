from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import TypedDict

from django.db.models import QuerySet
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework.request import Request
from rest_framework.views import APIView, Response

from apps.authz.permissions import APIViewRolePermissionsMixin, IsOffice, IsStaff
from core.serializers import ErrorResponseSerializer

from ..models import DeliveryStationDay, ShareContent, ShareTypeVariation
from ..schemas import catalogue_param
from ..serializers.shares_serializer import (
    ShareTypeVariationsTotalsResponseSerializer,
)
from ..utils import (
    batch_get_physical_variation_totals_for_week,
    get_physical_share_type_variation_totals,
    get_total_quantity_of_share_type_variations,
)
from ..utils.iso_week_utils import saturday_of_iso_week
from ..utils.query_params import validate_query_params


class _TotalsParams(TypedDict):
    """The share-size totals' query: ids are the request's strings."""

    share_option: str | None
    share_type: str | None
    year: int
    delivery_week: int
    delivery_day: str
    tour: int | None
    delivery_station: str | None


class _PlanningParams(TypedDict):
    year: int
    delivery_week: int
    share_option: str


def _amounts(rows: list[dict], stations: set[str]) -> set[Decimal]:
    """The amounts ``rows`` hold, each of ``stations`` without a row counted at
    0. A NULL amount, a forecast row whose plan was cleared, is 0 too."""
    amounts = {row["amount"] or Decimal(0) for row in rows}
    if stations - {row["delivery_station_id"] for row in rows}:
        amounts.add(Decimal(0))
    return amounts


def _holds_one_amount(rows: list[dict], stations: set[str]) -> bool:
    """Whether ``rows`` hold one amount at every one of ``stations``."""
    return len(_amounts(rows, stations)) <= 1


class ShareContentGranularityView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsStaff
    write_permission = IsOffice
    """Check if ShareContent data supports week-, day- and tour-level
    granularity."""

    @extend_schema(
        summary="Check ShareContent Granularity",
        description="""
        Check if ShareContent data for a given year and week supports:
        - Week-level granularity (same amounts on every delivery day)
        - Day-level granularity (same amounts per day)
        - Tour-level granularity (same amounts per tour)

        Returns:
        - weeks_ok: true if all items have the same amount on every delivery
          day of the week and at every station
        - days_ok: true if all items have same amount per day
        - tours_ok: true if all items have same amount per tour
        """,
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("share_option", required=False),
            catalogue_param("day_number", required=False),
        ],
        responses={
            200: inline_serializer(
                name="GranularityCheckResponse",
                fields={
                    "weeks_ok": drf_serializers.BooleanField(),
                    "days_ok": drf_serializers.BooleanField(),
                    "tours_ok": drf_serializers.BooleanField(),
                },
            ),
            400: ErrorResponseSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        # Granularity is a per-share_option property: a simple share (honey,
        # delivered uniformly to every station) is day-consistent even when
        # the complex harvest share in the same week varies per station/tour,
        # so the consistency check is scoped by ``share_option`` and a simple
        # share is never judged by a complex share's per-station amounts.
        params = validate_query_params(
            request,
            required=["year", "delivery_week"],
            optional=["share_option", "day_number"],
        )

        content_rows = list(
            self._share_content_rows(
                params["year"],
                params["delivery_week"],
                share_option=params["share_option"],
                # Optional: scope the consistency check to a SINGLE delivery day
                # (the packing list passes this so it gets per-delivery-day
                # granularity). Omitted by PlanningShareContentBase, which wants
                # the across-all-delivery-days result.
                delivery_day=params["day_number"],
            )
        )

        if not content_rows:
            return Response({"weeks_ok": True, "days_ok": True, "tours_ok": True})

        weeks_ok, days_ok, tours_ok = self._check_granularity(
            content_rows,
            params["year"],
            params["delivery_week"],
            delivery_day=params["day_number"],
        )

        return Response(
            {"weeks_ok": weeks_ok, "days_ok": days_ok, "tours_ok": tours_ok}
        )

    @staticmethod
    def _share_content_rows(
        year: int,
        delivery_week: int,
        share_option: str | None = None,
        delivery_day: int | None = None,
    ) -> QuerySet:
        queryset = ShareContent.objects.filter(
            share__year=year,
            share__delivery_week=delivery_week,
        )
        if share_option:
            queryset = queryset.filter(
                share__share_type_variation__share_type__share_option=share_option
            )
        if delivery_day is not None:
            queryset = queryset.filter(share__delivery_day__day_number=delivery_day)
        return queryset.select_related(
            "share__share_type_variation",
            "share__delivery_day",
            "delivery_station",
        ).values(
            "share_article_id",
            "share__share_type_variation_id",
            "share__delivery_day_id",
            "amount",
            "delivery_station_id",
            "unit",
            "size",
        )

    @staticmethod
    def _check_granularity(
        content_rows: list[dict],
        year: int,
        delivery_week: int,
        delivery_day: int | None = None,
    ) -> tuple[bool, bool, bool]:
        """Whether each planned slot holds one amount for the week, one per
        delivery day, and one per tour, at every station a week, whole-day or
        tour amount goes to when saved: the stations of the day's station days
        active on the week's Saturday. A station of the day without the slot's
        row counts at 0, so a slot planned at some stations only holds more
        than one amount. A week amount goes to every delivery day with active
        station days, so a day among them without the slot counts at 0 too;
        scoped to ``delivery_day``, the week is that day."""
        tour_by_station_day: dict[tuple[str, str], int] = {}
        stations_by_day: dict[str, set[str]] = defaultdict(set)
        stations_by_tour: dict[tuple[str, int], set[str]] = defaultdict(set)
        for (
            day_id,
            station_id,
            tour,
            station_is_active,
        ) in DeliveryStationDay.current.active_at_date(
            saturday_of_iso_week(year, delivery_week)
        ).values_list(
            "delivery_day_id",
            "delivery_station_id",
            "tour_number",
            "delivery_station__is_active",
        ):
            tour_by_station_day[(station_id, day_id)] = tour
            if station_is_active:
                stations_by_day[day_id].add(station_id)
                stations_by_tour[(day_id, tour)].add(station_id)

        by_day: dict[tuple, list[dict]] = defaultdict(list)
        by_tour: dict[tuple, list[dict]] = defaultdict(list)
        for row in content_rows:
            day_id = row["share__delivery_day_id"]
            slot = (
                row["share_article_id"],
                row["share__share_type_variation_id"],
                row["unit"],
                row["size"],
                day_id,
            )
            by_day[slot].append(row)
            tour = tour_by_station_day.get((row["delivery_station_id"], day_id))
            by_tour[(*slot, tour)].append(row)

        days_ok = all(
            _holds_one_amount(rows, stations_by_day[slot[4]])
            for slot, rows in by_day.items()
        )
        tours_ok = all(
            _holds_one_amount(rows, stations_by_tour[(slot[4], slot[5])])
            for slot, rows in by_tour.items()
        )

        week_days = (
            {row["share__delivery_day_id"] for row in content_rows}
            if delivery_day is not None
            else set(stations_by_day)
        )
        days_by_week_slot: dict[tuple, set[str]] = defaultdict(set)
        amounts_by_week_slot: dict[tuple, set[Decimal]] = defaultdict(set)
        for slot, rows in by_day.items():
            days_by_week_slot[slot[:4]].add(slot[4])
            amounts_by_week_slot[slot[:4]] |= _amounts(rows, stations_by_day[slot[4]])
        for week_slot, days in days_by_week_slot.items():
            if week_days - days:
                amounts_by_week_slot[week_slot].add(Decimal(0))
        weeks_ok = all(len(amounts) <= 1 for amounts in amounts_by_week_slot.values())
        return weeks_ok, days_ok, tours_ok


class ShareTypeVariationsTotalsView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsStaff
    write_permission = IsStaff
    """
    Get share_type_variation totals for a specific delivery scenario.

    Returns the count/quantity of different share_type_variations
    (small, large, etc.) for a given delivery week, day, tour, and station
    combination.
    """

    @extend_schema(
        summary="Get share_type_variation totals",
        description="""
        Get the total count/quantity of share_type_variations for a specific
        delivery scenario. Returns variation counts filtered by the provided
        parameters.

        Use this endpoint to get share_type_variation counts for a specific
        tour, station, or day.
        """,
        parameters=[
            catalogue_param("share_option", required=False),
            catalogue_param("share_type", required=False),
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("delivery_day", required=True),
            catalogue_param("tour", required=False),
            catalogue_param("delivery_station", required=False),
            catalogue_param(
                "physical_share_type_variations",
                required=False,
                description="If true, return physical share_type_variation totals "
                "resolving virtual subscriptions into their physical "
                "components.",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=ShareTypeVariationsTotalsResponseSerializer,
                description="Variation totals",
            ),
            400: ErrorResponseSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        params = self._extract_and_validate_params(request)

        physical_share_type_variations = validate_query_params(
            request, optional=["physical_share_type_variations"]
        )["physical_share_type_variations"]

        if physical_share_type_variations:
            variations_data = get_physical_share_type_variation_totals(
                share_type=params["share_type"],
                share_option=params["share_option"],
                year=params["year"],
                delivery_week=params["delivery_week"],
                delivery_day=params["delivery_day"],
                tour=params["tour"],
                delivery_station=params["delivery_station"],
            )
        else:
            variations_data = get_total_quantity_of_share_type_variations(
                share_option=params["share_option"],
                share_type=params["share_type"],
                year=params["year"],
                delivery_week=params["delivery_week"],
                delivery_day=params["delivery_day"],
                tour=params["tour"],
                delivery_station=params["delivery_station"],
            )

        return Response({"variations": variations_data})

    @staticmethod
    def _extract_and_validate_params(request: Request) -> _TotalsParams:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "delivery_day"],
            optional=["share_option", "share_type", "tour", "delivery_station"],
        )

        return {
            "share_option": params["share_option"],
            "share_type": params["share_type"],
            "year": params["year"],
            "delivery_week": params["delivery_week"],
            "delivery_day": params["delivery_day"],
            "tour": params["tour"],
            "delivery_station": params["delivery_station"],
        }


class ShareTypeVariationAmountsForPlanningView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsStaff
    write_permission = IsOffice
    """
    Get comprehensive variation amounts for planning across all scenarios.

    Generates keys for basic, tour-level, and station-level planning modes,
    providing a complete overview of share_type_variation requirements for
    the week.
    """

    @extend_schema(
        summary="Get all share variation amounts for planning",
        description="""
        Get comprehensive planning data for all variations, days, tours, and stations
        for a given week. Returns a dictionary with keys for different planning modes:

        - **Basic mode**: `day_{day_id}_variation_{variation_id}`
        - **Tour mode**: `day_{day_id}_variation_{variation_id}_tour_{tour_number}`
        - **Station mode**: `day_{day_id}_variation_{variation_id}_station_{station_id}`

        Use this endpoint to get a complete overview for weekly planning across all
        delivery scenarios.
        """,
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("share_option", required=True),
        ],
        responses={
            200: OpenApiResponse(
                description="Planning data with variation counts for all combinations",
                response={
                    "type": "object",
                    "additionalProperties": {
                        "type": "integer",
                        "description": "Variation count for this key combination",
                    },
                    "example": {
                        "day_monday-id_variation_small-id": 15,
                        "day_monday-id_variation_small-id_tour_1": 10,
                        "day_monday-id_variation_small-id_tour_2": 5,
                        "day_monday-id_variation_small-id_station_downtown": 8,
                        "day_monday-id_variation_large-id": 8,
                    },
                },
            ),
            400: ErrorResponseSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        params = self._extract_and_validate_params(request)

        week_saturday = saturday_of_iso_week(params["year"], params["delivery_week"])

        active_delivery_station_days = self._get_active_delivery_station_days(
            week_saturday
        )
        physical_variations = self._get_physical_variations(
            week_saturday, params["share_option"]
        )

        result = self._build_variation_totals_by_key(
            active_delivery_station_days,
            physical_variations,
            params["year"],
            params["delivery_week"],
        )

        return Response(result)

    @staticmethod
    def _extract_and_validate_params(request: Request) -> _PlanningParams:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "share_option"],
        )

        return {
            "year": params["year"],
            "delivery_week": params["delivery_week"],
            "share_option": params["share_option"],
        }

    @staticmethod
    def _get_active_delivery_station_days(week_saturday) -> QuerySet:
        return DeliveryStationDay.current.active_at_date(week_saturday).select_related(
            "delivery_station", "delivery_day"
        )

    @staticmethod
    def _get_physical_variations(week_saturday, share_option: str) -> QuerySet:
        return (
            ShareTypeVariation.current.active_at_date(week_saturday)
            .filter(
                share_type__share_option=share_option,
                variation_type="physical",
            )
            .order_by("size")
        )

    def _build_variation_totals_by_key(
        self,
        active_delivery_station_days: QuerySet,
        physical_variations: QuerySet,
        year: int,
        delivery_week: int,
    ) -> dict[str, int]:
        counts_by_key: dict[str, int] = {}

        # Batch-compute ALL variation totals in 2-3 queries
        totals = batch_get_physical_variation_totals_for_week(
            physical_variations, year, delivery_week
        )

        delivery_days_grouped = self._group_by_delivery_day(
            active_delivery_station_days
        )

        for delivery_day, delivery_station_days in delivery_days_grouped.items():
            day_id: str = delivery_station_days[0].delivery_day_id
            delivery_stations = [
                delivery_station_day.delivery_station
                for delivery_station_day in delivery_station_days
            ]
            used_tours: list[int] = sorted(
                {
                    delivery_station_day.tour_number
                    for delivery_station_day in delivery_station_days
                }
            )

            for physical_variation in physical_variations:
                # Basic key - lookup from batch results
                basic_key = f"day_{day_id}_variation_{physical_variation.id}"
                counts_by_key[basic_key] = totals["basic"].get(
                    (delivery_day.id, physical_variation.id), 0
                )

                # Tour keys
                for tour_number in used_tours:
                    tour_key = f"day_{day_id}_variation_{physical_variation.id}_tour_{tour_number}"
                    counts_by_key[tour_key] = totals["tour"].get(
                        (delivery_day.id, physical_variation.id, tour_number), 0
                    )

                # Station keys
                for station in delivery_stations:
                    station_key = f"day_{day_id}_variation_{physical_variation.id}_station_{station.id}"
                    counts_by_key[station_key] = totals["station"].get(
                        (delivery_day.id, physical_variation.id, station.id), 0
                    )

        return counts_by_key

    @staticmethod
    def _group_by_delivery_day(
        active_delivery_station_days: QuerySet,
    ) -> dict[object, list]:
        grouped: dict[object, list] = defaultdict(list)
        for delivery_station_day in active_delivery_station_days:
            grouped[delivery_station_day.delivery_day].append(delivery_station_day)
        return grouped
