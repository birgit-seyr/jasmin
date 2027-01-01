"""Packing boxes MATRIX — one column per box COMBINATION.

Where :class:`PackingListService.get_packing_list` pivots ShareContent by
individual share_type_variation (one column per variation, scoped to a single
share_type), this service pivots by the distinct box *combination* that
actually occurs across all share types: a base (non-additional) box plus the
additional shares ("Zusatz") physically packed into it.

The "combination" is not a stored concept — it is derived by grouping the
week's shippable ``ShareDelivery`` rows per ``(member, delivery_station_day)``:
within one such group the non-additional delivery is the base box and the
additional ones are packed into it. Only combinations that occur produce a
column (no cartesian blow-up).

Output shape (consumed by ``PackingListBoxes.tsx``)::

    {
      "columns": [ { key, base_variation_id, base_size, base_sort_order,
                     base_share_type_id, base_share_type_name,
                     base_share_type_sort_index, base_is_packed_bulk,
                     add_ons: [...], count } ],
      "rows":    [ { id, share_article_id, share_article_name, unit, size,
                     note, "<combo_key>": <per-box quantity>, ...,
                     backups: [ { share_article_id, share_article_name, unit,
                                  size, amounts: { "<combo_key>": ... } } ] } ],
    }

Each cell is the per-BOX quantity of that article in that combination (base
contents + add-on contents); the per-combination ``count`` is rendered by the
frontend as the pinned first row. A backup's amount is None where the delivery
stations plan different ones.

Virtual variations are FOLDED into their physical components before box
derivation (see ``_boxlines_for_delivery``): a subscription to a virtual
variation (``variation_type="virtual"``, no ShareContent of its own) is packed as
its physical component boxes (× ``VirtualVariationComponent.quantity``). So the
columns are always physical variations with real ShareContent, and an add-on
rides a physical base — never the virtual wrapper. This folding is shared by
every derivation below, so the packing list, the amount-shares matrix, the
station overview and DeliveryStationDetails all agree. It is a no-op for tenants
without virtual variations.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from django.db.models import QuerySet

from ..models import ShareContent, ShareDelivery, ShareTypeVariation
from ..models.choices import ShareTypeVariationSizeOptions
from ..utils.delivery_utils import tour_station_ids
from ..utils.iso_week_utils import saturday_of_iso_week
from ..utils.packing_backups import BACKUP_COLUMNS, PackingBackups
from ..utils.packing_divergence import record_amount
from ..utils.packing_queries import packing_share_contents
from ..utils.share_type_variation_amounts import VirtualComponents
from ..utils.sort_order import alphabetical_key, create_share_article_sorter
from .target_weights import TargetWeights, target_weights_in_week

# (article_id, unit, size, variation_id) -> per-box amount
_AmountByCell = dict[tuple[str, str, str, str], Decimal]
# (article_id, unit, size) -> stable row metadata
_ArticleMeta = dict[tuple[str, str, str], dict[str, Any]]
# (base_variation_id | None, sorted add-on variation ids)
_Signature = tuple["str | None", tuple[str, ...]]

# Rank each ShareTypeVariationSizeOptions code by its declared order (XS < S < M < L < …) so a
# size tie-break sorts naturally. ``size`` is a plain CharField — there is NO
# ``size_order`` column on ShareTypeVariation — so the ordering is derived here.
_SIZE_ORDER: dict[str, int] = {
    choice: index for index, choice in enumerate(ShareTypeVariationSizeOptions.values)
}


def _size_rank(size: str | None) -> int:
    return _SIZE_ORDER.get(size or "", 999)


# One box in a member-group: the delivered variation + how many identical
# boxes the subscription is (quantity), plus the flags we split/order on.
class _BoxLine:
    __slots__ = ("variation", "share_type", "is_additional", "quantity")

    def __init__(self, variation, share_type, quantity: int) -> None:
        self.variation = variation
        self.share_type = share_type
        self.is_additional = share_type.is_additional_share_type
        self.quantity = quantity


class PackingListBoxesMatrixService:
    @classmethod
    def get_boxes_matrix(
        cls,
        year: int,
        delivery_week: int,
        day_number: int,
        is_past: bool = False,
        delivery_station: str | None = None,
        tour: int | None = None,
        is_packed_bulk: bool | None = None,
        packing_station: int | None = None,
    ) -> dict[str, Any]:
        """The day's box combinations, with the articles packed into them.

        ``packing_station`` narrows the rows to the articles packed at that
        station. The columns and their box counts stay those of the whole day,
        since every box passes through each station.
        """
        active_at_date = saturday_of_iso_week(year, delivery_week)

        tour_stations: list[str] | None = None
        if tour is not None:
            tour_stations = tour_station_ids(
                active_at_date, day_number=day_number, tour=tour
            )

        combinations, variation_by_id = cls._derive_combinations(
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            delivery_station=delivery_station,
            tour_station_ids=tour_stations,
            is_packed_bulk=is_packed_bulk,
        )

        contents = packing_share_contents(
            year,
            delivery_week,
            day_number,
            is_past=is_past,
            is_packed_bulk=is_packed_bulk,
            delivery_station=delivery_station,
            tour_station_ids=tour_stations,
        )
        if packing_station is not None:
            contents = contents.filter(packing_station=packing_station)
        amount_by_cell, article_meta, backups = cls._collect_amounts(
            contents,
            variation_ids=list(variation_by_id.keys()),
            one_station=delivery_station is not None,
        )

        columns = cls._build_columns(combinations, variation_by_id)
        rows = cls._build_rows(columns, amount_by_cell, article_meta, backups)
        return {"columns": columns, "rows": rows}

    @classmethod
    def get_station_member_matrix(
        cls,
        year: int,
        delivery_week: int,
        day_number: int,
        delivery_station: str,
        is_packed_bulk: bool | None = None,
    ) -> dict[str, Any]:
        """Member × combination matrix for ONE station: one row per member, one
        column per box combination, each cell the number of that member's boxes
        of that combination. Reuses the packing-matrix combination derivation
        (``_boxes_for_group`` + ``_build_columns``), so DeliveryStationDetails
        renders the exact same combination columns as the packing list. The
        list hangs at the station, so a member who gave a pickup name
        (pseudonym) is listed under it.
        """
        deliveries = cls._shippable_box_deliveries(
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            select_related=(
                "subscription__member",
                "share__share_type_variation__share_type",
            ),
            delivery_station=delivery_station,
            is_packed_bulk=is_packed_bulk,
        )
        member_names, member_signature_counts, variation_by_id = cls._member_box_counts(
            deliveries, year, delivery_week
        )
        combinations: Counter = Counter()
        for signature_counts in member_signature_counts.values():
            combinations.update(signature_counts)

        columns = cls._build_columns(combinations, variation_by_id)
        rows: list[dict[str, Any]] = []
        for member_id in sorted(
            member_names, key=lambda mid: alphabetical_key(member_names[mid])
        ):
            row: dict[str, Any] = {"id": member_id, "name": member_names[member_id]}
            for signature, count in member_signature_counts[member_id].items():
                row[cls._column_key(signature[0], signature[1])] = count
            rows.append(row)

        return {"columns": columns, "rows": rows}

    @classmethod
    def get_station_combination_counts(
        cls,
        year: int,
        delivery_week: int,
        day_number: int,
        is_packed_bulk: bool | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
        """Per-STATION box-combination counts for a whole delivery day (every
        station / tour). Returns ``(columns, {delivery_station_id: {column_key:
        box_count}})`` — the DeliveryStations overview renders one row per
        station with the SAME combination columns as the packing list, each cell
        the number of boxes of that combination shipping to that station.

        Reuses the packing-matrix combination derivation (group by
        ``(member, station)`` → ``_boxes_for_group`` → ``_build_columns``), so
        the overview, the packing list and DeliveryStationDetails all share one
        column definition.
        """
        deliveries = cls._shippable_box_deliveries(
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            select_related=(
                "subscription",
                "share__share_type_variation__share_type",
                "delivery_station_day",
            ),
            is_packed_bulk=is_packed_bulk,
        )

        groups, variation_by_id = cls._group_into_boxlines(
            deliveries,
            year,
            delivery_week,
            lambda delivery: (
                delivery.subscription.member_id,
                delivery.delivery_station_day.delivery_station_id,
            ),
        )

        target_weights = target_weights_in_week(variation_by_id, year, delivery_week)
        combinations: Counter = Counter()
        station_signature_counts: defaultdict[str, Counter] = defaultdict(Counter)
        for (_member_id, station_id), lines in groups.items():
            for signature, boxes in cls._boxes_for_group(lines, target_weights):
                station_signature_counts[station_id][signature] += boxes
                combinations[signature] += boxes

        columns = cls._build_columns(combinations, variation_by_id)
        counts_by_station: dict[str, dict[str, int]] = {
            station_id: {
                cls._column_key(signature[0], signature[1]): count
                for signature, count in signature_counts.items()
            }
            for station_id, signature_counts in station_signature_counts.items()
        }
        return columns, counts_by_station

    @classmethod
    def get_weekly_combination_matrix(
        cls,
        year: int,
        delivery_week: int,
        mode: str = "day",
        is_packed_bulk: bool | None = None,
        joker: bool = False,
        donation_joker: bool = False,
    ) -> dict[str, Any]:
        """Whole-week box-combination matrix for the AmountShareTypeVariations view.

        ROWS are the week's delivery days (optionally split per tour or per
        delivery station via ``mode``); COLUMNS are the box combinations that
        occur across the week (the SAME columns PackingListBoxes / the tour
        overview render); each cell is the box count of that combination in the
        row's scope. Reuses the packing-list box derivation, so the columns and
        cell counts line up with the rest of the app.

        ``mode``: ``"day"`` (one row per day, all stations summed), ``"tours"``
        (one row per (day, tour)), or ``"stations"`` (one row per (day,
        station)). Returns ``{"columns": [...], "rows": [...]}`` where each row
        carries ``id``, ``day_number``, ``tour`` / ``delivery_station_*`` and
        dynamic ``combo_<key>`` counts.

        ``joker=True`` counts the boxes that were skipped via a taken joker
        instead of the shipping ones — same columns, same derivation, so the
        joker view is the shipping view with a swapped delivery scope.
        """
        deliveries = cls._shippable_box_deliveries(
            year=year,
            delivery_week=delivery_week,
            select_related=(
                "subscription",
                "share__share_type_variation__share_type",
                "share__delivery_day",
                "delivery_station_day__delivery_station",
            ),
            is_packed_bulk=is_packed_bulk,
            joker=joker,
            donation_joker=donation_joker,
        )

        virtual_map = cls._virtual_component_map(deliveries, year, delivery_week)
        variation_by_id: dict[str, Any] = {}
        # ONE pass over the week's deliveries: group a member's boxes per
        # (day, station) so base + add-ons combine, and remember each row's day/
        # tour/station metadata — no per-day/per-station re-query (avoids N+1).
        member_groups: defaultdict[tuple[str, str, str], list[_BoxLine]] = defaultdict(
            list
        )
        day_number_by_id: dict[str, int] = {}
        station_meta: dict[tuple[str, str], tuple[int, str | None, int | None]] = {}
        for delivery in deliveries:
            station_day = delivery.delivery_station_day
            day = delivery.share.delivery_day
            day_id = day.id
            station_id = station_day.delivery_station_id
            member_groups[(day_id, station_id, delivery.subscription.member_id)].extend(
                cls._boxlines_for_delivery(delivery, virtual_map, variation_by_id)
            )
            day_number_by_id[day_id] = day.day_number
            station_meta[(day_id, station_id)] = (
                station_day.tour_number,
                station_day.delivery_station.short_name,
                station_day.stop_order,
            )

        # Box signatures per (day, station); ``total`` (week-wide) defines the
        # union of columns.
        scope_counts: defaultdict[tuple[str, str], Counter] = defaultdict(Counter)
        total: Counter = Counter()
        target_weights = target_weights_in_week(variation_by_id, year, delivery_week)
        for (day_id, station_id, _member_id), lines in member_groups.items():
            for signature, boxes in cls._boxes_for_group(lines, target_weights):
                scope_counts[(day_id, station_id)][signature] += boxes
                total[signature] += boxes

        columns = cls._build_columns(total, variation_by_id)

        def counts_to_keys(counter: Counter) -> dict[str, int]:
            return {
                cls._column_key(signature[0], signature[1]): count
                for signature, count in counter.items()
            }

        rows: list[dict[str, Any]] = []
        for day_id in sorted(day_number_by_id, key=lambda did: day_number_by_id[did]):
            day_number = day_number_by_id[day_id]
            day_station_keys = [key for key in scope_counts if key[0] == day_id]

            if mode == "stations":
                for key in sorted(
                    day_station_keys,
                    key=lambda k: (
                        station_meta[k][2] or 0,
                        alphabetical_key(station_meta[k][1] or ""),
                    ),
                ):
                    _tour, station_name, _order = station_meta[key]
                    rows.append(
                        {
                            "id": f"{day_id}_station_{key[1]}",
                            "day_number": day_number,
                            "tour": None,
                            "delivery_station_id": key[1],
                            "delivery_station_name": station_name,
                            **counts_to_keys(scope_counts[key]),
                        }
                    )
            elif mode == "tours":
                tour_counters: defaultdict[int, Counter] = defaultdict(Counter)
                for key in day_station_keys:
                    tour_number = station_meta[key][0]
                    tour_counters[tour_number].update(scope_counts[key])
                rows.extend(
                    {
                        "id": f"{day_id}_tour_{tour_number}",
                        "day_number": day_number,
                        "tour": tour_number,
                        "delivery_station_id": None,
                        "delivery_station_name": None,
                        **counts_to_keys(tour_counters[tour_number]),
                    }
                    for tour_number in sorted(tour_counters)
                )
            else:  # "day"
                day_counter: Counter = Counter()
                for key in day_station_keys:
                    day_counter.update(scope_counts[key])
                rows.append(
                    {
                        "id": str(day_id),
                        "day_number": day_number,
                        "tour": None,
                        "delivery_station_id": None,
                        "delivery_station_name": None,
                        **counts_to_keys(day_counter),
                    }
                )

        return {"columns": columns, "rows": rows}

    # ── Shared shippable-delivery query + box-line grouping ───────────────
    @classmethod
    def _member_box_counts(
        cls,
        deliveries,
        year: int,
        delivery_week: int,
        loaded: (
            tuple[dict[str, list[tuple[Any, Decimal]]], TargetWeights] | None
        ) = None,
    ) -> tuple[dict[str, str], dict[str, Counter], dict[str, Any]]:
        """Each member's boxes among ``deliveries`` (which select their
        member and variation): the members' names, their box counts by
        combination signature, and the variations met. The list hangs at the
        station, so a member who gave a pickup name is named by it.
        ``loaded`` holds the week's virtual components and the target weights,
        where a caller reading many weeks loads them once for all."""
        virtual_map, loaded_weights = loaded or (
            cls._virtual_component_map(deliveries, year, delivery_week),
            None,
        )
        variation_by_id: dict[str, Any] = {}
        member_lines: defaultdict[str, list[_BoxLine]] = defaultdict(list)
        member_names: dict[str, str] = {}
        for delivery in deliveries:
            member = delivery.subscription.member
            member_names[member.id] = (
                (member.pickup_name or "").strip() or member.display_name or str(member)
            )
            member_lines[member.id].extend(
                cls._boxlines_for_delivery(delivery, virtual_map, variation_by_id)
            )

        target_weights = (
            target_weights_in_week(variation_by_id, year, delivery_week)
            if loaded_weights is None
            else loaded_weights.in_week(variation_by_id, year, delivery_week)
        )
        member_signature_counts: dict[str, Counter] = {}
        for member_id, lines in member_lines.items():
            signature_counts: Counter = Counter()
            for signature, boxes in cls._boxes_for_group(lines, target_weights):
                signature_counts[signature] += boxes
            member_signature_counts[member_id] = signature_counts
        return member_names, member_signature_counts, variation_by_id

    @staticmethod
    def _shippable_box_deliveries(
        *,
        year: int,
        delivery_week: int,
        select_related: tuple[str, ...],
        day_number: int | None = None,
        delivery_station: str | None = None,
        tour_station_ids: list[str] | None = None,
        is_packed_bulk: bool | None = None,
        joker: bool = False,
        donation_joker: bool = False,
    ):
        """Shippable ``ShareDelivery`` rows that can form a physical box.

        The shared base every box-derivation method opens with: the
        ``shippable()`` rows for a week (optionally narrowed to one delivery day
        via ``day_number``) that carry BOTH a subscription and a station-day —
        the two anchors a physical box needs. ``select_related`` is passed
        explicitly so each caller keeps its EXACT join set; the station/tour
        narrowing (a concrete station wins over a tour's station ids) and the
        ``is_packed_bulk`` clause mirror the ShareContent packing ladder.

        ``joker=True`` swaps the ``shippable()`` base for ``jokered()`` — the
        boxes that would have shipped but were skipped via a taken joker — so
        the weekly matrix's joker view reuses the exact same box derivation.
        """
        filters: dict[str, Any] = {
            "share__year": year,
            "share__delivery_week": delivery_week,
            "subscription__isnull": False,
            # A NULL station-day can't identify a physical box; without this
            # every such row collapses into one bogus group.
            "delivery_station_day__isnull": False,
        }
        if day_number is not None:
            filters["share__delivery_day__day_number"] = day_number
        if donation_joker:
            base = ShareDelivery.objects.donation_jokered()
        elif joker:
            base = ShareDelivery.objects.jokered()
        else:
            base = ShareDelivery.objects.shippable()
        deliveries = base.filter(**filters).select_related(*select_related)
        if delivery_station is not None:
            deliveries = deliveries.filter(
                delivery_station_day__delivery_station_id=delivery_station
            )
        elif tour_station_ids is not None:
            deliveries = deliveries.filter(
                delivery_station_day__delivery_station_id__in=tour_station_ids
            )
        if is_packed_bulk is not None:
            deliveries = deliveries.filter(
                share__share_type_variation__is_packed_bulk=is_packed_bulk
            )
        return deliveries

    @staticmethod
    def _virtual_component_map(
        deliveries, year: int, delivery_week: int
    ) -> dict[str, list[tuple[Any, Decimal]]]:
        """``{virtual_variation_id: [(physical_variation, quantity), ...]}`` for
        the virtual variations among ``deliveries``, as they pack in the week.

        Empty for tenants with no virtual variations (then folding is a no-op).
        The physical component variations come with their ``share_type`` so the
        box-grouping can read ``is_additional_share_type`` without another
        query. Requires ``share__share_type_variation__share_type`` in the
        caller's ``select_related`` (every box caller already joins it)."""
        virtual_ids = {
            delivery.share.share_type_variation_id
            for delivery in deliveries
            if delivery.share.share_type_variation.variation_type
            == ShareTypeVariation.VariationType.VIRTUAL
        }
        if not virtual_ids:
            return {}
        return VirtualComponents.of(virtual_ids).week_map(year, delivery_week)

    @staticmethod
    def _boxlines_for_delivery(
        delivery, virtual_map: dict[str, list[tuple[Any, Decimal]]], variation_by_id
    ) -> list[_BoxLine]:
        """The physical box line(s) for one delivery, recording each physical
        variation in ``variation_by_id``.

        A PHYSICAL variation yields itself. A VIRTUAL variation is folded into its
        physical components (× component quantity): the virtual has no ShareContent
        of its own, so packing it as-is gives an empty box that also wrongly
        catches add-ons. Folding makes the components the real bases — add-ons then
        ride a physical base, never the virtual — and the boxes carry real content.
        No-op when ``virtual_map`` is empty."""
        variation = delivery.share.share_type_variation
        quantity = delivery.subscription.quantity or 1
        components = virtual_map.get(variation.id)
        if not components:
            variation_by_id[variation.id] = variation
            return [_BoxLine(variation, variation.share_type, quantity)]
        lines: list[_BoxLine] = []
        for physical_variation, component_quantity in components:
            variation_by_id[physical_variation.id] = physical_variation
            lines.append(
                _BoxLine(
                    physical_variation,
                    physical_variation.share_type,
                    int(quantity * component_quantity),
                )
            )
        return lines

    @classmethod
    def _group_into_boxlines(
        cls, deliveries, year: int, delivery_week: int, key_fn
    ) -> tuple[defaultdict[Any, list[_BoxLine]], dict[str, Any]]:
        """Group shippable deliveries into ``_BoxLine`` lists keyed by ``key_fn``.

        Returns ``(groups, variation_by_id)`` — ``groups`` maps each
        ``key_fn(delivery)`` to that member's box lines, ``variation_by_id``
        collects every delivered PHYSICAL variation (virtual variations are folded
        into their components — see ``_boxlines_for_delivery``). Serves the callers
        that need ONLY the grouping (the station-combination counts + the
        packing-matrix derivation); the station-member and weekly matrices read
        extra per-row sidecar metadata (member names / day + station meta) in their
        own loop and stay bespoke.
        """
        virtual_map = cls._virtual_component_map(deliveries, year, delivery_week)
        variation_by_id: dict[str, Any] = {}
        groups: defaultdict[Any, list[_BoxLine]] = defaultdict(list)
        for delivery in deliveries:
            groups[key_fn(delivery)].extend(
                cls._boxlines_for_delivery(delivery, virtual_map, variation_by_id)
            )
        return groups, variation_by_id

    # ── Step A/B: derive the box combinations + their counts ──────────────
    @classmethod
    def _derive_combinations(
        cls,
        *,
        year: int,
        delivery_week: int,
        day_number: int,
        delivery_station: str | None,
        tour_station_ids: list[str] | None,
        is_packed_bulk: bool | None,
    ) -> tuple[Counter, dict[str, Any]]:
        """Group shippable deliveries into physical boxes and count each
        distinct ``(base_variation, frozenset(addon_variations))`` signature.

        Returns ``(Counter[signature] -> box count, {variation_id: variation})``.
        """
        deliveries = cls._shippable_box_deliveries(
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            select_related=(
                "subscription",
                "share__share_type_variation__share_type",
                "delivery_station_day",
            ),
            delivery_station=delivery_station,
            tour_station_ids=tour_station_ids,
            is_packed_bulk=is_packed_bulk,
        )

        # A physical box = one member's pickup at one delivery STATION on the
        # queried day (year/week/day are already fixed by the filter above). We
        # group by (member, delivery_station) rather than by the specific
        # DeliveryStationDay row so a member's base + add-ons combine as long as
        # they ship to the same station that day — robust to DSD succession.
        # (A single active DSD per (station, day) makes the two equivalent today.)
        groups, variation_by_id = cls._group_into_boxlines(
            deliveries,
            year,
            delivery_week,
            lambda delivery: (
                delivery.subscription.member_id,
                delivery.delivery_station_day.delivery_station_id,
            ),
        )

        target_weights = target_weights_in_week(variation_by_id, year, delivery_week)
        counter: Counter = Counter()
        for lines in groups.values():
            for signature, boxes in cls._boxes_for_group(lines, target_weights):
                counter[signature] += boxes
        return counter, variation_by_id

    @classmethod
    def _boxes_for_group(
        cls, lines: list[_BoxLine], target_weights: dict[str, Decimal | None]
    ) -> list[tuple[_Signature, int]]:
        """Turn one member's (member, station-day) deliveries into counted box
        signatures.

        Rules:
        - Add-ons ride the base whose variation has the greatest target weight
          in the week (tie-break: lower ``sort_order``, then id). Every other
          base becomes its own base-only box.
        - ``quantity`` expands to that many identical boxes; add-ons are nested
          into the fullest boxes first (a base×2 + add-on×1 = one combined box
          + one base-only box, not two combined boxes). N units of ONE add-on
          variation spread one-per-box regardless of how many subscription
          lines carry them.
        - Add-on units with no base to ride — no base at all, or more add-on
          units than the base has boxes — become visible "no base" boxes rather
          than being silently dropped.
        """
        bases = [line for line in lines if not line.is_additional]
        addons = [line for line in lines if line.is_additional]

        # Aggregate per add-on VARIATION: two lines of the same add-on are N
        # units of one add-on (spread across boxes), not two add-ons stacked.
        addon_totals: Counter = Counter()
        for addon in addons:
            addon_totals[addon.variation.id] += addon.quantity

        if not bases:
            if not addon_totals:
                return []
            # Orphan add-ons: synthetic "no base" boxes, nested fullest-first.
            return cls._nest_boxes(None, addon_totals, max(addon_totals.values()))

        primary = sorted(
            bases, key=lambda line: cls._primary_base_key(line, target_weights)
        )[0]
        result: list[tuple[_Signature, int]] = []

        # Other bases are plain base-only boxes.
        for base in bases:
            if base is primary:
                continue
            result.append(((base.variation.id, ()), base.quantity))

        base_boxes = primary.quantity
        # Add-ons ride the primary base's boxes, fullest-first, capped at the
        # base's box count.
        on_base = Counter(
            {vid: min(qty, base_boxes) for vid, qty in addon_totals.items()}
        )
        result.extend(cls._nest_boxes(primary.variation.id, on_base, base_boxes))

        # Add-on units beyond the base's box count have no base box to ride;
        # surface them as visible no-base boxes rather than dropping them.
        overflow = Counter(
            {
                vid: qty - base_boxes
                for vid, qty in addon_totals.items()
                if qty > base_boxes
            }
        )
        if overflow:
            result.extend(cls._nest_boxes(None, overflow, max(overflow.values())))
        return result

    @staticmethod
    def _nest_boxes(
        base_variation_id: str | None, addon_totals: Counter, box_count: int
    ) -> list[tuple[_Signature, int]]:
        """Distribute add-ons across ``box_count`` boxes fullest-first: box
        ``j`` carries every add-on whose count exceeds ``j``. Boxes with no
        add-on left are plain ``(base, ())`` boxes. Returns
        ``[(signature, count), ...]``."""
        signature_counts: Counter = Counter()
        for box_index in range(box_count):
            present = tuple(
                sorted(
                    variation_id
                    for variation_id, count in addon_totals.items()
                    if box_index < count
                )
            )
            signature_counts[(base_variation_id, present)] += 1
        return list(signature_counts.items())

    @staticmethod
    def _primary_base_key(
        line: _BoxLine, target_weights: dict[str, Decimal | None]
    ) -> tuple[Decimal, int, str]:
        variation = line.variation
        weight = target_weights.get(variation.id)
        if weight is None:
            weight = Decimal("-1")
        # Ascending sort → the heaviest base (most negative -weight) sorts first;
        # tie-break on lower sort_order, then stable id.
        return (-weight, variation.sort_order, str(variation.id))

    # ── Step C: per-combination article amounts from ShareContent ─────────
    @classmethod
    def _collect_amounts(
        cls,
        contents: QuerySet[ShareContent],
        *,
        variation_ids: list[str],
        one_station: bool,
    ) -> tuple[_AmountByCell, _ArticleMeta, PackingBackups]:
        """Per-(article, unit, size, variation) amount map + per-article-row
        metadata and backups from the day's packing ``contents``. One query, no
        N+1. ``one_station`` says the contents are a single delivery station's.
        """
        amount_by_cell: _AmountByCell = {}
        article_meta: _ArticleMeta = {}
        backups = PackingBackups()
        if not variation_ids:
            return amount_by_cell, article_meta, backups

        rows = contents.filter(share__share_type_variation_id__in=variation_ids).values(
            "share_article__id",
            "share_article__name",
            "unit",
            "size",
            "note",
            "share__share_type_variation_id",
            "share__share_type_variation__share_type__is_additional_share_type",
            "share__delivery_day_id",
            "amount",
            *BACKUP_COLUMNS,
        )

        # Guard the all-stations view: the same (article, unit, size, variation)
        # can receive rows from several stations. Collapsing keeps one, which is
        # only correct when the amounts AGREE — else refuse loudly. Keyed by
        # delivery_day too (mirrors PackingListService): the stations of one
        # delivery day must agree.
        seen: dict[tuple[str, str, str, str, str], Decimal] = {}
        for row in rows:
            article_key = (row["share_article__id"], row["unit"], row["size"])
            if article_key not in article_meta:
                article_meta[article_key] = {
                    "share_article_id": row["share_article__id"],
                    "share_article_name": row["share_article__name"],
                    "unit": row["unit"],
                    "size": row["size"],
                    "note": row["note"] or "",
                    # Base article iff it appears in ANY non-additional (base)
                    # variation; else it's a Zusatz-only article. Drives row
                    # order (base articles first, then Zusatz articles).
                    "_has_base": False,
                }
            if not row[
                "share__share_type_variation__share_type__is_additional_share_type"
            ]:
                article_meta[article_key]["_has_base"] = True
            variation_id = row["share__share_type_variation_id"]
            amount = row["amount"] or Decimal("0")
            if not one_station:
                guard_key = (*article_key, variation_id, row["share__delivery_day_id"])
                record_amount(
                    seen,
                    guard_key,
                    amount,
                    article_id=row["share_article__id"],
                    unit=row["unit"],
                    size=row["size"],
                    variation_id=variation_id,
                )
            amount_by_cell[(*article_key, variation_id)] = amount
            backups.add(article_key, variation_id, row)
        return amount_by_cell, article_meta, backups

    # ── Step D/E: assemble columns + rows ─────────────────────────────────
    @classmethod
    def _build_columns(
        cls, combinations: Counter, variation_by_id: dict[str, Any]
    ) -> list[dict[str, Any]]:
        base_rank = cls._rank_base_share_types(combinations, variation_by_id)
        addon_rank = cls._rank_addon_share_types(combinations, variation_by_id)

        columns: list[dict[str, Any]] = []
        for (base_variation_id, addon_ids), count in combinations.items():
            add_ons = sorted(
                (
                    cls._addon_payload(variation_by_id[aid], addon_rank)
                    for aid in addon_ids
                ),
                key=lambda addon: (
                    addon["share_type_sort_index"],
                    addon["sort_order"],
                    _size_rank(addon["size"]),
                ),
            )
            if base_variation_id is None:
                columns.append(
                    {
                        "key": cls._column_key(None, addon_ids),
                        "base_variation_id": None,
                        "base_size": "",
                        "base_size_name": "",
                        "base_sort_order": 0,
                        "base_share_type_id": None,
                        "base_share_type_name": "",
                        "base_share_type_short_name": "",
                        # Orphan "no base" group sorts after every real base.
                        "base_share_type_sort_index": len(base_rank),
                        "base_is_packed_bulk": False,
                        "add_ons": add_ons,
                        "count": count,
                    }
                )
                continue
            base_variation = variation_by_id[base_variation_id]
            base_share_type = base_variation.share_type
            columns.append(
                {
                    "key": cls._column_key(base_variation_id, addon_ids),
                    "base_variation_id": base_variation_id,
                    "base_size": base_variation.size,
                    "base_size_name": base_variation.size_name,
                    "base_sort_order": base_variation.sort_order,
                    "base_share_type_id": base_share_type.id,
                    "base_share_type_name": base_share_type.name or "",
                    "base_share_type_short_name": (
                        base_share_type.short_name or base_share_type.name or ""
                    ),
                    "base_share_type_sort_index": base_rank[base_share_type.id],
                    "base_is_packed_bulk": base_variation.is_packed_bulk,
                    "add_ons": add_ons,
                    "count": count,
                }
            )

        columns.sort(
            key=lambda column: (
                column["base_share_type_sort_index"],
                column["base_sort_order"],
                _size_rank(column["base_size"]),
                len(column["add_ons"]),
                column["key"],
            )
        )
        return columns

    @staticmethod
    def _rank_base_share_types(
        combinations: Counter, variation_by_id: dict[str, Any]
    ) -> dict[str, int]:
        # ShareType has no sort field; rank base share types by their lightest
        # base variation's sort_order, then name, for a stable group order.
        share_types: dict[str, Any] = {}
        min_sort: dict[str, int] = {}
        for base_variation_id, _addon_ids in combinations:
            if base_variation_id is None:
                continue
            variation = variation_by_id[base_variation_id]
            share_type = variation.share_type
            share_types[share_type.id] = share_type
            min_sort[share_type.id] = min(
                min_sort.get(share_type.id, variation.sort_order),
                variation.sort_order,
            )
        ranked = sorted(
            share_types.values(),
            key=lambda st: (
                min_sort[st.id],
                alphabetical_key(st.name or ""),
                str(st.id),
            ),
        )
        return {st.id: index for index, st in enumerate(ranked)}

    @staticmethod
    def _rank_addon_share_types(
        combinations: Counter, variation_by_id: dict[str, Any]
    ) -> dict[str, int]:
        share_types: dict[str, Any] = {}
        for _base_variation_id, addon_ids in combinations:
            for addon_id in addon_ids:
                share_type = variation_by_id[addon_id].share_type
                share_types[share_type.id] = share_type
        ranked = sorted(
            share_types.values(),
            key=lambda st: (alphabetical_key(st.name or ""), str(st.id)),
        )
        return {st.id: index for index, st in enumerate(ranked)}

    @staticmethod
    def _addon_payload(variation, addon_rank: dict[str, int]) -> dict[str, Any]:
        share_type = variation.share_type
        return {
            "variation_id": variation.id,
            "size": variation.size,
            "size_name": variation.size_name,
            "sort_order": variation.sort_order,
            "share_type_id": share_type.id,
            "share_type_short_name": share_type.short_name or share_type.name or "",
            "share_type_sort_index": addon_rank[share_type.id],
            "is_packed_bulk": variation.is_packed_bulk,
        }

    @staticmethod
    def _column_key(base_variation_id: str | None, addon_ids: tuple[str, ...]) -> str:
        return f"combo_{base_variation_id or 'none'}|{'-'.join(addon_ids)}"

    @classmethod
    def _build_rows(
        cls,
        columns: list[dict[str, Any]],
        amount_by_cell: _AmountByCell,
        article_meta: _ArticleMeta,
        backups: PackingBackups,
    ) -> list[dict[str, Any]]:
        # Each column's variations = base + add-ons.
        column_variations: list[tuple[str, list[str]]] = []
        for column in columns:
            variation_ids = [addon["variation_id"] for addon in column["add_ons"]]
            if column["base_variation_id"] is not None:
                variation_ids.append(column["base_variation_id"])
            column_variations.append((column["key"], variation_ids))

        # Row order: base articles first, then the Zusatz-only ones, each by
        # name, unit and size. ``_has_base`` is set in ``_collect_amounts``.
        article_order = create_share_article_sorter()
        ordered_meta = sorted(
            article_meta.items(),
            key=lambda item: (not item[1]["_has_base"], article_order(item[1])),
        )

        rows: list[dict[str, Any]] = []
        for article_key, meta in ordered_meta:
            row: dict[str, Any] = {
                "id": f"{meta['share_article_id']}_{meta['unit']}_{meta['size']}",
                "share_article_id": meta["share_article_id"],
                "share_article_name": meta["share_article_name"],
                "unit": meta["unit"],
                "size": meta["size"],
                "note": meta["note"],
            }
            has_value = False
            for column_key, variation_ids in column_variations:
                total = Decimal("0")
                for variation_id in variation_ids:
                    total += amount_by_cell.get(
                        (*article_key, variation_id), Decimal("0")
                    )
                if total > 0:
                    has_value = True
                # Quantities (not money): a clean float at the boundary.
                row[column_key] = float(total)
            if has_value:
                row["backups"] = backups.for_row(article_key, column_variations)
                rows.append(row)

        return rows
