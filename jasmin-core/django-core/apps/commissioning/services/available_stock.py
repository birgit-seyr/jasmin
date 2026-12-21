"""What a share planning row's article has in stock just before each delivery
day's shares are packed.

The stock is read at the close of the day before the packing day. The planned
harvests, purchases and packing of the days before count in it, and an entered
harvest or count takes the place of the planned amount, so the figure is only
as right as those entries. A day packed on its delivery day reads the day
before the delivery. Before that day has come the reading would rest on plans
alone, so it is left out until then.

An article harvested on the packing day itself, before the packing, has that
day's harvest added storage by storage, once the harvest into that storage is
entered: its harvest movements of the day, planned and entered, net to what was
entered. A plan for a storage without an entry stays out, and so do the packing
day's other movements, its packing above all.

The planning's stock at the start of a week that isn't past takes in the
harvests, purchases and waste entered for the week, so a harvest brought in on
the Monday is there to plan from on the Monday.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone
from isoweek import Week

from ..models import MovementShareArticle, Share, SharesDeliveryDay
from ..models.choices import MovementTypeOptions
from ..models.managers import active_on_date_q
from ..utils.iso_week_utils import (
    StockCoordinates,
    compute_rolled_back_week,
    previous_day_stock_coordinates,
    saturday_of_iso_week,
)
from .movements import allocatable_amount
from .stock_service import StockService

# (share article id, unit, size) → stock.
StockByArticle = dict[tuple[str, str | None, str | None], Decimal]
# (share article id, unit, size, storage id) → amount.
AmountByStorage = dict[tuple[str, str | None, str | None, str | None], Decimal]


def available_stock_key(delivery_day_id: str) -> str:
    """The planning row's key of a delivery day's available stock."""
    return f"day_{delivery_day_id}_available_stock"


def add_available_stock(rows: list[dict[str, Any]]) -> None:
    """Give each row, for every delivery day of its week whose day before
    packing is today or past, its article's stock in the row's unit and size
    before the day's shares are packed, summed over the storages as the
    packing allocation draws on them (``allocatable_amount``)."""
    for year, week in {(row["year"], row["delivery_week"]) for row in rows}:
        week_rows = [
            row for row in rows if (row["year"], row["delivery_week"]) == (year, week)
        ]
        stock_by_day = _stock_before_packing(
            year, week, sorted({str(row["share_article"]) for row in week_rows})
        )
        for row in week_rows:
            article = (str(row["share_article"]), row["unit"], row["size"])
            for day_id, stock in stock_by_day.items():
                row[available_stock_key(day_id)] = float(
                    stock.get(article, Decimal("0"))
                )


def _stock_before_packing(
    year: int, week: int, article_ids: list[str]
) -> dict[str, StockByArticle]:
    """The stock of ``article_ids`` before packing of each delivery day running
    in the week whose day before packing has come, by the day's id."""
    today = timezone.localdate()
    days = list(
        SharesDeliveryDay.objects.filter(
            active_on_date_q(saturday_of_iso_week(year, week))
        )
    )
    packing_days_of: defaultdict[str, set[int | None]] = defaultdict(set)
    for day_id, packing_day in (
        Share.objects.filter(year=year, delivery_week=week, delivery_day__in=days)
        .values_list("delivery_day_id", "packing_day")
        .distinct()
    ):
        packing_days_of[day_id].add(packing_day)

    stock_by_date: dict[StockCoordinates, dict[tuple, dict]] = {}
    readings: dict[str, tuple[date, StockCoordinates]] = {}
    for day in days:
        packing_date = _packing_date(day, packing_days_of[day.id], year, week)
        if packing_date - timedelta(days=1) > today:
            continue
        before_packing = previous_day_stock_coordinates(packing_date)
        if before_packing not in stock_by_date:
            # Scoped to the rows' articles: away from today the reading walks
            # the movements, and a saved row asks for its one article.
            stock_by_date[before_packing] = StockService.get_theoretical_current_stock(
                year=before_packing.year,
                delivery_week=before_packing.week,
                day_number=before_packing.day_index,
                entity_filter={"share_article_id": article_ids},
            )
        readings[str(day.id)] = (packing_date, before_packing)

    harvests_by_date = _entered_movements(
        {packing_date for packing_date, _ in readings.values()},
        article_ids,
        MovementTypeOptions.HARVEST,
    )
    return {
        day_id: _stock_by_article(
            stock_by_date[before_packing], harvests_by_date.get(packing_date, {})
        )
        for day_id, (packing_date, before_packing) in readings.items()
    }


def with_entered_movements_of_the_week(
    stock_data: dict[tuple, dict], year: int, week: int
) -> dict[tuple, dict]:
    """``stock_data``, the stock at the start of the week, with the harvests,
    purchases and waste entered for the week's days added, unless the week is
    past: a past week keeps the stock it started with. Planned harvests and
    purchases stay out until they are entered, and so does the week's packing:
    the figure is what the week's shares can be planned from. Washing and
    cleaning stay out too.

    Each storage given a harvest also carries, as ``entered_harvest``, what
    the harvest added to what it holds (``allocatable_amount``), for whoever
    must not count it twice, as the forecast it fulfils: a harvest that only
    fills up a storage below zero adds nothing. The harvests go in before the
    purchases and waste, so waste doesn't lower what a harvest counts against
    its forecast."""
    monday = Week(year, week).monday()
    if monday + timedelta(days=6) < timezone.localdate():
        return stock_data
    days = {monday + timedelta(days=offset) for offset in range(7)}
    with_movements = dict(stock_data)
    for harvests in _entered_movements(
        days, None, MovementTypeOptions.HARVEST
    ).values():
        for storage_key, amount in harvests.items():
            values = with_movements.get(storage_key, {})
            harvested = _with_movement(values, amount)
            added = Decimal(str(allocatable_amount(harvested) or 0)) - Decimal(
                str(allocatable_amount(values) or 0)
            )
            with_movements[storage_key] = {
                **harvested,
                "entered_harvest": values.get("entered_harvest", Decimal("0")) + added,
            }
    for movement_type in (MovementTypeOptions.PURCHASE, MovementTypeOptions.WASTE):
        for amounts in _entered_movements(days, None, movement_type).values():
            for storage_key, amount in amounts.items():
                with_movements[storage_key] = _with_movement(
                    with_movements.get(storage_key, {}), amount
                )
    return with_movements


def add_other_demand(rows: list[dict[str, Any]], share_option: str | None) -> None:
    """Give each ``share_option`` planning row, as ``other_demand_this_week``,
    what the week's other packing takes from its article
    (``other_demand_of_the_week``): what is free is the stock and the forecast
    less the row's own plan and this."""
    for year, week in {(row["year"], row["delivery_week"]) for row in rows}:
        week_rows = [
            row for row in rows if (row["year"], row["delivery_week"]) == (year, week)
        ]
        demand = other_demand_of_the_week(
            year,
            week,
            share_option,
            sorted({str(row["share_article"]) for row in week_rows}),
        )
        for row in week_rows:
            row["other_demand_this_week"] = float(
                demand.get(
                    (str(row["share_article"]), row["unit"], row["size"]),
                    Decimal("0"),
                )
            )


def other_demand_of_the_week(
    year: int, week: int, share_option: str | None, article_ids: list[str]
) -> StockByArticle:
    """What the week's packing other than ``share_option``'s shares of the week
    takes from each (article, unit, size) of ``article_ids``: reseller orders,
    and the shares of the other share options and of other weeks, packed Monday
    to Sunday.

    The planning stock is read at the close of the Sunday before, so packing
    dated before the Monday is in it already; the planning row subtracts its
    own shares itself."""
    monday = Week(year, week).monday()
    total: defaultdict[tuple[str, str | None, str | None], Decimal] = defaultdict(
        Decimal
    )
    for (
        article_id,
        unit,
        size,
        amount,
        movement_type,
        share_year,
        share_week,
        option,
    ) in MovementShareArticle.objects.filter(
        share_article_id__in=article_ids,
        movement_type__in=(MovementTypeOptions.SHARE, MovementTypeOptions.ORDERCONTENT),
        date__gte=timezone.make_aware(datetime.combine(monday, time.min)),
        date__lt=timezone.make_aware(
            datetime.combine(monday + timedelta(days=7), time.min)
        ),
    ).values_list(
        "share_article_id",
        "unit",
        "size",
        "amount",
        "movement_type",
        "share_content__share__year",
        "share_content__share__delivery_week",
        "share_content__share__share_type_variation__share_type__share_option",
    ):
        own = movement_type == MovementTypeOptions.SHARE and (
            share_year,
            share_week,
            option,
        ) == (year, week, share_option)
        if not own:
            total[(str(article_id), unit, size)] -= amount
    return dict(total)


# The field naming the entry an entered movement of each type comes from.
_ENTRY_FIELD = {
    MovementTypeOptions.HARVEST: "harvest_id",
    MovementTypeOptions.PURCHASE: "purchase_id",
    MovementTypeOptions.WASTE: "waste_id",
}


def _entered_movements(
    dates: set[date], article_ids: list[str] | None, movement_type: MovementTypeOptions
) -> dict[date, AmountByStorage]:
    """The ``movement_type`` movements on each of ``dates`` of every storage
    whose harvest, purchase or waste of that date has been entered, by
    storage; of ``article_ids`` only, unless that is None. An entry's
    correction nets the plan of its own storage, so a storage planned but not
    entered stays out."""
    if not dates:
        return {}
    # A range on ``date`` rather than ``date__date__in``, so the index serves it.
    movements = MovementShareArticle.objects.filter(
        movement_type=movement_type,
        date__gte=timezone.make_aware(datetime.combine(min(dates), time.min)),
        date__lt=timezone.make_aware(
            datetime.combine(max(dates) + timedelta(days=1), time.min)
        ),
    )
    if article_ids is not None:
        movements = movements.filter(share_article_id__in=article_ids)
    amounts: defaultdict[date, AmountByStorage] = defaultdict(dict)
    entered: set[tuple[date, tuple]] = set()
    for (
        moment,
        article_id,
        unit,
        size,
        storage_id,
        amount,
        entry_id,
    ) in movements.values_list(
        "date",
        "share_article_id",
        "unit",
        "size",
        "storage_id",
        "amount",
        _ENTRY_FIELD[movement_type],
    ):
        day = timezone.localtime(moment).date()
        if day not in dates:
            continue
        storage_key = (
            str(article_id),
            unit,
            size,
            str(storage_id) if storage_id else None,
        )
        by_storage = amounts[day]
        by_storage[storage_key] = by_storage.get(storage_key, Decimal("0")) + amount
        if entry_id is not None:
            entered.add((day, storage_key))

    entered_by_date: defaultdict[date, AmountByStorage] = defaultdict(dict)
    for day, storage_key in entered:
        entered_by_date[day][storage_key] = amounts[day][storage_key]
    return dict(entered_by_date)


def _packing_date(
    day: SharesDeliveryDay, packing_days: set[int | None], year: int, week: int
) -> date:
    """When the day's shares of the week are packed, as the packing movements
    date it: a share's own packing day, or its delivery day where it carries
    none, a week back when it falls after the delivery day. Shares packed on
    different days are read before the first of them; a week without shares
    goes by the day's default."""
    if packing_days:
        candidates = {
            packing_day if packing_day is not None else day.day_number
            for packing_day in packing_days
        }
    elif day.default_packing_day is not None:
        candidates = {day.default_packing_day}
    else:
        candidates = {day.day_number}
    dates = []
    for packing_day in candidates:
        packing_year, packing_week = compute_rolled_back_week(
            year, week, packing_day, day.day_number
        )
        dates.append(Week(packing_year, packing_week).day(packing_day))
    return min(dates)


def _stock_by_article(
    stock_data: dict[tuple, dict], harvests: AmountByStorage
) -> StockByArticle:
    """The stock of each (article, unit, size) over its storages, each with
    the ``harvests`` it takes in on the packing day: what each holds for the
    packing to draw on, a storage with nothing or less counting nothing."""
    storages: dict[tuple, Mapping[str, Any]] = dict(stock_data)
    for storage_key, amount in harvests.items():
        storages[storage_key] = _with_movement(storages.get(storage_key, {}), amount)

    totals: defaultdict[tuple[str, str | None, str | None], Decimal] = defaultdict(
        Decimal
    )
    for (article_id, unit, size, _storage), values in storages.items():
        available = allocatable_amount(values)
        if available is not None:
            totals[(str(article_id), unit, size)] += Decimal(str(available))
    return dict(totals)


def _with_movement(values: Mapping[str, Any], amount: Decimal) -> dict[str, Any]:
    """A storage's reading with ``amount`` moved into it (out of it, when
    negative), its count of the day before included where it has one."""
    counted = values.get("current_stock_amount")
    return {
        **values,
        "theoretical_current_stock": (
            Decimal(str(values.get("theoretical_current_stock") or 0)) + amount
        ),
        "current_stock_amount": (
            None if counted is None else Decimal(str(counted)) + amount
        ),
    }
