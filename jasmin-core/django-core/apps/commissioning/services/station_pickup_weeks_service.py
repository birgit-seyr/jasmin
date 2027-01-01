"""The pickup list of a delivery station over several weeks: one sheet hung at
the station for a stretch of weeks, on which the members tick off each week's
box, for farms whose members keep the same box from week to week.

Unlike the one-week list, a member who takes a joker in one of the weeks stays
on the sheet: that week says so instead of offering a box to tick.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from django.db import models
from django.db.models import Q

from ..models import ShareDelivery, ShareTypeVariation
from ..utils.share_type_variation_amounts import VirtualComponents
from ..utils.sort_order import alphabetical_key
from .packing_list_boxes_matrix_service import PackingListBoxesMatrixService
from .target_weights import TargetWeights, target_weights_for


class PickupWeekStatus(models.TextChoices):
    """What a member does with their boxes in one week of the list."""

    COLLECTS = "collects"
    JOKER = "joker"
    DONATION_JOKER = "donation_joker"
    NONE = "none"


# The kinds of a week's boxes in the order a week is read: a box collected
# wins over one skipped with a joker or donated.
_KINDS = (
    (PickupWeekStatus.COLLECTS, ShareDelivery.objects.shippable),
    (PickupWeekStatus.JOKER, ShareDelivery.objects.jokered),
    (PickupWeekStatus.DONATION_JOKER, ShareDelivery.objects.donation_jokered),
)

_NO_BOXES: dict[str, Any] = {"status": PickupWeekStatus.NONE, "boxes": {}}


class StationPickupWeeksService(PackingListBoxesMatrixService):
    @classmethod
    def get_station_member_weeks(
        cls,
        weeks: list[tuple[int, int]],
        day_number: int,
        delivery_station: str,
    ) -> dict[str, Any]:
        """Every member with a box at ``delivery_station`` on ``day_number`` in
        any of ``weeks`` (``(year, delivery_week)`` pairs), with, week by week,
        what they do with it and their boxes by combination. The columns are
        the combinations met over all the weeks, their ``count`` the boxes
        over all of them."""
        member_names: dict[str, str] = {}
        member_weeks: dict[str, list[dict[str, Any] | None]] = {}
        combinations: Counter = Counter()
        variation_by_id: dict[str, Any] = {}
        week_index = {week: index for index, week in enumerate(weeks)}
        by_kind = cls._deliveries_by_kind_and_week(weeks, day_number, delivery_station)
        virtual_maps, target_weights = cls._load_for_weeks(by_kind, weeks)
        for status, deliveries_by_week in by_kind:
            for (year, delivery_week), deliveries in deliveries_by_week.items():
                index = week_index[(year, delivery_week)]
                names, box_counts, variations = cls._member_box_counts(
                    deliveries,
                    year,
                    delivery_week,
                    (virtual_maps[(year, delivery_week)], target_weights),
                )
                member_names.update(names)
                variation_by_id.update(variations)
                for member_id, signature_counts in box_counts.items():
                    entries = member_weeks.setdefault(member_id, [None] * len(weeks))
                    if entries[index] is not None:
                        continue
                    entries[index] = {
                        "status": status,
                        "boxes": {
                            cls._column_key(*signature): count
                            for signature, count in signature_counts.items()
                        },
                    }
                    combinations.update(signature_counts)

        rows = [
            {
                "id": member_id,
                "name": member_names[member_id],
                "weeks": [entry or _NO_BOXES for entry in member_weeks[member_id]],
            }
            for member_id in sorted(
                member_names,
                key=lambda member_id: alphabetical_key(member_names[member_id]),
            )
        ]
        return {
            "weeks": [
                {"year": year, "delivery_week": delivery_week}
                for year, delivery_week in weeks
            ],
            "columns": cls._build_columns(combinations, variation_by_id),
            "rows": rows,
        }

    @staticmethod
    def _load_for_weeks(
        by_kind: list[
            tuple[PickupWeekStatus, dict[tuple[int, int], list[ShareDelivery]]]
        ],
        weeks: list[tuple[int, int]],
    ) -> tuple[
        dict[tuple[int, int], dict[str, list[tuple[Any, Decimal]]]], TargetWeights
    ]:
        """For all the weeks at once: each week's virtual components, and the
        target weights of every size the boxes pack, the components'
        included."""
        deliveries = [
            delivery
            for _status, deliveries_by_week in by_kind
            for week_deliveries in deliveries_by_week.values()
            for delivery in week_deliveries
        ]
        virtual_ids = {
            delivery.share.share_type_variation_id
            for delivery in deliveries
            if delivery.share.share_type_variation.variation_type
            == ShareTypeVariation.VariationType.VIRTUAL
        }
        components = VirtualComponents.of(virtual_ids) if virtual_ids else None
        virtual_maps = {
            week: components.week_map(*week) if components else {} for week in weeks
        }
        variation_ids = {
            delivery.share.share_type_variation_id for delivery in deliveries
        } | {
            physical.id
            for week_map in virtual_maps.values()
            for parts in week_map.values()
            for physical, _quantity in parts
        }
        return virtual_maps, target_weights_for(variation_ids)

    @staticmethod
    def _deliveries_by_kind_and_week(
        weeks: list[tuple[int, int]], day_number: int, delivery_station: str
    ) -> list[tuple[PickupWeekStatus, dict[tuple[int, int], list[ShareDelivery]]]]:
        """The station's box deliveries on ``day_number`` in ``weeks``, one
        query per kind for all the weeks, grouped by ``(year, delivery_week)``.
        The filters are those of ``_shippable_box_deliveries``, which reads one
        week at a time."""
        in_weeks = Q()
        for year, delivery_week in weeks:
            in_weeks |= Q(share__year=year, share__delivery_week=delivery_week)
        by_kind: list[
            tuple[PickupWeekStatus, dict[tuple[int, int], list[ShareDelivery]]]
        ] = []
        for status, base in _KINDS:
            deliveries_by_week: defaultdict[tuple[int, int], list[ShareDelivery]] = (
                defaultdict(list)
            )
            deliveries = (
                base()
                .filter(
                    in_weeks,
                    subscription__isnull=False,
                    delivery_station_day__isnull=False,
                    share__delivery_day__day_number=day_number,
                    delivery_station_day__delivery_station_id=delivery_station,
                )
                .select_related(
                    "subscription__member",
                    "share__share_type_variation__share_type",
                )
            )
            for delivery in deliveries:
                week = (delivery.share.year, delivery.share.delivery_week)
                deliveries_by_week[week].append(delivery)
            by_kind.append((status, deliveries_by_week))
        return by_kind
