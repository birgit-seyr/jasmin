from __future__ import annotations

import datetime
from collections import defaultdict
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..models import (
    DeliveryStation,
    DeliveryStationDay,
    SharesDeliveryDay,
    ShareType,
    ShareTypeVariation,
    VirtualVariationComponent,
)
from .iso_week_utils import week_day_to_date


def _demand_service():
    """Lazy import to avoid utils ↔ services circular import."""
    from ..services.share_demand_service import ShareDemandService

    return ShareDemandService


def _aggregated_rows(
    *,
    year: int | None,
    delivery_week: int | None,
    delivery_day: SharesDeliveryDay | str | None,
    tour: int | None,
    delivery_station: DeliveryStation | str | None,
    variation_ids: Iterable[str] | None = None,
) -> list[dict]:
    """Thin wrapper around :meth:`ShareDemandService.aggregated_rows`.

    Always excludes BOTH regular joker deliveries (``joker_taken``) and
    donation jokers (``donation_joker_taken``): neither is produced, so they
    must not appear in any share-type-variation total. ``donation_joker=False``
    is passed explicitly (not left to the default) so the intent is unambiguous.
    """
    return _demand_service().aggregated_rows(
        year=year,
        delivery_week=delivery_week,
        delivery_day_id=_to_id(delivery_day),
        delivery_station_id=_to_id(delivery_station),
        tour_number=tour,
        variation_ids=list(variation_ids) if variation_ids else None,
        joker=False,
        donation_joker=False,
    )


def _to_id(obj: Any) -> str | None:
    """Accept either a model instance or a raw id string."""
    if obj is None:
        return None
    return obj.id if hasattr(obj, "id") else obj


_Part = tuple[ShareTypeVariation, Decimal]
_Term = tuple[datetime.date, datetime.date | None]


def fold_count(total: Decimal) -> int:
    """A physical size's share count once its virtual sizes are folded in:
    the fractions summed over the whole group, then rounded half up, so every
    total, list and grid counts the same boxes. Built-in ``round()`` would
    round a half to even (2.5 → 2)."""
    return int(total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def succession_chains(variation_ids: set[str]) -> dict[str, list[ShareTypeVariation]]:
    """Every physical size in the succession chains of ``variation_ids``,
    mapped to its chain: the physical sizes of one share type with one size,
    oldest first, which succeed each other season by season."""
    by_key: dict[tuple[str, str], list[ShareTypeVariation]] = defaultdict(list)
    for variation in (
        ShareTypeVariation.objects.filter(
            variation_type=ShareTypeVariation.VariationType.PHYSICAL,
            share_type_id__in=ShareTypeVariation.objects.filter(
                id__in=variation_ids
            ).values("share_type_id"),
        )
        # The packing boxes read each member's share type.
        .select_related("share_type")
        .order_by("valid_from")
    ):
        by_key[(variation.share_type_id, variation.size)].append(variation)
    return {
        member.id: chain
        for chain in by_key.values()
        if any(member.id in variation_ids for member in chain)
        for member in chain
    }


class VirtualComponents:
    """The physical components of virtual sizes, followed along their
    succession chains: in a week a virtual size packs as the member of each
    chain running then, so it keeps its parts when a physical size is
    succeeded for a new season. Of several components on one chain, the one
    naming that member gives the quantity, else the newest naming an earlier
    member, so each chain counts once. In a week no member runs, the virtual
    size packs as the size the newest component started by then names."""

    def __init__(
        self,
        components: dict[str, list[tuple[str, Decimal]]],
        terms: dict[str, _Term],
        chains: dict[str, list[ShareTypeVariation]],
        within: set[str] | None = None,
    ) -> None:
        self._components = components
        self._terms = terms
        self._chains = chains
        self._within = within

    @classmethod
    def of(cls, virtual_ids: Iterable[str]) -> VirtualComponents:
        """The components of ``virtual_ids``."""
        return cls._load({"virtual_variation_id__in": set(virtual_ids)}, None)

    @classmethod
    def feeding(cls, physical_ids: Iterable[str]) -> VirtualComponents:
        """The components whose chain holds one of ``physical_ids``, resolved
        onto those only."""
        within = set(physical_ids)
        chains = succession_chains(within) if within else {}
        return cls._load({"physical_variation_id__in": list(chains)}, within, chains)

    @classmethod
    def _load(
        cls,
        lookup: dict[str, Any],
        within: set[str] | None,
        chains: dict[str, list[ShareTypeVariation]] | None = None,
    ) -> VirtualComponents:
        components: dict[str, list[tuple[str, Decimal]]] = defaultdict(list)
        terms: dict[str, _Term] = {}
        for (
            virtual_id,
            physical_id,
            quantity,
            valid_from,
            valid_until,
        ) in VirtualVariationComponent.objects.filter(**lookup).values_list(
            "virtual_variation_id",
            "physical_variation_id",
            "quantity",
            "virtual_variation__valid_from",
            "virtual_variation__valid_until",
        ):
            components[virtual_id].append((physical_id, quantity))
            terms[virtual_id] = (valid_from, valid_until)
        if chains is None:
            named = {
                physical_id for parts in components.values() for physical_id, _ in parts
            }
            chains = succession_chains(named) if named else {}
        return cls(components, terms, chains, within)

    def virtual_ids(self) -> set[str]:
        return set(self._components)

    def in_week(
        self, virtual_id: str, year: int | None, delivery_week: int | None
    ) -> list[_Part]:
        """``virtual_id``'s components in the week, one per chain, as
        ``(physical size, quantity)``; without a week, the sizes the newest
        components name."""
        monday = (
            week_day_to_date(year, delivery_week, 0) if year and delivery_week else None
        )
        parts: list[_Part] = []
        for chain, named in self._named_by_chain(virtual_id):
            running = next(
                (size for size in chain if monday and size.is_active_at(monday)), None
            )
            part = (
                _holding(monday, named)
                if running is None
                else (running, _holding(running.valid_from, named)[1])
            )
            if self._keeps(part[0]):
                parts.append(part)
        return parts

    def week_map(
        self, year: int | None, delivery_week: int | None
    ) -> dict[str, list[_Part]]:
        """:meth:`in_week` for every virtual size."""
        return {
            virtual_id: self.in_week(virtual_id, year, delivery_week)
            for virtual_id in self._components
        }

    def over_term(self, virtual_id: str) -> list[_Part]:
        """``virtual_id``'s components on each member of their chains that runs
        while the virtual size does — for a count each member multiplies over
        its own weeks."""
        term_from, term_until = self._terms[virtual_id]
        return [
            (member, _holding(member.valid_from, named)[1])
            for chain, named in self._named_by_chain(virtual_id)
            for member in chain
            if self._keeps(member)
            and (term_until is None or member.valid_from <= term_until)
            and (member.valid_until is None or member.valid_until >= term_from)
        ]

    def _named_by_chain(
        self, virtual_id: str
    ) -> list[tuple[list[ShareTypeVariation], list[_Part]]]:
        """``virtual_id``'s components grouped by chain, each as the sizes they
        name with their quantities, oldest first."""
        by_chain: dict[
            tuple[str, str], tuple[list[ShareTypeVariation], list[_Part]]
        ] = {}
        for physical_id, quantity in self._components.get(virtual_id, ()):
            chain = self._chains.get(physical_id)
            if not chain:
                continue
            named = next(size for size in chain if size.id == physical_id)
            key = (named.share_type_id, named.size)
            by_chain.setdefault(key, (chain, []))[1].append((named, quantity))
        return [
            (chain, sorted(named, key=lambda part: part[0].valid_from))
            for chain, named in by_chain.values()
        ]

    def _keeps(self, member: ShareTypeVariation) -> bool:
        return self._within is None or member.id in self._within


def _holding(on: datetime.date | None, named: list[_Part]) -> _Part:
    """Of a chain's components ``named``, oldest first, the one holding on
    ``on``: the newest naming a member started by then, else the oldest;
    without a date, the newest."""
    started = [part for part in named if on is None or part[0].valid_from <= on]
    return started[-1] if started else named[0]


def fold_virtual_ids_to_physical(
    variation_ids: Iterable[str], year: int, delivery_week: int
) -> set[str]:
    """``variation_ids`` with each virtual size replaced by the physical sizes it
    packs as in the week — the physical column set of the delivery stations
    overview."""
    ids = set(variation_ids)
    if not ids:
        return ids
    parts_by_virtual = VirtualComponents.of(ids).week_map(year, delivery_week)
    folded = ids - set(parts_by_virtual)
    for parts in parts_by_virtual.values():
        folded.update(member.id for member, _ in parts)
    return folded


def get_total_quantity_of_share_type_variations(
    share_option: str | None = None,
    share_type: ShareType | str | None = None,
    year: int | None = None,
    delivery_week: int | None = None,
    delivery_day: SharesDeliveryDay | str | None = None,
    tour: int | None = None,
    delivery_station: DeliveryStation | str | None = None,
) -> list[dict[str, Any]]:
    """Get total quantities grouped by share type variation (S, M, L, ...).

    Includes both physical and virtual variations.
    Excludes joker deliveries.
    """
    variation_qs = ShareTypeVariation.objects.all()
    if share_option is not None:
        variation_qs = variation_qs.filter(share_type__share_option=share_option)
    if share_type is not None:
        variation_qs = variation_qs.filter(share_type=share_type)

    variation_lookup = {v.id: v for v in variation_qs.only("id", "size", "size_name")}
    if not variation_lookup:
        return []

    rows = _aggregated_rows(
        year=year,
        delivery_week=delivery_week,
        delivery_day=delivery_day,
        tour=tour,
        delivery_station=delivery_station,
        variation_ids=variation_lookup.keys(),
    )

    totals: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["variation_id"] in variation_lookup:
            totals[r["variation_id"]] += r["count"]

    return sorted(
        (
            {
                "share__share_type_variation_id": variation_id,
                "share__share_type_variation__size": variation_lookup[
                    variation_id
                ].size,
                "share__share_type_variation__size_name": variation_lookup[
                    variation_id
                ].size_name,
                "total_quantity": total,
            }
            for variation_id, total in totals.items()
        ),
        key=lambda r: r["share__share_type_variation__size"],
    )


def get_physical_share_type_variation_totals(
    share_type: ShareType | str | None = None,
    share_option: str | None = None,
    year: int | None = None,
    delivery_week: int | None = None,
    delivery_day: SharesDeliveryDay | str | None = None,
    tour: int | None = None,
    delivery_station: DeliveryStation | str | None = None,
) -> list[dict[str, Any]]:
    """
    Get total physical share_type_variations to pack, resolving virtual
    share_type_variations into their physical components.

    For each physical share_type_variation, sums direct subscriptions plus
    virtual share_type_variation subscriptions weighted by their component
    quantity.

    Returns:
        List of dicts with share_type_variation id, size, name and
        total_quantity.
    """
    filters: dict[str, Any] = {}
    if share_type is not None:
        filters["share_type"] = share_type
    if share_option is not None:
        filters["share_type__share_option"] = share_option

    physical_variations = list(
        ShareTypeVariation.objects.filter(variation_type="physical", **filters)
    )
    if not physical_variations:
        return []

    physical_ids = {physical_variation.id for physical_variation in physical_variations}

    # The virtual components, then ONE demand-aggregation query for ALL
    # variations at once, aggregated per physical variation in Python. The
    # day/tour/station filters are pushed into the single aggregation query.
    components = VirtualComponents.feeding(physical_ids)
    parts_by_virtual = components.week_map(year, delivery_week)
    all_variation_ids = physical_ids | components.virtual_ids()

    rows = _aggregated_rows(
        year=year,
        delivery_week=delivery_week,
        delivery_day=delivery_day,
        tour=tour,
        delivery_station=delivery_station,
        variation_ids=all_variation_ids,
    )

    totals: dict[object, Decimal] = defaultdict(Decimal)
    for row in rows:
        var_id = row["variation_id"]
        count = Decimal(row["count"])
        if var_id in physical_ids:
            totals[var_id] += count
        # Virtual variations distribute their count to physical components.
        # (No-op for the external CSV backend — it only emits physical rows.)
        for physical_variation, qty in parts_by_virtual.get(var_id, ()):
            totals[physical_variation.id] += count * qty

    return [
        {
            "share__share_type_variation_id": str(physical_variation.id),
            "share__share_type_variation__size": physical_variation.size,
            "share__share_type_variation__size_name": physical_variation.size_name,
            # Carries the size code; the row's display name is ``__size_name``.
            "share__share_type_variation__name": physical_variation.size,
            "total_quantity": fold_count(totals.get(physical_variation.id, Decimal(0))),
        }
        for physical_variation in physical_variations
    ]


def get_variation_quantity_for_station_day(
    station_day: DeliveryStationDay,
    year: int,
    delivery_week: int,
    variation: ShareTypeVariation,
) -> int:
    """
    Get total quantity for a variation at a specific station on a specific day.

    Filters by DeliveryStationDay (not just DeliveryStation).
    Excludes joker deliveries (cancelled/skipped).
    Does NOT include virtual variation components - counts direct subscriptions only.

    Args:
        station_day: DeliveryStationDay instance (specific station on specific day)
        year: Delivery year
        delivery_week: Delivery week number
        variation: ShareTypeVariation instance

    Returns:
        Total quantity of subscriptions

    Example:
        >>> get_variation_quantity_for_station_day(
        ...     station_day_obj,
        ...     2024,
        ...     10,
        ...     medium_veg_variation
        ... )
        12
    """
    # Routes through ``ShareDemandService`` so external-CSV tenants get
    # their counts from ``ExternalShareDemand`` instead of ``ShareDelivery``.
    return _demand_service().quantity_for_station_day(
        station_day_id=station_day.id,
        year=year,
        delivery_week=delivery_week,
        variation_id=variation.id,
    )


def get_variation_quantities_by_station_day(
    *, year: int, delivery_week: int, variation_ids: list[str]
) -> dict[tuple[str, str], int]:
    """Batch counterpart of :func:`get_variation_quantity_for_station_day`: the
    whole ``(station_day_id, variation_id) -> quantity`` grid in ONE query
    (routed through ``ShareDemandService`` so external-CSV tenants are covered).
    Backs the delivery stations/tours overview grid.

    ``variation_ids`` are the PHYSICAL overview columns. A virtual-variation
    subscription's demand is recorded against the VIRTUAL variation, but it packs
    as its physical components — so pull the virtuals that feed these columns into
    the query and redistribute their count onto the components (× quantity),
    mirroring :func:`get_physical_share_type_variation_totals`. No-op (a plain
    per-variation grid) when no virtual variations feed these columns."""
    if not variation_ids:
        return {}
    physical_ids = set(variation_ids)
    components = VirtualComponents.feeding(physical_ids)
    parts_by_virtual = components.week_map(year, delivery_week)
    rows = _demand_service().aggregated_rows(
        year=year,
        delivery_week=delivery_week,
        variation_ids=list(physical_ids | components.virtual_ids()),
        joker=False,
        donation_joker=False,
    )
    grid: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for row in rows:
        station_day_id = row["station_day_id"]
        variation_id = row["variation_id"]
        count = Decimal(row["count"])
        if variation_id in physical_ids:
            grid[(station_day_id, variation_id)] += count
        for physical, quantity in parts_by_virtual.get(variation_id, ()):
            grid[(station_day_id, physical.id)] += count * quantity
    return {key: fold_count(total) for key, total in grid.items()}


def batch_get_physical_variation_totals_for_weeks(
    physical_variations: Iterable[ShareTypeVariation] | Any,
    year: int,
    delivery_weeks: Iterable[int],
) -> dict[int, dict[str, dict[tuple, int]]]:
    """
    Batch-compute all variation totals for MANY weeks in three queries total —
    instead of 2-3 queries per week. This is the recompute hot path: a
    default-share-content save spans a whole season of weeks.

    Returns ``{delivery_week: {"basic": ..., "tour": ..., "station": ...}}``
    with the same three lookup dicts per week as the single-week variant:
    - "basic": {(day_id, pv_id): total} — no tour/station filter
    - "tour": {(day_id, pv_id, tour_number): total}
    - "station": {(day_id, pv_id, station_id): total}
    """
    physical_variation_ids = {
        physical_variation.id for physical_variation in physical_variations
    }
    weeks = list(delivery_weeks)
    if not physical_variation_ids or not weeks:
        return {}

    # 1. Pre-fetch the virtual components feeding these physical variations,
    #    resolved per week onto the member of their chain running then.
    components = VirtualComponents.feeding(physical_variation_ids)
    parts_by_week = {week: components.week_map(year, week) for week in weeks}

    all_variation_ids = physical_variation_ids | components.virtual_ids()

    # 2. Single aggregated query through ShareDemandService for ALL weeks.
    #    The subscription backend resolves variation_id to subscription's
    #    variation; the external CSV backend returns rows keyed by the
    #    physical variation only (so no virtual row is folded).
    raw_rows = _demand_service().aggregated_rows(
        year=year,
        delivery_weeks=weeks,
        variation_ids=all_variation_ids,
        joker=False,
        donation_joker=False,
    )

    # 3. Build per-week result lookups, resolving virtual → physical
    per_week_basic: dict[int, dict[tuple, Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )
    per_week_tour: dict[int, dict[tuple, Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )
    per_week_station: dict[int, dict[tuple, Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )

    for row in raw_rows:
        week = row["delivery_week"]
        day_id = row["day_id"]
        var_id = row["variation_id"]
        tour = row["tour_number"]
        station_id = row["station_id"]
        count = row["count"]

        # Collect (physical_variation_id, weighted_count) pairs to accumulate
        targets: list[tuple[object, Decimal]] = []

        if var_id in physical_variation_ids:
            targets.append((var_id, Decimal(count)))

        for physical_variation, qty in parts_by_week[week].get(var_id, ()):
            targets.append((physical_variation.id, Decimal(count) * qty))

        for physical_variation_id, weighted in targets:
            per_week_basic[week][(day_id, physical_variation_id)] += weighted
            if tour is not None:
                per_week_tour[week][(day_id, physical_variation_id, tour)] += weighted
            if station_id is not None:
                per_week_station[week][(day_id, physical_variation_id, station_id)] += (
                    weighted
                )

    return {
        week: {
            "basic": {k: fold_count(v) for k, v in per_week_basic[week].items()},
            "tour": {k: fold_count(v) for k, v in per_week_tour[week].items()},
            "station": {k: fold_count(v) for k, v in per_week_station[week].items()},
        }
        for week in weeks
    }


def batch_get_physical_variation_totals_for_week(
    physical_variations: Iterable[ShareTypeVariation] | Any,
    year: int,
    delivery_week: int,
) -> dict[str, dict[tuple, int]]:
    """Single-week convenience wrapper around the multi-week batch."""
    totals = batch_get_physical_variation_totals_for_weeks(
        physical_variations, year, [delivery_week]
    )
    return totals.get(delivery_week, {"basic": {}, "tour": {}, "station": {}})
