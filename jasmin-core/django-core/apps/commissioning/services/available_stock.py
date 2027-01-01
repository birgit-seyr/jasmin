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
entered. A plan for a storage without an entry stays out.

What else is packed on the packing day comes off: reseller orders, the other
delivery days' shares and the other share options. Each row then shows what is
left for its own shares, which the page compares it with.

The planning's stock at the start of a week that isn't past takes in the
harvests, purchases and waste entered for the week, so a harvest brought in on
the Monday is there to plan from on the Monday.

In every week, past or not, the planning's stock puts back the week's own
packing dated in the week before and, for a row with the forecast, leaves out
the week's own planned harvest there: the planning counts both in the week.

The harvest, washing and cleaning lists take off only the stock that isn't still
to be packed for a share or order whose goods came in before the list's day.

The offer proposals add Monday's stock to the week's forecast less the shares'
need, so they read it without what the week itself has moved by then.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from isoweek import Week

from ..models import (
    MovementShareArticle,
    OrderContent,
    Share,
    ShareContent,
    SharesDeliveryDay,
)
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


def add_available_stock(rows: list[dict[str, Any]], share_option: str | None) -> None:
    """Give each ``share_option`` planning row, for every delivery day of its
    week whose day before packing is today or past, its article's stock in the
    row's unit and size before the day's shares are packed, summed over the
    storages as the packing allocation draws on them (``allocatable_amount``),
    less what else is packed that day."""
    for year, week in {(row["year"], row["delivery_week"]) for row in rows}:
        week_rows = [
            row for row in rows if (row["year"], row["delivery_week"]) == (year, week)
        ]
        stock_by_day = _stock_before_packing(
            year,
            week,
            share_option,
            sorted({str(row["share_article"]) for row in week_rows}),
        )
        for row in week_rows:
            article = (str(row["share_article"]), row["unit"], row["size"])
            for day_id, stock in stock_by_day.items():
                row[available_stock_key(day_id)] = float(
                    stock.get(article, Decimal("0"))
                )


def _stock_before_packing(
    year: int, week: int, share_option: str | None, article_ids: list[str]
) -> dict[str, StockByArticle]:
    """The stock of ``article_ids`` left for the ``share_option`` shares of each
    delivery day running in the week whose day before packing has come, by the
    day's id."""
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
    packed_beside = _packed_beside_the_days_shares(
        {day_id: packing_date for day_id, (packing_date, _) in readings.items()},
        year,
        week,
        share_option,
        article_ids,
    )
    return {
        day_id: {
            article: max(
                amount - packed_beside[day_id].get(article, Decimal("0")),
                Decimal("0"),
            )
            for article, amount in _stock_by_article(
                stock_by_date[before_packing],
                harvests_by_date.get(packing_date, {}),
            ).items()
        }
        for day_id, (packing_date, before_packing) in readings.items()
    }


def _packed_beside_the_days_shares(
    packing_dates: dict[str, date],
    year: int,
    week: int,
    share_option: str | None,
    article_ids: list[str],
) -> dict[str, StockByArticle]:
    """By delivery day, what its packing date in ``packing_dates`` takes from
    each (article, unit, size) of ``article_ids`` besides the day's own
    ``share_option`` shares of the week: reseller orders, other delivery days,
    other share options and other weeks."""
    if not packing_dates:
        return {}
    first, last = min(packing_dates.values()), max(packing_dates.values())
    beside: dict[str, defaultdict[tuple[str, str | None, str | None], Decimal]] = {
        day_id: defaultdict(Decimal) for day_id in packing_dates
    }
    for (
        moment,
        article_id,
        unit,
        size,
        amount,
        *share,
    ) in MovementShareArticle.objects.filter(
        share_article_id__in=article_ids,
        movement_type__in=(
            MovementTypeOptions.SHARE,
            MovementTypeOptions.ORDERCONTENT,
        ),
        date__gte=timezone.make_aware(datetime.combine(first, time.min)),
        date__lt=timezone.make_aware(
            datetime.combine(last + timedelta(days=1), time.min)
        ),
    ).values_list(
        "date",
        "share_article_id",
        "unit",
        "size",
        "amount",
        "share_content__share__year",
        "share_content__share__delivery_week",
        "share_content__share__share_type_variation__share_type__share_option",
        "share_content__share__delivery_day_id",
    ):
        packed_on = timezone.localtime(moment).date()
        for day_id, packing_date in packing_dates.items():
            own = share == [year, week, share_option, day_id]
            if packed_on == packing_date and not own:
                beside[day_id][(str(article_id), unit, size)] -= amount
    return {day_id: dict(amounts) for day_id, amounts in beside.items()}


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


def with_the_weeks_packing_in_the_week_before(
    stock_data: dict[tuple, dict], year: int, week: int
) -> dict[tuple, dict]:
    """``stock_data``, the stock at the close of the Sunday before the week,
    with what the week's own shares and orders packed in the week before took
    put back into the storage it came from: a packing day after the delivery
    day lies there (``compute_rolled_back_week``), and the planning counts that
    packing in the week, the row's own shares itself and the rest as
    ``other_demand_this_week``.

    Put back storage by storage, before a storage below zero is taken as
    nothing, so a shortage the packing ran into still shows; and whether or
    not the storage was counted since, as a count after the packing holds what
    the packing left."""
    with_packing = dict(stock_data)
    start, end = _the_week_before(year, week)
    for (
        article_id,
        unit,
        size,
        storage_id,
        amount,
    ) in MovementShareArticle.objects.filter(
        Q(
            movement_type=MovementTypeOptions.SHARE,
            share_content__share__year=year,
            share_content__share__delivery_week=week,
        )
        | Q(
            movement_type=MovementTypeOptions.ORDERCONTENT,
            order_content__order__year=year,
            order_content__order__delivery_week=week,
        ),
        date__gte=start,
        date__lt=end,
    ).values_list("share_article_id", "unit", "size", "storage_id", "amount"):
        storage_key = _storage_key(article_id, unit, size, storage_id)
        with_packing[storage_key] = _with_movement(
            with_packing.get(storage_key, {}), -amount
        )
    return with_packing


def leave_the_weeks_earlier_harvest_to_the_forecast(
    rows: list[dict[str, Any]],
) -> None:
    """Leave to the forecast of each row that carries one the week's own
    harvest dated in the week before: a harvesting day after the delivery day
    lies there (``compute_rolled_back_week``), and the stock at the close of
    the Sunday before holds it.

    The row's stock loses the week's planned harvest there that wasn't
    entered, which the forecast stands for, and ``harvested_this_week`` counts
    against the forecast what was entered on the days the week's harvest is
    planned. Worked out per article over its storages, as the movements of the
    day move goods between storages (washing, cleaning). A row without the
    forecast keeps the harvest in its stock, standing in for the forecast it
    doesn't show.

    Such an entry counts in full, unlike an entry of the week itself, which
    counts only what it lifts its storage above zero
    (``with_entered_movements_of_the_week``): what the week before then took
    from it is taken from the forecast's harvest, not from older stock."""
    for year, week in {(row["year"], row["delivery_week"]) for row in rows}:
        week_rows = [
            row
            for row in rows
            if (row["year"], row["delivery_week"]) == (year, week)
            and row.get("forecast") is not None
        ]
        if not week_rows:
            continue
        article_ids = sorted({str(row["share_article"]) for row in week_rows})
        window = _the_week_before(year, week)
        harvest = _the_weeks_earlier_harvest(
            year, week, article_ids, window, _last_count_by_storage(article_ids, window)
        )
        for row in week_rows:
            article = (str(row["share_article"]), row["unit"], row["size"])
            if article not in harvest:
                continue
            not_entered, entered = harvest[article]
            # Each storage below zero counts as nothing in the stock, so the
            # harvest taken out can't take it below zero either.
            stock = Decimal(str(row.get("current_stock_begin_of_week") or 0))
            row["current_stock_begin_of_week"] = float(
                max(stock - not_entered, Decimal("0"))
            )
            row["harvested_this_week"] = float(
                Decimal(str(row.get("harvested_this_week") or 0)) + entered
            )


def _the_week_before(year: int, week: int) -> tuple[datetime, datetime]:
    """The week before ``week``, Monday to Sunday, as a range of moments."""
    monday = Week(year, week).monday()
    return (
        timezone.make_aware(datetime.combine(monday - timedelta(days=7), time.min)),
        timezone.make_aware(datetime.combine(monday, time.min)),
    )


def _last_count_by_storage(
    article_ids: list[str], window: tuple[datetime, datetime]
) -> dict[tuple, datetime]:
    """When each storage of ``article_ids`` was last counted in ``window``."""
    last_count: dict[tuple, datetime] = {}
    for (
        moment,
        article_id,
        unit,
        size,
        storage_id,
    ) in MovementShareArticle.objects.filter(
        movement_type=MovementTypeOptions.INVENTORY,
        counted_amount__isnull=False,
        share_article_id__in=article_ids,
        date__gte=window[0],
        date__lt=window[1],
    ).values_list("date", "share_article_id", "unit", "size", "storage_id"):
        storage_key = _storage_key(article_id, unit, size, storage_id)
        last_count[storage_key] = max(moment, last_count.get(storage_key, moment))
    return last_count


def _the_weeks_earlier_harvest(
    year: int,
    week: int,
    article_ids: list[str],
    window: tuple[datetime, datetime],
    last_count: dict[tuple, datetime],
) -> dict[tuple[str, str | None, str | None], tuple[Decimal, Decimal]]:
    """For each (article, unit, size) with a harvest planned in ``window`` for
    the forecast of the week: the week's planned harvest on the days and
    storages not entered and not counted since, and what was entered on the
    days of those plans less what was planned for other weeks there.

    An entry takes the place of its day and storage's plans (its movement is
    the counted amount less them), whatever week they were for. An entry into
    another storage on a planned day counts for the week too; one on a day
    without the week's plan is the week before's own harvest."""
    total: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    planned_for_the_week: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    planned_for_others: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    entered: set[tuple] = set()
    moments: dict[tuple, datetime] = {}
    for (
        moment,
        article_id,
        unit,
        size,
        storage_id,
        amount,
        harvest_id,
        forecast_year,
        forecast_week,
    ) in MovementShareArticle.objects.filter(
        movement_type=MovementTypeOptions.HARVEST,
        share_article_id__in=article_ids,
        date__gte=window[0],
        date__lt=window[1],
    ).values_list(
        "date",
        "share_article_id",
        "unit",
        "size",
        "storage_id",
        "amount",
        "harvest_id",
        "theoretical_harvest__forecast__year",
        "theoretical_harvest__forecast__delivery_week",
    ):
        bucket = (
            timezone.localtime(moment).date(),
            _storage_key(article_id, unit, size, storage_id),
        )
        moments[bucket] = max(moment, moments.get(bucket, moment))
        total[bucket] += amount
        if harvest_id is not None:
            entered.add(bucket)
        elif (forecast_year, forecast_week) == (year, week):
            planned_for_the_week[bucket] += amount
        else:
            planned_for_others[bucket] += amount

    planned_articles = {bucket[1][:3] for bucket in planned_for_the_week}
    harvest: dict[tuple, tuple[Decimal, Decimal]] = {
        article: (Decimal("0"), Decimal("0")) for article in planned_articles
    }
    for bucket, planned in planned_for_the_week.items():
        storage_key = bucket[1]
        counted = last_count.get(storage_key)
        if bucket in entered or (counted is not None and counted > moments[bucket]):
            continue
        not_entered, entered_amount = harvest[storage_key[:3]]
        harvest[storage_key[:3]] = (not_entered + planned, entered_amount)
    planned_days = {(day, storage_key[:3]) for day, storage_key in planned_for_the_week}
    for bucket in entered:
        day, storage_key = bucket
        if (day, storage_key[:3]) in planned_days:
            not_entered, entered_amount = harvest[storage_key[:3]]
            for_the_week = max(total[bucket] - planned_for_others[bucket], Decimal("0"))
            harvest[storage_key[:3]] = (not_entered, entered_amount + for_the_week)
    return harvest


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
    to Sunday, and the week's own orders and shares of other share options
    packed in the week before.

    The planning stock is read at the close of the Sunday before, so packing
    dated before the Monday is in it already, but for the week's own, which
    goes back into it (``with_the_weeks_packing_in_the_week_before``); the
    planning row subtracts its own shares itself."""
    monday = Week(year, week).monday()
    total: defaultdict[tuple[str, str | None, str | None], Decimal] = defaultdict(
        Decimal
    )
    for (
        moment,
        article_id,
        unit,
        size,
        amount,
        movement_type,
        share_year,
        share_week,
        option,
        order_year,
        order_week,
    ) in MovementShareArticle.objects.filter(
        share_article_id__in=article_ids,
        movement_type__in=(MovementTypeOptions.SHARE, MovementTypeOptions.ORDERCONTENT),
        date__gte=_the_week_before(year, week)[0],
        date__lt=timezone.make_aware(
            datetime.combine(monday + timedelta(days=7), time.min)
        ),
    ).values_list(
        "date",
        "share_article_id",
        "unit",
        "size",
        "amount",
        "movement_type",
        "share_content__share__year",
        "share_content__share__delivery_week",
        "share_content__share__share_type_variation__share_type__share_option",
        "order_content__order__year",
        "order_content__order__delivery_week",
    ):
        if movement_type == MovementTypeOptions.SHARE:
            is_the_weeks = (share_year, share_week) == (year, week)
            own = is_the_weeks and option == share_option
        else:
            is_the_weeks = (order_year, order_week) == (year, week)
            own = False
        if own or (timezone.localtime(moment).date() < monday and not is_the_weeks):
            continue
        total[(str(article_id), unit, size)] -= amount
    return dict(total)


def without_the_goods_still_to_pack(
    stock_data: dict[tuple, dict], day: date
) -> dict[tuple, dict]:
    """``stock_data``, the stock at the close of the day before ``day``, less
    what is spoken for: storage by storage, what each share or order line is
    packed from there on ``day`` or in the six days after it, less what the
    same line is still harvested, bought, washed or cleaned into that storage
    in those days. What is left is free for the lists of ``day`` to take off.

    So a line on a list of ``day`` or of a later day reserves nothing, as it
    brings its own goods; one harvested before, or planned from stock without a
    harvest, reserves all it packs. Each line is netted on its own, as one
    line's harvest doesn't serve another's packing.

    Six days are enough: a line's goods come in at most six days before its
    delivery, and its packing is never after it. Shares of the next week planned
    from stock and packed within those days reserve it too, so the lists then
    rather ask for too much than too little."""
    article_ids = sorted(
        {
            key[0]
            for key, values in stock_data.items()
            if allocatable_amount(values) is not None
        }
    )
    if not article_ids:
        return stock_data
    change_by_line: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    for (
        article_id,
        unit,
        size,
        storage_id,
        amount,
        share_line,
        order_line,
    ) in (
        MovementShareArticle.objects.filter(
            share_article_id__in=article_ids,
            date__gte=timezone.make_aware(datetime.combine(day, time.min)),
            date__lt=timezone.make_aware(
                datetime.combine(day + timedelta(days=7), time.min)
            ),
        )
        .annotate(
            share_line=_line_id("share_content_id"),
            order_line=_line_id("order_content_id"),
        )
        # Entered harvests, counts, waste and manual corrections belong to no line.
        .filter(Q(share_line__isnull=False) | Q(order_line__isnull=False))
        .values_list(
            "share_article_id",
            "unit",
            "size",
            "storage_id",
            "amount",
            "share_line",
            "order_line",
        )
    ):
        storage_key = _storage_key(article_id, unit, size, storage_id)
        change_by_line[(storage_key, share_line, order_line)] += amount

    free = dict(stock_data)
    for (storage_key, _share_line, _order_line), change in change_by_line.items():
        if change < 0 and storage_key in free:
            free[storage_key] = _with_movement(free[storage_key], change)
    return free


def without_the_weeks_own_goods(
    stock_data: dict[tuple, dict], year: int, week: int
) -> dict[tuple, dict]:
    """``stock_data``, the stock at the close of the week's Monday, as if the
    week's shares and orders had moved nothing by then: storage by storage
    without the week's own harvest, with its own packing put back and its own
    washing and cleaning undone. For whoever counts the week's forecast and its
    need in full beside the stock.

    A storage counted since is treated alike, as the count holds what the
    harvest brought in and lacks what was packed.

    A harvest on the Monday is always the week's own. On a day of the week
    before (``compute_rolled_back_week``) an entry takes the place of all plans
    of its day and storage, so there the week's own is what was harvested on
    the days its harvest is planned, less the plans for other weeks.

    What the office adds by hand to a harvest, washing or cleaning belongs to no
    line: it is the week's own on a day the week's own goods are harvested,
    washed or cleaned."""
    week_before, monday_start = _the_week_before(year, week)
    monday = monday_start.date()
    share_lines = set(
        ShareContent.objects.filter(
            share__year=year, share__delivery_week=week
        ).values_list("pk", flat=True)
    )
    order_lines = set(
        OrderContent.objects.filter(
            order__year=year, order__delivery_week=week
        ).values_list("pk", flat=True)
    )
    own_change: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    # Per day, movement type and storage: every harvest, and the washing and
    # cleaning of no line.
    to_attribute: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    planned_for_others: defaultdict[tuple, Decimal] = defaultdict(Decimal)
    # The days and movement types the week's own goods have.
    own_days: set[tuple] = set()
    for (
        moment,
        article_id,
        unit,
        size,
        storage_id,
        amount,
        movement_type,
        harvest_id,
        share_line,
        order_line,
    ) in (
        MovementShareArticle.objects.filter(
            share_article_id__in={key[0] for key in stock_data},
            movement_type__in=(
                MovementTypeOptions.HARVEST,
                MovementTypeOptions.WASH,
                MovementTypeOptions.CLEAN,
                MovementTypeOptions.SHARE,
                MovementTypeOptions.ORDERCONTENT,
            ),
            date__gte=week_before,
            date__lt=timezone.make_aware(
                datetime.combine(monday + timedelta(days=1), time.min)
            ),
        )
        .annotate(
            share_line=_line_id("share_content_id"),
            order_line=_line_id("order_content_id"),
        )
        .values_list(
            "date",
            "share_article_id",
            "unit",
            "size",
            "storage_id",
            "amount",
            "movement_type",
            "harvest_id",
            "share_line",
            "order_line",
        )
    ):
        storage_key = _storage_key(article_id, unit, size, storage_id)
        of_the_week = share_line in share_lines or order_line in order_lines
        day = timezone.localtime(moment).date()
        bucket = (day, movement_type, storage_key)
        own_day = (day, movement_type, storage_key[:3])
        if movement_type != MovementTypeOptions.HARVEST:
            if of_the_week:
                own_change[storage_key] += amount
                own_days.add(own_day)
            elif share_line is None and order_line is None:
                to_attribute[bucket] += amount
            continue
        to_attribute[bucket] += amount
        if of_the_week or day == monday:
            own_days.add(own_day)
        elif harvest_id is None and (share_line is not None or order_line is not None):
            planned_for_others[bucket] += amount

    for bucket, amount in to_attribute.items():
        day, movement_type, storage_key = bucket
        if (day, movement_type, storage_key[:3]) not in own_days:
            continue
        if movement_type == MovementTypeOptions.HARVEST:
            amount = max(amount - planned_for_others[bucket], Decimal("0"))
        own_change[storage_key] += amount
    return {
        storage_key: _with_movement(values, -own_change[storage_key])
        for storage_key, values in stock_data.items()
    }


def _line_id(line_field: str) -> Coalesce:
    """The id of the share or order line (``line_field``) a movement packs, or
    a plan brings in, goods for."""
    return Coalesce(
        line_field,
        f"theoretical_harvest__{line_field}",
        f"theoretical_purchase__{line_field}",
        f"theoretical_wash_amount__{line_field}",
        f"theoretical_clean_amount__{line_field}",
    )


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
        storage_key = _storage_key(article_id, unit, size, storage_id)
        by_storage = amounts[day]
        by_storage[storage_key] = by_storage.get(storage_key, Decimal("0")) + amount
        if entry_id is not None:
            entered.add((day, storage_key))

    entered_by_date: defaultdict[date, AmountByStorage] = defaultdict(dict)
    for day, storage_key in entered:
        entered_by_date[day][storage_key] = amounts[day][storage_key]
    return dict(entered_by_date)


def _storage_key(
    article_id: Any, unit: str | None, size: str | None, storage_id: Any
) -> tuple[str, str | None, str | None, str | None]:
    """A movement's key in the stock reading."""
    return (str(article_id), unit, size, str(storage_id) if storage_id else None)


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
