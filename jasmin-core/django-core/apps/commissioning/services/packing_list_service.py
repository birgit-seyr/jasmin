from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.db.models import F, IntegerField, QuerySet
from django.db.models.functions import Coalesce
from isoweek import Week

from ..models import (
    DeliveryStation,
    ShareContent,
    ShareTypeVariation,
)
from ..utils import sort_share_articles
from ..utils.delivery_utils import tour_station_ids
from ..utils.iso_week_utils import saturday_of_iso_week
from ..utils.packing_backups import (
    BACKUP_COLUMNS,
    BackupArticle,
    PackingBackups,
    backup_article,
    backup_order,
)
from ..utils.packing_divergence import record_amount
from ..utils.packing_queries import packing_share_contents
from ..utils.share_type_variation_amounts import (
    batch_get_physical_variation_totals_for_week,
)
from ..utils.sort_order import (
    alphabetical_key,
    share_type_ranks,
    size_order_annotation,
)
from ..utils.weight import quantize_weight

_UNSET = object()  # sentinel: "not hoisted" vs a legitimately None delivery_day

# (delivery_station_id, share_article_id, unit, size) -> total of each backup
_BulkBackups = defaultdict[tuple[str, str, str, str], dict[BackupArticle, Decimal]]


class PackingListService:
    @staticmethod
    def _active_share_type_variations(
        year: int,
        delivery_week: int,
        share_type: str,
        is_packed_bulk: bool | None = None,
    ) -> list[ShareTypeVariation]:
        """Active variations of ``share_type`` for the delivery week, in
        display order. Loop-invariant across delivery stations, so the bulk
        path resolves it once and hands it to ``get_packing_list``."""
        active_at_date = saturday_of_iso_week(year, delivery_week)
        qs = (
            ShareTypeVariation.current.active_at_date(active_at_date)
            # Packing lists are PHYSICAL-only: a virtual variation has no
            # ShareContent of its own, so it would render as an always-empty
            # column, and its demand is already folded into its physical
            # components' amounts (see the physical-only totals below). Keeping
            # the columns physical also aligns them with those amounts.
            .filter(share_type=share_type, variation_type="physical")
            .annotate(size_order=size_order_annotation())
            .order_by("sort_order", "size_order")
        )
        if is_packed_bulk is not None:
            qs = qs.filter(is_packed_bulk=is_packed_bulk)
        return list(qs)

    @staticmethod
    def get_packing_list(
        year: int,
        delivery_week: int,
        day_number: int,
        share_type: str,
        is_past: bool,
        delivery_station: str | None = None,
        tour: int | None = None,
        packing_station: int | None = None,
        is_packed_bulk: bool | None = None,
        *,
        # Loop-invariant values the bulk path computes once and hands down so
        # each station stops re-running the variation query + the
        # exists()/first() delivery_day probe. _UNSET keeps a legitimately
        # None delivery_day distinguishable from "caller didn't hoist it".
        _hoisted_variations: list[ShareTypeVariation] | None = None,
        _hoisted_delivery_day: Any = _UNSET,
    ) -> list[dict[str, Any]]:
        iso_week = Week(year, delivery_week)
        active_at_date = iso_week.saturday()

        if _hoisted_variations is not None:
            share_type_variations = _hoisted_variations
        else:
            share_type_variations = PackingListService._active_share_type_variations(
                year, delivery_week, share_type, is_packed_bulk
            )

        share_contents = packing_share_contents(
            year,
            delivery_week,
            day_number,
            is_past=is_past,
            is_packed_bulk=is_packed_bulk,
        ).filter(share__share_type_variation__share_type=share_type)

        if _hoisted_delivery_day is not _UNSET:
            delivery_day = _hoisted_delivery_day
        else:
            first = share_contents.first()
            delivery_day = first.share.delivery_day if first is not None else None

        if delivery_station is not None:
            share_contents = share_contents.filter(delivery_station=delivery_station)

        if tour is not None:
            station_ids = tour_station_ids(
                active_at_date, delivery_day=delivery_day, tour=tour
            )
            share_contents = share_contents.filter(delivery_station_id__in=station_ids)

        if packing_station is not None:
            share_contents = share_contents.filter(packing_station=packing_station)

        content_rows = share_contents.values(
            "share_article__id",
            "share_article__name",
            "unit",
            "size",
            "amount",
            "share__share_type_variation__id",
            "share__delivery_day_id",
            "note",
            "backup_share_article__id",
            "backup_share_article__name",
            "backup_unit",
            "backup_size",
            "backup_amount",
            "packing_station",
        ).order_by("share_article__name", "unit", "size")

        # Build variation key list once
        variation_keys = [f"variation_{v.id}" for v in share_type_variations]
        # Parallel ``backup_variation_<id>`` keys carry each row's per-variation
        # BACKUP quantity (ShareContent.backup_amount) so the packing list can
        # show the backup article's own amounts beside the mains, not a guess.
        backup_variation_keys = [
            f"backup_variation_{v.id}" for v in share_type_variations
        ]

        # Organize data by share article
        articles_dict: dict[str, dict[str, Any]] = {}
        # Safety net for the all-stations view (no delivery_station scope): the
        # same (article, unit, size, variation) cell can receive rows from
        # several stations WITHIN ONE DELIVERY DAY. Collapsing them keeps an
        # arbitrary one, which is only correct when their amounts AGREE — the
        # office's per-delivery-day granularity guard (days_ok) keeps the
        # all-stations view to exactly those consistent cases. If they diverge,
        # refuse loudly rather than silently drop a station's amount. The key
        # holds the delivery day too: the stations of one delivery day must
        # agree. (Skipped when a concrete station scopes the request: there's
        # one row per cell then, so no collapse.)
        seen_amounts: dict[tuple[str, str, str], Any] = {}
        for content in content_rows:
            composite_key = (
                f"{content['share_article__id']}_{content['unit']}_{content['size']}"
            )

            if composite_key not in articles_dict:
                article_entry: dict[str, Any] = {
                    "id": composite_key,
                    "share_article": content["share_article__id"],
                    "share_article_name": content["share_article__name"],
                    "unit": content["unit"],
                    "size": content["size"],
                    "note": content["note"] or "",
                    "backup_share_article": content["backup_share_article__id"],
                    "backup_share_article_name": content["backup_share_article__name"],
                    "backup_share_article_unit": content["backup_unit"],
                    "backup_share_article_size": content["backup_size"],
                    "packing_station": content["packing_station"],
                }
                for variation_key in variation_keys:
                    article_entry[variation_key] = 0
                for backup_variation_key in backup_variation_keys:
                    article_entry[backup_variation_key] = 0
                articles_dict[composite_key] = article_entry

            variation_key = f"variation_{content['share__share_type_variation__id']}"
            amount = content["amount"] or 0
            if delivery_station is None:
                cell = (
                    composite_key,
                    variation_key,
                    content["share__delivery_day_id"],
                )
                record_amount(
                    seen_amounts,
                    cell,
                    amount,
                    article_id=content["share_article__id"],
                    unit=content["unit"],
                    size=content["size"],
                    variation_id=content["share__share_type_variation__id"],
                )
            articles_dict[composite_key][variation_key] = amount
            backup_variation_key = (
                f"backup_variation_{content['share__share_type_variation__id']}"
            )
            articles_dict[composite_key][backup_variation_key] = (
                content["backup_amount"] or 0
            )

        # Filter out entries where all variation amounts are 0
        filtered_results = [
            item
            for item in articles_dict.values()
            if any(item.get(variation_key, 0) > 0 for variation_key in variation_keys)
        ]

        if packing_station is None:
            # Group by packing station, then sort each group
            grouped_by_station: defaultdict[int, list[dict[str, Any]]] = defaultdict(
                list
            )
            for item in filtered_results:
                grouped_by_station[item["packing_station"]].append(item)

            result: list[dict[str, Any]] = []
            for station_key in sorted(grouped_by_station.keys()):
                result.extend(sort_share_articles(grouped_by_station[station_key]))
        else:
            result = sort_share_articles(filtered_results)

        return result

    @staticmethod
    def _bulk_rows_for_share_type(
        year: int,
        delivery_week: int,
        day_number: int,
        share_type: str,
        is_past: bool,
        delivery_station: str | None = None,
        is_packed_bulk: bool | None = None,
    ) -> list[dict[str, Any]]:
        """
        Bulk packing rows for a SINGLE ``share_type`` — the per-share_type
        building block ``get_packing_list_bulk`` sums over.

        For each ``(delivery_station, share_article)`` combination, returns
        the total physical amount needed by summing
        ``amount_per_share × physical_share_type_variation_count`` across
        every variation. Virtual share_type_variations are resolved into
        their physical components by ``batch_get_physical_variation_totals_
        for_week`` — ``ShareContent`` rows reference only physical variations,
        so the multiplier must come from the resolved physical variation count.

        ``total_amount`` is returned as a **Decimal** (not float): the caller
        merges rows across share_types by summing, and staying in Decimal
        avoids binary-fp drift before the single float-cast at the boundary.
        """
        share_contents = (
            packing_share_contents(
                year,
                delivery_week,
                day_number,
                is_past=is_past,
                is_packed_bulk=is_packed_bulk,
            )
            .filter(share__share_type_variation__share_type=share_type)
            .select_related("share")
        )

        first = share_contents.first()
        if first is None:
            return []

        delivery_day = first.share.delivery_day

        if delivery_station is not None:
            share_contents = share_contents.filter(delivery_station=delivery_station)

        station_ids = list(
            share_contents.values_list("delivery_station_id", flat=True)
            .distinct()
            .order_by("delivery_station_id")
        )
        stations_by_id: dict[str, DeliveryStation] = {
            s.id: s
            for s in DeliveryStation.objects.filter(id__in=station_ids).select_related(
                "contact"
            )
        }

        # The buffer percentage each row adds: the one a finalized row was
        # finalized with, else its article's plus its station's as they are now.
        # Bulk totals get multiplied by ``(pct / 100 + 1)``. Where share contents
        # of one row disagree, the frozen ones come last, so one of them wins.
        bulk_pcts = (
            share_contents.annotate(
                bulk_pct=Coalesce(
                    "percentage_added_to_bulk_packing_list",
                    Coalesce(
                        "share_article__percentage_added_to_bulk_packing_list",
                        0,
                        output_field=IntegerField(),
                    )
                    + Coalesce(
                        "delivery_station__percentage_added_to_bulk_packing_list",
                        0,
                        output_field=IntegerField(),
                    ),
                    output_field=IntegerField(),
                )
            )
            .order_by(
                F("percentage_added_to_bulk_packing_list").asc(nulls_first=True), "id"
            )
            .values_list(
                "delivery_station_id", "share_article_id", "unit", "size", "bulk_pct"
            )
        )
        bulk_pct_by_row: dict[tuple[Any, ...], int] = {
            (station_id, article_id, unit, size): pct
            for station_id, article_id, unit, size, pct in bulk_pcts
        }

        # Resolve every (variation × station) physical total for this delivery
        # day in ONE batched aggregation up front, then look it up per station
        # — instead of re-running the resolver inside the station loop (which
        # fired a demand query per variation per station).
        physical_variations = ShareTypeVariation.objects.filter(
            variation_type="physical", share_type=share_type
        )
        station_variation_totals = batch_get_physical_variation_totals_for_week(
            physical_variations, year, delivery_week
        )["station"]
        delivery_day_id = delivery_day.id
        totals_by_station: defaultdict[str, dict[str, int]] = defaultdict(dict)
        for (day_id, pv_id, station_key), total in station_variation_totals.items():
            if day_id == delivery_day_id:
                totals_by_station[station_key][pv_id] = total

        backups_by_row = PackingListService._bulk_backups(
            share_contents, totals_by_station
        )

        # Resolve the station-invariant active variations once; together with
        # the delivery_day already computed above, the per-station calls below
        # reuse them instead of re-querying the variation list + delivery_day
        # probe per station.
        hoisted_variations = PackingListService._active_share_type_variations(
            year, delivery_week, share_type, is_packed_bulk
        )

        rows: list[dict[str, Any]] = []
        for station_id in station_ids:
            station = stations_by_id.get(station_id)
            if station is None:
                continue

            station_packing_list = PackingListService.get_packing_list(
                year=year,
                delivery_week=delivery_week,
                day_number=day_number,
                share_type=share_type,
                is_past=is_past,
                delivery_station=station_id,
                is_packed_bulk=is_packed_bulk,
                _hoisted_variations=hoisted_variations,
                _hoisted_delivery_day=delivery_day,
            )
            if not station_packing_list:
                continue

            variation_keys = [
                k for k in station_packing_list[0] if k.startswith("variation_")
            ]

            variation_count_map: dict[str, int] = totals_by_station.get(station_id, {})

            for item in station_packing_list:
                # Keep the running total in Decimal end-to-end — ``float(amount)``
                # introduces binary-fp drift (e.g. 10.78 → 10.780000000000001)
                # that surfaces straight in the packing list. Amount is a
                # DecimalField (3dp); counts are ints.
                total_amount = Decimal("0")
                for variation_key in variation_keys:
                    variation_id = variation_key.replace("variation_", "")
                    amount_per_share = item.get(variation_key, 0) or 0
                    variation_count = variation_count_map.get(variation_id, 0)
                    total_amount += Decimal(str(amount_per_share)) * variation_count

                if total_amount <= 0:
                    continue

                row_key = (
                    station_id,
                    item["share_article"],
                    item["unit"],
                    item["size"],
                )
                buffer = Decimal(bulk_pct_by_row.get(row_key, 0)) / Decimal(100) + 1
                total_amount = quantize_weight(total_amount * buffer)

                rows.append(
                    {
                        "id": f"{station.id}_{item['id']}",
                        "delivery_station": station.id,
                        "delivery_station_name": station.short_name
                        or (station.contact and station.contact.name)
                        or "",
                        "share_article": item["share_article"],
                        "share_article_name": item["share_article_name"],
                        "unit": item["unit"],
                        "size": item["size"],
                        # Decimal (3dp) — merged across share_types by the
                        # caller, which casts to float once at the boundary.
                        "total_amount": total_amount,
                        "note": item.get("note", ""),
                        "backups": {
                            backup: quantize_weight(amount * buffer)
                            for backup, amount in backups_by_row[row_key].items()
                        },
                    }
                )

        return rows

    @staticmethod
    def _bulk_backups(
        share_contents: QuerySet[ShareContent],
        totals_by_station: Mapping[str, Mapping[str, int]],
    ) -> _BulkBackups:
        """What each row needs of its backups, added up like the article's own
        total but without its buffer."""
        contents = share_contents.filter(
            amount__gt=0, backup_amount__gt=0, backup_share_article__isnull=False
        ).values(
            "delivery_station_id",
            "share_article_id",
            "unit",
            "size",
            "share__share_type_variation_id",
            *BACKUP_COLUMNS,
        )
        backups_by_row: _BulkBackups = defaultdict(dict)
        for content in contents:
            station_id = content["delivery_station_id"]
            variation_count = totals_by_station.get(station_id, {}).get(
                content["share__share_type_variation_id"], 0
            )
            backup = backup_article(content)
            if backup is None or not variation_count:
                continue
            row_key = (
                station_id,
                content["share_article_id"],
                content["unit"],
                content["size"],
            )
            row_backups = backups_by_row[row_key]
            row_backups[backup] = (
                row_backups.get(backup, Decimal("0"))
                + content["backup_amount"] * variation_count
            )
        return backups_by_row

    @staticmethod
    def get_packing_list_bulk(
        year: int,
        delivery_week: int,
        day_number: int,
        is_past: bool,
        share_type: str | None = None,
        delivery_station: str | None = None,
        is_packed_bulk: bool | None = None,
    ) -> list[dict[str, Any]]:
        """
        Per-delivery-station bulk packing list, summed across share_types.

        The bulk list answers "how much of each article does this station
        need on this delivery day" — a warehouse question that does not care
        which share_type an article belongs to. So ``share_type`` is optional:
        omit it to sum every share_type delivered that day, or pass one to
        scope the list to a single share_type.

        Rows for the same ``(delivery_station, share_article, unit, size)``
        coming from different share_types are merged by summing their
        ``total_amount``. Per-share_type totals are computed by
        ``_bulk_rows_for_share_type`` (see there for the physical-variation
        resolution and per-station amount handling).
        """
        if share_type is not None:
            share_type_ids: list[str] = [share_type]
        else:
            base_contents = packing_share_contents(
                year,
                delivery_week,
                day_number,
                is_past=is_past,
                is_packed_bulk=is_packed_bulk,
                delivery_station=delivery_station,
            )
            share_type_ids = list(
                base_contents.values_list(
                    "share__share_type_variation__share_type_id", flat=True
                )
                .distinct()
                .order_by("share__share_type_variation__share_type_id")
            )

        # Merge rows of equal (station, article, unit, size) — same ``id`` —
        # across share_types by summing the Decimal total_amount. The first
        # non-empty note wins (a per-article warehouse note is share_type-
        # independent; if two share_types disagree, one is kept).
        merged: dict[str, dict[str, Any]] = {}
        for share_type_id in share_type_ids:
            for row in PackingListService._bulk_rows_for_share_type(
                year=year,
                delivery_week=delivery_week,
                day_number=day_number,
                share_type=share_type_id,
                is_past=is_past,
                delivery_station=delivery_station,
                is_packed_bulk=is_packed_bulk,
            ):
                existing = merged.get(row["id"])
                if existing is None:
                    merged[row["id"]] = row
                else:
                    existing["total_amount"] += row["total_amount"]
                    if not existing["note"] and row["note"]:
                        existing["note"] = row["note"]
                    for backup, amount in row["backups"].items():
                        existing["backups"][backup] = (
                            existing["backups"].get(backup, Decimal("0")) + amount
                        )

        # Keyed by name and id: two stations may share a name.
        grouped: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in merged.values():
            # Float at the boundary (the existing contract), computed from the
            # quantized Decimal sum — so the value is clean (no fp drift).
            row["total_amount"] = float(row["total_amount"])
            row["backups"] = [
                {**backup._asdict(), "total_amount": float(amount)}
                for backup, amount in sorted(
                    row["backups"].items(), key=lambda entry: backup_order(entry[0])
                )
            ]
            grouped[(row["delivery_station_name"], row["delivery_station"])].append(row)

        sorted_rows: list[dict[str, Any]] = []
        for station_key in sorted(
            grouped, key=lambda key: (alphabetical_key(key[0]), key[1])
        ):
            sorted_rows.extend(sort_share_articles(grouped[station_key]))

        return sorted_rows

    @staticmethod
    def get_member_amounts_matrix(
        year: int,
        delivery_week: int,
        day_number: int,
        is_past: bool,
        delivery_station: str | None = None,
        tour: int | None = None,
        is_packed_bulk: bool | None = None,
    ) -> dict[str, Any]:
        """ "Was ihr nehmen könnt" — the per-SHARE amount matrix a member reads
        at a self-serve distribution.

        One column per active ``share_type_variation`` (grouped by share type,
        base types before additional "Zusatz" ones), one row per
        ``(share_article, unit, size)``, and each cell the amount a member of
        that variation may take (``ShareContent.amount`` — NOT multiplied by
        demand). The response mirrors the packing-boxes matrix
        (``{"columns", "rows"}`` with ``variation_<id>`` cell keys and empty
        ``add_ons``), so it reuses the same grouped-column matrix PDF.

        Reads ``ShareContent`` only — never ``ShareDelivery`` — so it works for
        subscription AND external-CSV (import) tenants.
        """
        active_at_date = saturday_of_iso_week(year, delivery_week)

        share_contents = packing_share_contents(
            year,
            delivery_week,
            day_number,
            is_past=is_past,
            is_packed_bulk=is_packed_bulk,
            delivery_station=delivery_station,
        )

        if tour is not None:
            first = share_contents.first()
            delivery_day = first.share.delivery_day if first is not None else None
            station_ids = tour_station_ids(
                active_at_date, delivery_day=delivery_day, tour=tour
            )
            share_contents = share_contents.filter(delivery_station_id__in=station_ids)

        content_rows = share_contents.values(
            "share_article__id",
            "share_article__name",
            "unit",
            "size",
            "amount",
            "note",
            "share__delivery_day_id",
            "share__share_type_variation__id",
            *BACKUP_COLUMNS,
        ).order_by("share_article__name", "unit", "size")

        articles_dict: dict[str, dict[str, Any]] = {}
        backups = PackingBackups()
        present_variation_ids: set[str] = set()
        # All-stations safety net (no station scope): the same cell must not
        # carry two divergent per-share amounts within one delivery day —
        # mirrors ``get_packing_list``. The page always scopes to a station, so
        # this only trips on an explicit all-stations call with real divergence.
        seen_amounts: dict[tuple[str, str, int | None], Any] = {}
        for content in content_rows:
            variation_id = content["share__share_type_variation__id"]
            present_variation_ids.add(variation_id)
            composite_key = (
                f"{content['share_article__id']}_{content['unit']}_{content['size']}"
            )
            if composite_key not in articles_dict:
                articles_dict[composite_key] = {
                    "id": composite_key,
                    "share_article_id": content["share_article__id"],
                    "share_article_name": content["share_article__name"],
                    "unit": content["unit"],
                    "size": content["size"],
                    "note": content["note"] or "",
                }
            variation_key = f"variation_{variation_id}"
            amount = content["amount"] or 0
            if delivery_station is None:
                cell = (
                    composite_key,
                    variation_key,
                    content["share__delivery_day_id"],
                )
                record_amount(
                    seen_amounts,
                    cell,
                    amount,
                    article_id=content["share_article__id"],
                    unit=content["unit"],
                    size=content["size"],
                    variation_id=variation_id,
                )
            articles_dict[composite_key][variation_key] = amount
            backups.add(composite_key, variation_id, content)

        # Drop rows where every variation cell is 0 (mirrors get_packing_list).
        filtered_rows = [
            row
            for row in articles_dict.values()
            if any(
                row.get(f"variation_{variation_id}", 0)
                for variation_id in present_variation_ids
            )
        ]
        backup_columns = [
            (f"variation_{variation_id}", [variation_id])
            for variation_id in present_variation_ids
        ]
        for row in filtered_rows:
            row["backups"] = backups.for_row(row["id"], backup_columns)

        columns = PackingListService._member_amount_columns(
            present_variation_ids, active_at_date
        )
        return {"columns": columns, "rows": sort_share_articles(filtered_rows)}

    @staticmethod
    def _member_amount_columns(
        variation_ids: set[str], active_at_date: Any
    ) -> list[dict[str, Any]]:
        """One column per variation (empty ``add_ons``), grouped by share type.
        Share types rank base-first (non-additional), then by their lightest
        variation's ``sort_order`` and name — so columns read
        "Gemüseanteil … | Zusatz …" like the packing-boxes matrix. Column dicts
        match ``PackingBoxesMatrixColumnSerializer``; ``count`` is always 0 (a
        member sheet has no box count)."""
        if not variation_ids:
            return []

        variations = list(
            ShareTypeVariation.current.active_at_date(active_at_date)
            .filter(id__in=variation_ids)
            .select_related("share_type")
            .annotate(size_order=size_order_annotation())
            .order_by("sort_order", "size_order")
        )

        share_type_rank = share_type_ranks(
            (variation.share_type, variation.sort_order, variation.size_order)
            for variation in variations
        )

        indexed_columns: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        for variation in variations:
            share_type = variation.share_type
            column = {
                "key": f"variation_{variation.id}",
                "base_variation_id": variation.id,
                "base_size": variation.size,
                "base_size_name": variation.size_name,
                "base_sort_order": variation.sort_order,
                "base_share_type_id": share_type.id,
                "base_share_type_name": share_type.name or "",
                "base_share_type_short_name": (
                    share_type.short_name or share_type.name or ""
                ),
                "base_share_type_sort_index": share_type_rank[share_type.id],
                "base_is_packed_bulk": variation.is_packed_bulk,
                "add_ons": [],
                "count": 0,
            }
            sort_key = (
                share_type_rank[share_type.id],
                variation.sort_order,
                variation.size_order,
                column["key"],
            )
            indexed_columns.append((sort_key, column))

        indexed_columns.sort(key=lambda item: item[0])
        return [column for _sort_key, column in indexed_columns]
