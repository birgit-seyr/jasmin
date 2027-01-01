"""
Shared helpers for creating theoretical objects (TheoreticalHarvest,
TheoreticalPurchase, TheoreticalWashAmount, TheoreticalCleanAmount)
from both ShareContent and OrderContent sources.

After bulk-creating the theoretical objects, this module also creates
the corresponding *theoretical movements* (``is_theoretical=True``) so
that stock calculations include planning data automatically.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NamedTuple

from django.db import transaction

from ..constants import PURCHASE_DAY
from ..models import (
    CleanAmount,
    Harvest,
    MovementShareArticle,
    Purchase,
    Storage,
    TheoreticalCleanAmount,
    TheoreticalHarvest,
    TheoreticalPurchase,
    TheoreticalWashAmount,
    WashAmount,
)
from ..models.choices import UnitOptions
from ..utils.iso_week_utils import compute_rolled_back_week, make_noon_datetime
from .past_days import PastDays
from .purchase_plan_rows import default_amount_per_pu

if TYPE_CHECKING:
    from ..models import Forecast, OrderContent, Reseller, ShareArticle, ShareContent

logger = logging.getLogger(__name__)

_AMOUNT_PER_PU_MAP: dict[str, str] = {
    UnitOptions.KG: "default_kg_per_pu_harvest",
    UnitOptions.PCS: "default_pieces_per_pu_harvest",
    UnitOptions.BUNCH: "default_bunches_per_pu_harvest",
}


# ──────────────────────────────────────────────────────
# Unified descriptor for a source item (ShareContent or OrderContent)
# ──────────────────────────────────────────────────────


@dataclass(kw_only=True)
class TheoreticalSourceData:
    """Normalised view of a ShareContent or OrderContent for theoretical object
    creation. Exactly one of ``share_content`` and ``order_content`` is set."""

    year: int
    delivery_week: int
    delivery_day: int
    harvesting_day: int | None
    washing_day: int | None
    cleaning_day: int | None
    share_article: ShareArticle
    amount: Decimal | None
    unit: str
    size: str
    note: str | None
    washing: bool
    cleaning: bool
    forecast: Forecast | None = None
    seller: Reseller | None = None
    is_purchased: bool = False
    share_content: ShareContent | None = None
    order_content: OrderContent | None = None
    storage: Storage | None = None
    # A share content's amount times the number of shares it fills; ``amount``
    # when not given.
    total_amount_for_shares: Decimal | None = None
    comes_from_long_term_storage: bool = False

    def __post_init__(self) -> None:
        if self.total_amount_for_shares is None:
            self.total_amount_for_shares = self.amount

    @property
    def has_forecast(self) -> bool:
        return self.forecast is not None

    @property
    def needs_harvest(self) -> bool:
        # A purchased article is supplied via TheoreticalPurchase, never
        # harvested — even if it ALSO carries a Forecast row (planning can
        # attach one). Without the ``not is_purchased`` guard both a harvest AND
        # a purchase are built for it, supplying the same demand twice.
        # ``needs_harvest`` / ``needs_purchase`` are thus
        # mutually exclusive.
        return self.has_forecast and not self.is_purchased

    @property
    def needs_purchase(self) -> bool:
        return self.is_purchased

    @property
    def needs_wash(self) -> bool:
        return bool(self.washing)

    @property
    def needs_clean(self) -> bool:
        return bool(self.cleaning)

    @property
    def has_positive_amount(self) -> bool:
        return bool(self.amount and self.amount > 0)

    @property
    def content_kwargs(self) -> dict[str, Any]:
        """Return the FK kwarg pointing to the source (share_content or order_content)."""
        if self.share_content is not None:
            return {"share_content": self.share_content}
        return {"order_content": self.order_content}

    @property
    def source_key(self) -> tuple[str, str]:
        if self.share_content is not None:
            return ("share_content", self.share_content.pk)
        if self.order_content is None:
            raise ValueError("A source has a share content or an order content.")
        return ("order_content", self.order_content.pk)


# ──────────────────────────────────────────────────────
# Builder functions for individual theoretical objects
# ──────────────────────────────────────────────────────


def _build_theoretical_harvest(
    src: TheoreticalSourceData, past_days: PastDays
) -> TheoreticalHarvest | None:
    if src.harvesting_day is None:
        return None

    harvest_year, harvest_week = compute_rolled_back_week(
        src.year,
        src.delivery_week,
        src.harvesting_day,
        src.delivery_day,
    )

    theoretical = TheoreticalHarvest(
        year=harvest_year,
        delivery_week=harvest_week,
        day_number=src.harvesting_day,
        share_article=src.share_article,
        amount=src.total_amount_for_shares,
        unit=src.unit,
        # A linked forecast has the content's own size, so the harvest is
        # planned on it: the actual harvest then offsets this one instead of
        # landing on a separate size.
        size=src.size,
        forecast=src.forecast,
        note=src.note,
        storage=src.storage,
        for_order_content=src.order_content is not None,
        **src.content_kwargs,
    )
    if past_days.leave_out("harvests", src, theoretical):
        return None
    return theoretical


def _ensure_harvest_placeholder(
    src: TheoreticalSourceData, harvest_year: int, harvest_week: int
) -> None:
    """Create or update the placeholder Harvest row (for the harvesting list).

    The article's crate and amount per PU are only where a new row starts: the
    gardeners may change them on the row, and a later recompute keeps theirs.
    """
    amount_per_pu_attr = _AMOUNT_PER_PU_MAP.get(src.unit)
    harvest, created = Harvest.objects.get_or_create(
        year=harvest_year,
        delivery_week=harvest_week,
        day_number=src.harvesting_day,
        share_article=src.share_article,
        unit=src.unit,
        size=src.size,
        storage=src.storage,
        defaults={
            "amount": None,
            "harvesting_crate": src.share_article.default_crate_harvest,
            "amount_per_pu": (
                getattr(src.share_article, amount_per_pu_attr)
                if amount_per_pu_attr
                else None
            ),
            "washing": src.washing,
            "cleaning": src.cleaning,
        },
    )
    if not created:
        harvest.washing = src.washing
        harvest.cleaning = src.cleaning
        harvest.save(update_fields=["washing", "cleaning"])


def _build_theoretical_purchase(src: TheoreticalSourceData) -> TheoreticalPurchase:
    return TheoreticalPurchase(
        year=src.year,
        delivery_week=src.delivery_week,
        day_number=PURCHASE_DAY,
        share_article=src.share_article,
        amount=src.total_amount_for_shares,
        unit=src.unit,
        size=src.size,
        seller=src.seller,
        note=src.note,
        storage=src.storage,
        **src.content_kwargs,
    )


def _ensure_purchase_placeholder(src: TheoreticalSourceData) -> None:
    """Make sure the planned purchase has a row on its weekly slot: the
    supplier's own, an empty placeholder, which follows the plan to its
    supplier, or else a purchase documented from another supplier, which keeps
    its own and carries the plan. Only an empty slot gets a new placeholder,
    which starts from the article's amount per packaging unit; a row already
    there keeps its own, as the office's order is counted in it."""
    slot = Purchase.objects.filter(
        year=src.year,
        delivery_week=src.delivery_week,
        day_number=PURCHASE_DAY,
        share_article=src.share_article,
        unit=src.unit,
        size=src.size,
        storage=src.storage,
    )
    if slot.filter(seller=src.seller).exists():
        return
    # Locked, and re-checked under the lock: a purchase that filled the
    # placeholder meanwhile is documented and keeps its supplier.
    placeholder = (
        slot.filter(amount__isnull=True).select_for_update().order_by("pk").first()
    )
    if placeholder is not None:
        if src.seller:
            placeholder.seller = src.seller
            placeholder.save(update_fields=["seller"])
        return
    if slot.exists():
        return
    Purchase.objects.get_or_create(
        year=src.year,
        delivery_week=src.delivery_week,
        day_number=PURCHASE_DAY,
        share_article=src.share_article,
        unit=src.unit,
        size=src.size,
        storage=src.storage,
        seller=src.seller,
        defaults={
            "amount": None,
            "amount_per_pu": default_amount_per_pu(src.share_article, src.unit),
        },
    )


def _processing_storage(
    src: TheoreticalSourceData, short_term_storage: Storage | None
) -> Storage | None:
    """Storage a wash/clean theoretical must use — always the SHORT-term harvest
    storage (where washed/cleaned produce lands). For a long-term line
    ``src.storage`` is the LONG-term storage, so substitute the resolved
    short-term one; a short-term line's ``src.storage`` already is it. Falls back
    to ``src.storage`` if no short-term storage was resolved (misconfiguration).
    Wash/Clean theoreticals carry ``RequiresShortTermStorageMixin``, so this is
    the invariant the bulk_create path must honour."""
    if src.comes_from_long_term_storage and short_term_storage is not None:
        return short_term_storage
    return src.storage


class _ProcessingSpec(NamedTuple):
    """Wash-vs-Clean parametrization for the theoretical processing paths.

    The two paths are identical bar the models, the day/needs field and the
    movement's ``movement_type`` + FK. Capturing that here lets the build,
    placeholder, create-branch and movement loops each exist exactly once, so a
    fix to one can never silently drift from the other.
    """

    created_key: str  # key under ``created_objects`` ("washes" / "cleans")
    theoretical_model: type  # Theoretical{Wash,Clean}Amount
    placeholder_model: type  # {Wash,Clean}Amount (actual placeholder)
    day_field: str  # attr on the source ("washing_day" / "cleaning_day")
    needs_field: str  # attr on the source ("needs_wash" / "needs_clean")
    movement_type: str  # MovementShareArticle.movement_type
    movement_fk_field: str  # FK on the movement pointing back to the theoretical


_PROCESSING: list[_ProcessingSpec] = [
    _ProcessingSpec(
        created_key="washes",
        theoretical_model=TheoreticalWashAmount,
        placeholder_model=WashAmount,
        day_field="washing_day",
        needs_field="needs_wash",
        movement_type="WASH",
        movement_fk_field="theoretical_wash_amount",
    ),
    _ProcessingSpec(
        created_key="cleans",
        theoretical_model=TheoreticalCleanAmount,
        placeholder_model=CleanAmount,
        day_field="cleaning_day",
        needs_field="needs_clean",
        movement_type="CLEAN",
        movement_fk_field="theoretical_clean_amount",
    ),
]


def _build_theoretical_processing(
    spec: _ProcessingSpec,
    src: TheoreticalSourceData,
    short_term_storage: Storage | None,
    past_days: PastDays,
):
    """Build the theoretical Wash/Clean object for *src* (or ``None`` when the
    source has no processing day for *spec*, or the build leaves it out)."""
    day_number = getattr(src, spec.day_field)
    if day_number is None:
        return None

    processing_year, processing_week = compute_rolled_back_week(
        src.year,
        src.delivery_week,
        day_number,
        src.delivery_day,
    )

    theoretical = spec.theoretical_model(
        year=processing_year,
        delivery_week=processing_week,
        day_number=day_number,
        share_article=src.share_article,
        amount=src.total_amount_for_shares,
        unit=src.unit,
        size=src.size,
        storage=_processing_storage(src, short_term_storage),
        note=src.note,
        **src.content_kwargs,
    )
    if past_days.leave_out(spec.created_key, src, theoretical):
        return None
    return theoretical


def _ensure_processing_placeholder(
    spec: _ProcessingSpec,
    src: TheoreticalSourceData,
    processing_year: int,
    processing_week: int,
    short_term_storage: Storage | None = None,
) -> None:
    # The actual placeholder must share its theoretical's storage — the SHORT-term
    # harvest storage (via _processing_storage), NOT src.storage which is LONG-term
    # for a comes_from_long_term line. Otherwise actual + theoretical land in
    # different storage groups (summary mis-group) and the storage-less unique
    # constraint makes add_additional_theoretical_amount collide.
    spec.placeholder_model.objects.get_or_create(
        year=processing_year,
        delivery_week=processing_week,
        day_number=getattr(src, spec.day_field),
        share_article=src.share_article,
        unit=src.unit,
        size=src.size,
        defaults={
            "amount": None,
            "storage": _processing_storage(src, short_term_storage),
        },
    )


def _bulk_create_theoreticals(
    harvests: list[TheoreticalHarvest],
    purchases: list[TheoreticalPurchase],
    processing: dict[str, list],
) -> dict[str, list]:
    """Save the built theoreticals, keyed as ``create_theoretical_objects``
    returns them; a kind with none built is left out."""
    created_objects: dict[str, list] = {}
    if harvests:
        created_objects["harvests"] = TheoreticalHarvest.objects.bulk_create(harvests)
    if purchases:
        created_objects["purchases"] = TheoreticalPurchase.objects.bulk_create(
            purchases
        )
    for spec in _PROCESSING:
        items = processing[spec.created_key]
        if items:
            created_objects[spec.created_key] = (
                spec.theoretical_model.objects.bulk_create(items)
            )
    return created_objects


# ──────────────────────────────────────────────────────
# Main entry point
# ──────────────────────────────────────────────────────


@transaction.atomic
def create_theoretical_objects(
    sources: list[TheoreticalSourceData],
    *,
    create_placeholders: bool = True,
    collect_movements: list[MovementShareArticle] | None = None,
) -> dict[str, list]:
    """Create all theoretical objects for a batch of source items.

    Args:
        sources: Normalised descriptors for each ShareContent / OrderContent.
        create_placeholders: If True, also create placeholder Harvest/Purchase/
            WashAmount/CleanAmount rows.
        collect_movements: When given, the snapshot cascade is DEFERRED — every
            movement this call would have cascaded (the new theoretical
            movements and any re-derived actual corrections) is appended to
            this list instead, and the caller runs ONE
            ``SnapshotService.cascade_for_movements`` over the accumulated
            union at the end of its transaction. That collapses the multi-pass
            per-entity ``current_balance:*`` advisory-lock acquisition of a
            wipe-and-rebuild recompute into a single canonically-sorted pass,
            so two concurrent overlapping recomputes cannot AB/BA-deadlock.
            Correction mutations still happen here either way — only the
            cascade moves.
    """
    theoretical_harvests: list[TheoreticalHarvest] = []
    theoretical_purchases: list[TheoreticalPurchase] = []
    # Wash/Clean theoreticals + their comes_from_long_term flags, keyed by
    # ``_ProcessingSpec.created_key`` so the two paths share one accumulator.
    processing_theoreticals: dict[str, list] = {
        spec.created_key: [] for spec in _PROCESSING
    }
    processing_long_term_flags: dict[str, list[bool]] = {
        spec.created_key: [] for spec in _PROCESSING
    }

    # Placeholder dedup. Placeholders are keyed WITHOUT the station, so a
    # season-wide batch (one source per station × week) would otherwise
    # re-run the same get_or_create dozens of times per week. Each key
    # includes every per-source value the ensure writes, so the first
    # occurrence of each value-combination wins. Conflicting sources have no
    # canonical winner, so which one survives is arbitrary.
    ensured_harvests: set[tuple] = set()
    ensured_purchases: set[tuple] = set()
    processing_ensured: dict[str, set[tuple]] = {
        spec.created_key: set() for spec in _PROCESSING
    }

    # Resolved once for the whole batch (avoids an N+1 across sources): wash/
    # clean theoreticals must land in the short-term harvest storage.
    short_term_storage = Storage.short_term_harvest()
    past_days = PastDays(
        sources,
        {
            "harvests": TheoreticalHarvest,
            **{spec.created_key: spec.theoretical_model for spec in _PROCESSING},
        },
    )

    for src in sources:
        if not src.has_positive_amount:
            continue

        # ── Harvest ──
        if src.needs_harvest:
            theoretical_harvest = _build_theoretical_harvest(src, past_days)
            if theoretical_harvest is not None:
                theoretical_harvests.append(theoretical_harvest)
                if create_placeholders:
                    harvest_key = (
                        theoretical_harvest.year,
                        theoretical_harvest.delivery_week,
                        src.harvesting_day,
                        src.share_article.id,
                        src.unit,
                        src.size,
                        src.storage.id if src.storage else None,
                        src.washing,
                        src.cleaning,
                    )
                    if harvest_key not in ensured_harvests:
                        ensured_harvests.add(harvest_key)
                        _ensure_harvest_placeholder(
                            src,
                            theoretical_harvest.year,
                            theoretical_harvest.delivery_week,
                        )

        # ── Purchase ──
        if src.needs_purchase:
            theoretical_purchases.append(_build_theoretical_purchase(src))
            if create_placeholders:
                purchase_key = (
                    src.year,
                    src.delivery_week,
                    src.share_article.id,
                    src.unit,
                    src.size,
                    src.storage.id if src.storage else None,
                    src.seller.id if src.seller else None,
                )
                if purchase_key not in ensured_purchases:
                    ensured_purchases.add(purchase_key)
                    _ensure_purchase_placeholder(src)

        # ── Wash / Clean (spec-driven; identical shape bar model + day field) ──
        for spec in _PROCESSING:
            if not getattr(src, spec.needs_field):
                continue
            theoretical = _build_theoretical_processing(
                spec, src, short_term_storage, past_days
            )
            if theoretical is None:
                continue
            processing_theoreticals[spec.created_key].append(theoretical)
            processing_long_term_flags[spec.created_key].append(
                src.comes_from_long_term_storage
            )
            if create_placeholders:
                processing_key = (
                    theoretical.year,
                    theoretical.delivery_week,
                    getattr(src, spec.day_field),
                    src.share_article.id,
                    src.unit,
                    src.size,
                )
                ensured = processing_ensured[spec.created_key]
                if processing_key not in ensured:
                    ensured.add(processing_key)
                    _ensure_processing_placeholder(
                        spec,
                        src,
                        theoretical.year,
                        theoretical.delivery_week,
                        short_term_storage,
                    )

    created_objects = _bulk_create_theoreticals(
        theoretical_harvests, theoretical_purchases, processing_theoreticals
    )

    # ── Create theoretical movements for the new objects ──
    movements = _create_theoretical_movements(
        created_objects,
        processing_long_term_flags["washes"],
        processing_long_term_flags["cleans"],
    )

    # ── Recalculate actual correction movements if any exist ──
    if movements:
        # Corrections are mutated FIRST (so any cascade sees the corrected
        # actual amounts), but their cascade is always folded into the same
        # union as the new movements: cascading the corrected subset in a
        # separate earlier pass would acquire a subset of the entity locks
        # before the sorted full set — the subset-then-superset order can
        # AB/BA-deadlock against a concurrent single-pass acquirer.
        union: list[MovementShareArticle] = (
            collect_movements if collect_movements is not None else []
        )
        recalculate_actual_corrections(movements, collect_movements=union)
        union.extend(movements)

        if collect_movements is None:
            # The new theoretical movements shift the running balance of their
            # (share_article, unit, size, storage) entities. Cascade them so any
            # pre-existing INVENTORY snapshot dated at/after the theoretical date
            # is wiped — otherwise that snapshot shadows the new movement and
            # compute_balance returns a stale, too-low balance — and the
            # CurrentStockBalance projection is refreshed. This enforces, for the
            # theoretical-creation path, the same baseline-wipe invariant every
            # other movement chokepoint already keeps (create_movements, the
            # INVENTORY paths). One sorted union pass (new movements + corrected
            # actuals); when ``collect_movements`` is given the enclosing caller
            # runs it instead.
            from .snapshot_service import SnapshotService

            SnapshotService.cascade_for_movements(union)

    return created_objects


# ──────────────────────────────────────────────────────
# Theoretical movement creation
# ──────────────────────────────────────────────────────


def _create_theoretical_movements(
    created_objects: dict[str, list],
    wash_long_term_flags: list[bool] | None = None,
    clean_long_term_flags: list[bool] | None = None,
) -> list[MovementShareArticle]:
    """Create MovementShareArticle rows for newly created theoretical objects.

    For WASH/CLEAN movements, behaviour depends on ``comes_from_long_term_storage``:
    * **True** – create two movements: a negative movement for the long-term
      storage (stock leaves) and a positive movement for the short-term
      storage (stock arrives), as long as the farm has both.
    * **False** – skip WASH/CLEAN movement creation entirely.
    """
    movements_to_create: list[MovementShareArticle] = []

    # Normalise the per-spec long-term flag lists (a missing list defaults to
    # all-False, sized to that spec's created objects).
    provided_flags = {"washes": wash_long_term_flags, "cleans": clean_long_term_flags}
    long_term_flags_by_key: dict[str, list[bool]] = {}
    for spec in _PROCESSING:
        flags = provided_flags.get(spec.created_key)
        if flags is None:
            flags = [False] * len(created_objects.get(spec.created_key, []))
        long_term_flags_by_key[spec.created_key] = flags

    movements_to_create.extend(
        MovementShareArticle(
            date=make_noon_datetime(
                theoretical_harvest.year,
                theoretical_harvest.delivery_week,
                theoretical_harvest.day_number,
            ),
            movement_type="HARVEST",
            theoretical_harvest=theoretical_harvest,
            share_article=theoretical_harvest.share_article,
            unit=theoretical_harvest.unit,
            size=theoretical_harvest.size,
            amount=Decimal(str(theoretical_harvest.amount)),
            storage=theoretical_harvest.storage,
            is_theoretical=True,
        )
        for theoretical_harvest in created_objects.get("harvests", [])
        if theoretical_harvest.amount and theoretical_harvest.amount > 0
    )

    movements_to_create.extend(
        MovementShareArticle(
            date=make_noon_datetime(
                theoretical_purchase.year,
                theoretical_purchase.delivery_week,
                # Always PURCHASE_DAY (``_build_theoretical_purchase``).
                theoretical_purchase.day_number,
            ),
            movement_type="PURCHASE",
            theoretical_purchase=theoretical_purchase,
            share_article=theoretical_purchase.share_article,
            unit=theoretical_purchase.unit,
            size=theoretical_purchase.size,
            amount=Decimal(str(theoretical_purchase.amount)),
            storage=theoretical_purchase.storage,
            is_theoretical=True,
        )
        for theoretical_purchase in created_objects.get("purchases", [])
        if theoretical_purchase.amount and theoretical_purchase.amount > 0
    )

    # ── WASH / CLEAN movements (conditional on comes_from_long_term_storage) ──
    # A long-term line transfers stock: a negative movement leaving long-term
    # storage and a positive one arriving in short-term storage; a non-long-term
    # line creates no processing movement. The storage lookups are cached across
    # BOTH specs (the membership guard honours a legitimately cached None so
    # an unconfigured storage isn't re-queried per row).
    storage_cache: dict[str, Storage | None] = {}

    def _cached_storage(cache_key: str, fetch) -> Storage | None:
        if cache_key not in storage_cache:
            storage_cache[cache_key] = fetch()
        return storage_cache[cache_key]

    for spec in _PROCESSING:
        for theoretical, from_long_term in zip(
            created_objects.get(spec.created_key, []),
            long_term_flags_by_key[spec.created_key],
            strict=True,
        ):
            if not (theoretical.amount and theoretical.amount > 0):
                continue
            if not from_long_term:
                # Not from long-term storage → no WASH/CLEAN movements
                continue

            dt = make_noon_datetime(
                theoretical.year,
                theoretical.delivery_week,
                theoretical.day_number,
            )
            amt = Decimal(str(theoretical.amount))

            long_term_storage = _cached_storage("long_term", Storage.long_term_harvest)
            short_term_storage = _cached_storage(
                "short_term", Storage.short_term_harvest
            )
            # Without both, the goods stay where the harvest put them
            # (``Storage.select_harvest``), and nothing moves.
            if long_term_storage is None or short_term_storage is None:
                continue

            # Stock leaves the long-term storage and arrives in the short-term one.
            for storage, amount in (
                (long_term_storage, -amt),
                (short_term_storage, amt),
            ):
                movements_to_create.append(
                    MovementShareArticle(
                        date=dt,
                        movement_type=spec.movement_type,
                        share_article=theoretical.share_article,
                        unit=theoretical.unit,
                        size=theoretical.size,
                        amount=amount,
                        storage=storage,
                        is_theoretical=True,
                        **{spec.movement_fk_field: theoretical},
                    )
                )

    if not movements_to_create:
        return []

    return list(MovementShareArticle.objects.bulk_create(movements_to_create))


# ──────────────────────────────────────────────────────
# Actual correction recalculation
# ──────────────────────────────────────────────────────


DimensionKey = tuple[str, str | None, str | None, str | None, str | None]


def correction_dimension(movement: MovementShareArticle) -> DimensionKey:
    """The (share_article, unit, size, storage, movement_type) a correction nets
    in."""
    return (
        str(movement.share_article_id),
        movement.unit,
        movement.size,
        str(movement.storage_id) if movement.storage_id else None,
        movement.movement_type,
    )


def lock_theoretical_sums(dimension_keys: Iterable[DimensionKey]) -> None:
    """Take the ``theoretical_sum`` lock of each dimension, the one
    ``_sum_theoretical`` takes, in one canonical order so two takers can't
    deadlock (AB/BA). Transaction-scoped, held to the outer commit.

    A path that deletes or rewrites a correction takes these locks before
    touching any movement row: a create re-nets the day's other corrections
    under them, so a row lock taken first would deadlock with it.
    """
    from core.db_locks import acquire_advisory_xact_lock

    for share_article_id, unit, size, storage_id, movement_type in sorted(
        set(dimension_keys),
        key=lambda k: (k[0], k[1] or "", k[2] or "", k[3] or "", k[4] or ""),
    ):
        acquire_advisory_xact_lock(
            f"theoretical_sum:{share_article_id}:{unit or ''}:{size or ''}"
            f":{storage_id or ''}:{movement_type}"
        )


def _correction_order(movement: MovementShareArticle) -> tuple[str, str]:
    """Orders a day's corrections by their source document, which keeps its id
    when a re-save recreates the movement: the same entry carries the day's
    theoretical across edits."""
    return (str(movement.harvest_id or movement.purchase_id or ""), str(movement.pk))


def _renet_corrections(
    actual_corrections: list[MovementShareArticle],
    theoretical_movements: Sequence[tuple[Any, Decimal]],
) -> list[MovementShareArticle]:
    """Re-net one dimension's corrections against its theoretical movements
    (``(date, amount)`` pairs) and save those whose amount changed; returns
    them.

    The day's actual entries together replace its theoretical, so it is
    subtracted once, from a single carrier per date: the correction whose
    source document sorts first. Several entries per day are normal for
    purchases (one per seller); subtracting the theoretical from each would
    remove one plan several times.

    Netting is day-scoped: a correction nets ONLY the theoretical(s) for its OWN
    day — theoretical and actual movements for a (year, week, day) dimension
    share the same noon datetime. A cumulative ``date <= correction.date`` would
    re-subtract an earlier day's theoretical from every later correction on the
    same dimension, and even produce negative HARVEST rows.
    """
    carriers: dict[Any, MovementShareArticle] = {}
    for correction in sorted(actual_corrections, key=_correction_order):
        carriers.setdefault(correction.date, correction)

    changed: list[MovementShareArticle] = []
    for correction in actual_corrections:
        if correction.counted_amount is None:
            continue
        theoretical_sum = Decimal("0")
        if carriers[correction.date] is correction:
            theoretical_sum = sum(
                (
                    theoretical_amount
                    for movement_date, theoretical_amount in theoretical_movements
                    if movement_date == correction.date
                ),
                Decimal("0"),
            )
        new_amount = correction.counted_amount - theoretical_sum
        if correction.amount != new_amount:
            correction.amount = new_amount
            correction.save(update_fields=["amount"])
            changed.append(correction)
    return changed


def _read_reference_days(
    dates_by_dimension: dict[DimensionKey, set[Any]], movement_types: set[str]
) -> tuple[
    dict[DimensionKey, list[MovementShareArticle]],
    dict[DimensionKey, list[tuple[Any, Decimal]]],
]:
    """The corrections each dimension has on its reference days, and the
    theoretical ``(date, amount)`` pairs of the dimensions that have any: two
    reads for all dimensions, the second only when there is a correction. They
    also return the other units, sizes and storages the same articles have on
    those days; the grouping by dimension drops them."""
    on_reference_days = MovementShareArticle.objects.filter(
        share_article_id__in={key[0] for key in dates_by_dimension},
        movement_type__in=movement_types,
        date__in={day for days in dates_by_dimension.values() for day in days},
    )
    counted = on_reference_days.filter(
        is_theoretical=False, counted_amount__isnull=False
    )
    corrections_by_dimension: dict[DimensionKey, list[MovementShareArticle]] = {}
    for correction in counted.order_by("date", "pk"):
        key = correction_dimension(correction)
        if correction.date in dates_by_dimension.get(key, ()):
            corrections_by_dimension.setdefault(key, []).append(correction)
    theoreticals_by_dimension: dict[DimensionKey, list[tuple[Any, Decimal]]] = {}
    if not corrections_by_dimension:
        return corrections_by_dimension, theoreticals_by_dimension

    theoreticals = on_reference_days.filter(is_theoretical=True).values_list(
        "share_article_id",
        "unit",
        "size",
        "storage_id",
        "movement_type",
        "date",
        "amount",
    )
    for article_id, unit, size, storage_id, movement_type, day, amount in theoreticals:
        key = (
            str(article_id),
            unit,
            size,
            str(storage_id) if storage_id else None,
            movement_type,
        )
        if key in corrections_by_dimension:
            theoreticals_by_dimension.setdefault(key, []).append((day, amount))
    return corrections_by_dimension, theoreticals_by_dimension


@transaction.atomic
def recalculate_actual_corrections(
    reference_movements: list[MovementShareArticle],
    movement_types: set[str] | None = None,
    *,
    collect_movements: list[MovementShareArticle] | None = None,
) -> None:
    """Recalculate the actual correction movements on the dimensions and days
    of the given reference movements.

    For each actual movement (``is_theoretical=False`` + ``counted_amount IS NOT NULL``)
    matching the same (share_article, unit, size, storage, movement_type) and
    date as a reference movement:
        new_amount = counted_amount − Σ(theoretical amounts for same dimension & date)
    for one actual movement per date, the carrier, and
    new_amount = counted_amount for any other actual movement of that date
    (see ``_renet_corrections``). Netting is day-scoped, so a reference
    movement can change no correction of another day, and only the reference
    days are read. ``movement_types`` narrows the corrections read to those
    types; the reference movements' own by default.

    ``collect_movements``: when given, the mutated corrections are appended to
    it instead of cascaded here — the caller runs one union cascade at the end
    of its transaction (single sorted advisory-lock pass; see
    ``create_theoretical_objects``). The correction rows are saved either way.
    """
    from .snapshot_service import SnapshotService

    if not reference_movements:
        return
    if movement_types is None:
        movement_types = {movement.movement_type for movement in reference_movements}

    dates_by_dimension: dict[DimensionKey, set[Any]] = {}
    for movement in reference_movements:
        dimension = correction_dimension(movement)
        dates_by_dimension.setdefault(dimension, set()).add(movement.date)

    # Serialize per-dimension with the count-entry path: a
    # concurrent recompute and an actual-count entry must net against the SAME
    # theoretical set, else write-skew leaves the correction permanently off.
    # Taken BEFORE the current_balance cascade below, preserving the global
    # theoretical_sum → current_balance order.
    lock_theoretical_sums(dates_by_dimension)

    corrections_by_dimension, theoreticals_by_dimension = _read_reference_days(
        dates_by_dimension, movement_types
    )
    cascaded_movements: list[MovementShareArticle] = []
    for key in sorted(
        corrections_by_dimension,
        key=lambda k: (k[0], k[1] or "", k[2] or "", k[3] or "", k[4] or ""),
    ):
        theoreticals = theoreticals_by_dimension.get(key, [])
        cascaded_movements.extend(
            _renet_corrections(corrections_by_dimension[key], theoreticals)
        )

    if cascaded_movements:
        if collect_movements is not None:
            collect_movements.extend(cascaded_movements)
        else:
            SnapshotService.cascade_for_movements(cascaded_movements)


def settle_removed_movements(
    removed: list[MovementShareArticle],
    already_collected: Sequence[MovementShareArticle] = (),
) -> None:
    """Re-derive the actual corrections on the days of the ``removed``
    movements, then cascade once over them, the changed corrections and
    ``already_collected`` (the movements a recompute before this call
    deferred). Called after the delete, in its transaction."""
    from .snapshot_service import SnapshotService

    deferred_movements = [*already_collected, *removed]
    # The corrections take the theoretical_sum locks, the cascade the
    # current_balance ones. Every path takes them in this order, and the latter
    # in one sorted pass, or two overlapping writes could deadlock.
    if removed:
        recalculate_actual_corrections(removed, collect_movements=deferred_movements)
    if deferred_movements:
        SnapshotService.cascade_for_movements(deferred_movements)


def build_theoretical_objects_from_rows(
    rows: list,
    build_source: Callable[
        [Any, Storage | None, Storage | None], TheoreticalSourceData | None
    ],
    *,
    collect_movements: list[MovementShareArticle] | None = None,
) -> dict[str, list]:
    """Shared skeleton for the OrderContent / ShareContent
    ``create_all_theoretical_objects`` variants.

    Fetches both harvest storages ONCE, builds a ``TheoreticalSourceData``
    per row via the caller's ``build_source(row, short_term, long_term)``
    callback (returning ``None`` to skip a row), then creates the theoretical
    objects with placeholders. The only thing the two variants differ on is
    the per-row field mapping — that lives in the callback; the storage
    fetch, the long-vs-short selection (via ``Storage.select_harvest``), and
    the final ``create_theoretical_objects`` call are shared here.
    ``collect_movements`` defers the snapshot cascade to the caller — see
    ``create_theoretical_objects``."""
    short_term = Storage.short_term_harvest()
    long_term = Storage.long_term_harvest()
    sources: list[TheoreticalSourceData] = []
    for row in rows:
        source = build_source(row, short_term, long_term)
        if source is not None:
            sources.append(source)
    return create_theoretical_objects(
        sources, create_placeholders=True, collect_movements=collect_movements
    )
