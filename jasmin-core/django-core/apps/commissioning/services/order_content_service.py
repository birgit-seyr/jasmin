from __future__ import annotations

import enum
import math
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from django.db import transaction
from django.db.models import Q
from isoweek import Week

from ..constants import (
    crates_should_be_on_documents,
    get_default_tax_rate_articles,
    get_default_tax_rate_crates,
)
from ..errors import (
    FinalizedError,
    NotEnoughStock,
    OrderContentNotFound,
    OrderContentOfferChangeRefused,
    RequiredFieldMissing,
)
from ..models import (
    CrateOrderContent,
    Forecast,
    MovementShareArticle,
    Offer,
    Order,
    OrderContent,
    OrdersDeliveryDay,
    Storage,
    TheoreticalCleanAmount,
    TheoreticalHarvest,
    TheoreticalPurchase,
    TheoreticalWashAmount,
)
from ..models.choices import VegetableSizeOptions
from ..utils.iso_week_utils import date_from_order
from ..utils.tax_rate_utils import (
    article_pricing_on_date,
    resolve_article_tax_rate,
    resolve_crate_tax_rate,
)
from .delivery_note_invoices import current_invoices_by_delivery_note
from .order_content_locks import lock_order_content
from .order_content_rows import (
    amount_per_pu_or_one,
    invoice_identity_dict,
    serialize_order_content,
    serialize_order_metadata,
    serialize_unused_offer,
)
from .order_days import apply_order_days
from .snapshot_service import SnapshotService


class _AmountNotSent(enum.Enum):
    """Type of ``AMOUNT_NOT_SENT`` (a single-member enum so the sentinel is
    distinguishable from ``None`` for the type checker)."""

    TOKEN = "amount_not_sent"  # noqa: S105 - a sentinel, no secret


# ``update_order_content(amount=AMOUNT_NOT_SENT)``: the request body carried no
# ``amount`` (e.g. a PATCH of only ``note``), so the stored amount, the offer
# stock and the crate row stay exactly as they are. An explicit ``None`` still
# means zero.
AMOUNT_NOT_SENT = _AmountNotSent.TOKEN

# Order-line fields ``update_order_content`` may write from its ``kwargs``. An
# ALLOWLIST: the finalization stamps, the parent ``order`` and the order-level
# keys the serializer also accepts (year / delivery_week / day_number /
# reseller / the ``*_day`` planning days) are server-owned and never applied
# here, and a field added to the model later stays unwritable until listed.
# ``amount`` is passed separately because it re-balances stock and crates.
# ``offer`` is not listed: a line keeps the offer its stock came from. Whether a
# non-privileged caller may re-point ``share_article`` is decided by the viewset
# before this runs.
_UPDATABLE_ORDER_CONTENT_FIELDS = frozenset(
    {
        "share_article",
        "description",
        "unit",
        "size",
        "price_per_unit",
        "sort",
        "note",
        "rabatt",
        "tax_rate",
        "washing",
        "cleaning",
        "comes_from_long_term_storage",
    }
)


def _new_line_item_fields(
    offer: Offer | None, unit: str | None, size: str | None, sort: str | None
) -> tuple[str, str, str | None]:
    """The unit, size and sort a new order line stores: what the caller sent,
    else its offer's. A line without an offer must name its unit; a missing size
    takes the column's default, since an explicit None would be written as NULL.
    """
    if offer:
        if unit is None:
            unit = offer.unit
        if size is None:
            size = offer.size
        if sort is None:
            sort = offer.sort
    if size is None:
        size = VegetableSizeOptions.M
    if unit is None:
        raise RequiredFieldMissing(
            "An order line without an offer needs a unit.", field="unit"
        )
    return unit, size, sort


class OrderContentService:
    """Service for creating, updating, and deleting order contents."""

    # ──────────────────────────────────────────────
    # Private helpers
    # ──────────────────────────────────────────────

    @staticmethod
    def _crate_count(amount: Decimal, pu_divisor: Decimal | int) -> int:
        """Whole crates needed to hold ``amount`` at ``pu_divisor`` per crate.

        Rounds UP: a partial crate still needs a physical crate (and is billed
        as a returnable-deposit unit). ``CrateOrderContent.amount`` is an
        IntegerField, so a bare ``amount / pu_divisor`` assignment would rely on
        implicit ``int()`` truncation, silently dropping the partial crate
        (2.1 → 2). Inputs are already ``Decimal`` (model fields) so there
        is no float drift.
        """
        return math.ceil(Decimal(amount) / Decimal(pu_divisor))

    @staticmethod
    def _refuse_offer_change(
        order_content: OrderContent, sent_offer: Offer | None
    ) -> None:
        """The office grid sends the line's own offer with every save; another
        one would leave both offers' stock wrong, so it is refused."""
        if (sent_offer.pk if sent_offer else None) != order_content.offer_id:
            raise OrderContentOfferChangeRefused(
                "An order line's offer can't be changed; delete the line and "
                "add it again with the other offer.",
                details={"order_content_id": str(order_content.pk)},
            )

    # ──────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────

    @staticmethod
    def get_offers_and_order_content(
        reseller,
        year: int,
        delivery_week: int,
        day_number: int,
    ) -> dict[str, Any]:
        """Return merged list of order contents and unused offers for a reseller/week/day_number."""
        offers = (
            Offer.objects.filter(
                year=year,
                delivery_week=delivery_week,
                offer_group__reseller=reseller,
                is_finalized=True,
            )
            .select_related("share_article")
            .order_by("share_article__name")
        )

        order_contents = OrderContent.objects.filter(
            order__reseller=reseller,
            order__year=year,
            order__delivery_week=delivery_week,
            order__day_number=day_number,
        ).select_related(
            "offer",
            "offer__share_article",
            "share_article",
            "order",
            "order__delivery_note",
        )

        # Look up the Order for this period directly — it exists independently
        # of OrderContent rows (a CRATES-ONLY order has zero of them), so its
        # identity is surfaced at the top level below rather than only per row.
        order = (
            Order.objects.filter(
                reseller=reseller,
                year=year,
                delivery_week=delivery_week,
                day_number=day_number,
            )
            .select_related("delivery_note")
            .first()
        )

        # Look up OrdersDeliveryDay defaults for comparison in frontend
        orders_delivery_day = OrdersDeliveryDay.objects.filter(
            day_number=day_number
        ).first()
        orders_delivery_day_defaults = {
            "default_harvesting_day": (
                orders_delivery_day.default_harvesting_day
                if orders_delivery_day
                else None
            ),
            "default_packing_day": (
                orders_delivery_day.default_packing_day if orders_delivery_day else None
            ),
            "default_washing_day": (
                orders_delivery_day.default_washing_day if orders_delivery_day else None
            ),
            "default_cleaning_day": (
                orders_delivery_day.default_cleaning_day
                if orders_delivery_day
                else None
            ),
            "default_last_possible_ordering_day": (
                orders_delivery_day.default_last_possible_ordering_day
                if orders_delivery_day
                else None
            ),
            "default_last_possible_ordering_time": (
                orders_delivery_day.default_last_possible_ordering_time.isoformat()
                if orders_delivery_day
                and orders_delivery_day.default_last_possible_ordering_time
                else None
            ),
        }

        used_offer_ids = set(order_contents.values_list("offer_id", flat=True))
        unused_offers = offers.exclude(id__in=used_offer_ids)

        # Batch-fetch invoice data for all delivery notes to avoid N+1
        delivery_note_ids = [
            order_content.order.delivery_note.id
            for order_content in order_contents
            if getattr(order_content.order, "delivery_note", None)
        ]
        # Include the order's own delivery note so a crates-only order (no
        # order_contents to harvest it from) still resolves its invoice below.
        if order is not None and getattr(order, "delivery_note", None):
            delivery_note_ids.append(order.delivery_note.id)
        invoice_by_delivery_note = current_invoices_by_delivery_note(delivery_note_ids)

        result: list[dict[str, Any]] = []

        for order_content in order_contents:
            delivery_note = getattr(order_content.order, "delivery_note", None)

            invoice = (
                invoice_by_delivery_note.get(delivery_note.id)
                if delivery_note
                else None
            )

            item = serialize_order_content(order_content)
            # Augment with delivery note & invoice fields
            item.update(
                {
                    "delivery_note_id": delivery_note.id if delivery_note else None,
                    "delivery_note_number": (
                        delivery_note.display_number if delivery_note else None
                    ),
                    "delivery_note_prefix": (
                        delivery_note.prefix if delivery_note else None
                    ),
                    "delivery_note_is_finalized": (
                        delivery_note.is_finalized if delivery_note else False
                    ),
                    **invoice_identity_dict(invoice),
                }
            )
            result.append(item)

        offers_without_order = list(unused_offers)
        # Every offer here is of the requested week, so one read gives the rate
        # of each article on its Monday, the week its prices were set for.
        pricing_by_article = (
            article_pricing_on_date(
                (offer.share_article_id for offer in offers_without_order),
                Week(
                    offers_without_order[0].year, offers_without_order[0].delivery_week
                ).monday(),
            )
            if offers_without_order
            else {}
        )
        for offer in offers_without_order:
            pricing = pricing_by_article.get(offer.share_article_id)
            result.append(
                serialize_unused_offer(offer, pricing.tax_rate if pricing else None)
            )

        order_block = None
        if order is not None:
            order_delivery_note = getattr(order, "delivery_note", None)
            order_invoice = (
                invoice_by_delivery_note.get(order_delivery_note.id)
                if order_delivery_note
                else None
            )
            order_block = serialize_order_metadata(order, order_invoice)

        return {
            "items": result,
            "order": order_block,
            "orders_delivery_day_defaults": orders_delivery_day_defaults,
        }

    @staticmethod
    @transaction.atomic
    def create_order_with_content_and_crates(
        reseller,
        year: int,
        delivery_week: int,
        day_number: int,
        offer: Offer | None = None,
        share_article=None,
        amount: Decimal | None = None,
        size: str | None = None,
        unit: str | None = None,
        price_per_unit: Decimal | None = None,
        rabatt: int | None = None,
        sort: str | None = None,
        **kwargs,
    ) -> dict[str, Any]:
        unit, size, sort = _new_line_item_fields(offer, unit, size, sort)

        # ``OrderContent.amount`` is ``null=True``, so the ModelSerializer marks
        # it ``required=False, allow_null=True`` and a create body may omit it.
        # Normalise to zero here — NULL is not a state the rest of the system can
        # actually carry, in three separate places:
        #
        #   1. ``serialize_order_content`` divides by ``amount_per_pu_or_one``
        #      to build ``ordered_amount``. It runs once per row on the LIST
        #      path, so a single NULL row 500s the whole orders grid for that
        #      reseller/week/day — not just the row that created it.
        #   2. The line copies forward to ``DeliveryNoteContent.amount``
        #      (nullable) and then to ``InvoiceResellerContent.amount``, which is
        #      NOT NULL — so a NULL surfaces much later as an IntegrityError when
        #      the reseller is invoiced.
        #   3. ``serializers_mixin._differs`` returns False whenever the snapshot
        #      is None, so ``amount_differs`` on the delivery-note/invoice line
        #      would be permanently False and ``original_amount`` null — silently
        #      disabling a GoBD audit surface rather than crashing.
        #
        # Zero is also what the UPDATE path persists for a None
        # (``update_order_content_and_crates``), and update delegates here when
        # the row is absent, so create and update agree.
        #
        # NB the arithmetic below sits behind ``if offer:``, so without this a
        # share_article line (no offer) would store NULL and only fail later,
        # at list/invoice time.
        if amount is None:
            amount = Decimal("0")

        pu_divisor = amount_per_pu_or_one(offer)

        # Lock the offer row to prevent race conditions on availability
        if offer:
            offer = Offer.objects.select_for_update().get(pk=offer.pk)

        if offer and not offer.check_availability(amount / pu_divisor):
            # ``offer.amount`` is the live remaining stock in VPE (already
            # net of every reseller's orders). Report both figures in VPE so
            # the ceiling and the request are comparable on the client.
            requested_pu = amount / pu_divisor
            raise NotEnoughStock(
                f"Not enough stock available. Available: {offer.amount}, "
                f"Requested: {requested_pu}",
                code="order_content.insufficient_stock",
                details={
                    "offer_id": str(offer.id),
                    "available": float(offer.amount),
                    "requested": float(requested_pu),
                },
            )

        order, created = Order.objects.get_or_create(
            reseller=reseller,
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            defaults={"created_by": kwargs.pop("created_by", None)},
        )

        # Locked after the offer, as in every line write (``order_content_locks``),
        # so the line can't go into an order being finalized.
        order = Order.objects.select_for_update().get(pk=order.pk)
        apply_order_days(order, created=created, day_number=day_number, sent=kwargs)

        # tax_rate is NOT NULL on OrderableItem — resolve from the canonical
        # chain (offer/share_article pricing → tenant default → hardcoded)
        # when the caller didn't pass an explicit value.
        tax_rate = kwargs.get("tax_rate")
        if tax_rate is None:
            tax_rate = resolve_article_tax_rate(
                SimpleNamespace(offer=offer, share_article=share_article),
                date_from_order(order),
                default=get_default_tax_rate_articles(),
            )

        order_content = OrderContent.objects.create(
            order=order,
            offer=offer,
            share_article=share_article,
            amount=amount,
            size=size,
            unit=unit,
            price_per_unit=price_per_unit,
            rabatt=rabatt,
            sort=sort,
            description=kwargs.get("description"),
            note=kwargs.get("note"),
            tax_rate=tax_rate,
            washing=kwargs.get("washing", offer.washing if offer else False),
            cleaning=kwargs.get("cleaning", offer.cleaning if offer else False),
            comes_from_long_term_storage=kwargs.get(
                "comes_from_long_term_storage",
                offer.comes_from_long_term_storage if offer else False,
            ),
        )

        if offer is not None:
            crate_type = offer.used_crate
            if crate_type is not None:
                pricing_date = date_from_order(order)
                pricing = crate_type.get_pricing_on_date(pricing_date)
                CrateOrderContent.objects.filter(order_content=order_content).delete()
                # Only spawn a crate row for a non-zero line — mirrors the
                # update path's `if new_amount > 0` guard so create + update leave
                # identical crate artefacts (a zero-amount line gets no dead
                # amount-0 crate row + no stray empty VAT bucket downstream).
                # Also skip entirely when the tenant keeps crates OFF documents
                # (the wipe above still runs, so flipping the setting off cleans
                # up as lines are re-saved).
                if amount > 0 and crates_should_be_on_documents():
                    # Same canonical chain as above:
                    # crate pricing → tenant default → hardcoded constant.
                    crate_tax_rate = resolve_crate_tax_rate(
                        crate_type,
                        pricing_date,
                        default=get_default_tax_rate_crates(),
                    )
                    CrateOrderContent.objects.create(
                        order_content=order_content,
                        crate_type=crate_type,
                        amount=OrderContentService._crate_count(amount, pu_divisor),
                        price_per_unit=pricing.price if pricing else None,
                        tax_rate=crate_tax_rate,
                    )
            offer.update_available_amount(amount / pu_divisor)

        # Single canonical entry point — mirrors the ShareContent side
        # (``recompute_shares``). Composes wipe + rebuild via the
        # low-level ``create_all_theoretical_objects`` + ``create_movements``
        # primitives. Deferred import to avoid a circular dependency
        # (recompute → order_content_service).
        from .recompute import recompute_order_contents

        recompute_order_contents([order_content.id])

        return serialize_order_content(order_content)

    @staticmethod
    @transaction.atomic
    def update_order_content(
        order_content_id: str,
        amount: Decimal | None | _AmountNotSent,
        **kwargs,
    ) -> dict[str, Any]:
        """Update order content and adjust offer availability.
        If the ID is actually an offer (unused-offer stub), create a new order content.

        ``amount=AMOUNT_NOT_SENT`` leaves the stored amount, the offer stock and
        the crate row untouched; ``None`` means zero. Only the
        ``_UPDATABLE_ORDER_CONTENT_FIELDS`` in ``kwargs`` are applied. The
        line and its offer are read under their locks (``lock_order_content``),
        so the stock moves by the difference to the amount actually stored.
        """
        try:
            order_content = lock_order_content(order_content_id)
        except OrderContent.DoesNotExist:
            # The ID may be an offer ID from an unused-offer stub — create instead
            try:
                offer = Offer.objects.get(id=order_content_id)
                kwargs.pop("offer", None)
                return OrderContentService.create_order_with_content_and_crates(
                    offer=offer,
                    amount=None if isinstance(amount, _AmountNotSent) else amount,
                    **kwargs,
                )
            except Offer.DoesNotExist as exc:
                raise OrderContentNotFound(
                    f"Order content {order_content_id} not found",
                    details={"order_content_id": order_content_id},
                ) from exc

        if order_content.is_finalized:
            raise FinalizedError(
                "Cannot update finalized order content",
                code="order_content.finalized",
            )
        OrderContentService._refuse_offer_change(
            order_content, kwargs.pop("offer", order_content.offer)
        )

        # ``None`` when the body carried no amount: the offer stock and the crate
        # row are then left alone rather than re-balanced to a zeroed line.
        new_amount = (
            None
            if isinstance(amount, _AmountNotSent)
            else (amount if amount is not None else Decimal("0"))
        )

        offer = order_content.offer

        if offer is not None and new_amount is not None:
            old_amount = order_content.amount or Decimal("0")
            amount_difference = new_amount - old_amount
            pu_divisor = amount_per_pu_or_one(offer)

            if amount_difference > 0 and not offer.check_availability(
                amount_difference / pu_divisor
            ):
                # ``available`` is the ceiling this row can be set to: the live
                # remaining stock (offer.amount, already net of all orders) PLUS
                # this order's own already-committed amount — those units are
                # this reseller's to keep, so only the *increase* needs new
                # stock. Both figures reported in VPE, like ``requested``.
                max_orderable_pu = offer.amount + old_amount / pu_divisor
                requested_pu = new_amount / pu_divisor
                raise NotEnoughStock(
                    f"Not enough stock available. Available: {max_orderable_pu}, "
                    f"Requested: {requested_pu}",
                    code="order_content.insufficient_stock",
                    details={
                        "offer_id": str(offer.id),
                        "available": float(max_orderable_pu),
                        "requested": float(requested_pu),
                    },
                )

            offer.amount -= amount_difference / pu_divisor
            offer.save(update_fields=["amount"])

            crate_type = offer.used_crate
            if crate_type is not None:
                pricing_date = date_from_order(order_content.order)
                pricing = crate_type.get_pricing_on_date(pricing_date)
                CrateOrderContent.objects.filter(order_content=order_content).delete()
                # Skip when the tenant keeps crates OFF documents (the wipe still
                # runs, mirroring the create path's gate).
                if new_amount > 0 and crates_should_be_on_documents():
                    # Mirror the create path: `tax_rate` is NOT NULL on the
                    # CrateOrderContent table, so resolve it via the same
                    # crate pricing → tenant default → hardcoded constant
                    # chain used in create_order_with_content_and_crates.
                    crate_tax_rate = resolve_crate_tax_rate(
                        crate_type,
                        pricing_date,
                        default=get_default_tax_rate_crates(),
                    )
                    CrateOrderContent.objects.create(
                        order_content=order_content,
                        crate_type=crate_type,
                        amount=OrderContentService._crate_count(new_amount, pu_divisor),
                        price_per_unit=pricing.price if pricing else None,
                        tax_rate=crate_tax_rate,
                    )

        old_note = order_content.note
        if new_amount is not None:
            order_content.amount = new_amount
        for key, value in kwargs.items():
            if key in _UPDATABLE_ORDER_CONTENT_FIELDS:
                setattr(order_content, key, value)
        order_content.save()
        OrderContentService._carry_note_to_planned_rows(order_content, old_note)

        # Same canonical entry as the create path. The helper wipes the
        # existing theoreticals + ORDERCONTENT movements before
        # rebuilding.
        from .recompute import recompute_order_contents

        recompute_order_contents([order_content.id])

        return serialize_order_content(order_content)

    @staticmethod
    def _carry_note_to_planned_rows(
        order_content: OrderContent, old_note: str | None
    ) -> None:
        """Give the line's planned rows its new note where they carry the old
        one. A past day's rows aren't rebuilt: with the old text, a save of the
        day's list would store a copy that no longer leads back to the line."""
        if order_content.note == old_note:
            return
        # The lists save an empty note as "", the order line has none as NULL.
        carries_the_old = (
            Q(note=old_note) if old_note else Q(note__isnull=True) | Q(note="")
        )
        for model in (
            TheoreticalHarvest,
            TheoreticalWashAmount,
            TheoreticalCleanAmount,
        ):
            model.objects.filter(carries_the_old, order_content=order_content).update(
                note=order_content.note
            )

    @staticmethod
    @transaction.atomic
    def delete_order_content(order_content_id: str) -> dict[str, bool]:
        """Delete order content, restore offer availability, and delete order if
        empty. The stock restored is the amount stored under the line's lock
        (``lock_order_content``)."""
        try:
            order_content = lock_order_content(order_content_id)
        except OrderContent.DoesNotExist as exc:
            raise OrderContentNotFound(
                "Order content not found",
                details={"order_content_id": order_content_id},
            ) from exc

        # Capture movements before cascade-delete so we can fix future
        # inventories. BOTH halves: the ORDERCONTENT rows AND the theoretical
        # HARVEST/PURCHASE/WASH/CLEAN movements (order_content=NULL, linked via
        # their Theoretical* parent). Deleting the content cascade-kills the
        # theoretical rows from today on + their movements, so a dimension whose
        # theoreticals vanish would otherwise keep a stale actual correction
        # (entity total ≠ counted) — mirror recompute_for_order_contents and
        # re-derive below.
        from .theoretical_objects import recalculate_actual_corrections

        affected_movements = list(
            MovementShareArticle.objects.for_order_contents(order_content)
        )

        offer = order_content.offer

        if offer:
            # ``Offer.amount`` is in PU. The create/update paths debit it by
            # ``amount / pu_divisor``; restore must use the SAME unit, else
            # stock drifts upward by ``amount_per_pu`` on every delete.
            pu_divisor = amount_per_pu_or_one(offer)
            offer.amount += (order_content.amount or Decimal("0")) / pu_divisor
            offer.save(update_fields=["amount"])

        order_pk = order_content.order_id
        order_content.delete()

        # Re-derive the actual harvest/purchase corrections for the now-removed
        # theoretical dimensions (their theoretical_sum just dropped), then
        # cascade future inventories for all affected entities once: the
        # theoretical_sum locks come before the current_balance ones, as in
        # every other path.
        if affected_movements:
            deferred_movements = list(affected_movements)
            recalculate_actual_corrections(
                affected_movements, collect_movements=deferred_movements
            )
            SnapshotService.cascade_for_movements(deferred_movements)

        # ``OrderContent.delete()`` (model-level) already auto-deletes the
        # order when it was the last child — see TestEmptyParentAutoCleanup.
        # Don't touch the line's cached ``order``; just check whether the
        # row is still in the DB.
        if not Order.objects.filter(pk=order_pk).exists():
            return {"order_deleted": True}

        # Defensive: if the model didn't auto-delete (e.g. a CrateOrderContent
        # remains), do nothing — the next deletion will trigger the cascade.
        return {"order_deleted": False}

    @transaction.atomic
    def recompute_for_order_contents(
        self, order_contents: list[OrderContent] | Any
    ) -> list[Any]:
        """Wipe + rebuild theoreticals and ORDERCONTENT movements for the
        given OrderContents.

        Idempotent — safe to call any time the inputs change. Locks the
        OrderContent rows for the duration of the transaction to prevent
        concurrent rebuilds from racing.

        Returns the list of touched OrderContent ids.
        """
        order_content_ids = [
            order_content.id if hasattr(order_content, "id") else order_content
            for order_content in order_contents
        ]
        if not order_content_ids:
            return []

        # Serialize concurrent recomputes for the same OrderContent. Lock in
        # deterministic (id) order so overlapping recomputes serialise without
        # AB/BA-deadlocking (OrderContent declares no Meta.ordering).
        list(
            OrderContent.objects.select_for_update()
            .filter(id__in=order_content_ids)
            .order_by("id")
        )

        loaded_order_contents = list(
            OrderContent.objects.filter(id__in=order_content_ids).select_related(
                "order",
                "share_article",
                "offer",
            )
        )
        if not loaded_order_contents:
            return []

        # Capture the OLD movements BEFORE the wipe so the rebuild can
        # re-cascade every storage an amount-down / stock-driven relocation /
        # packing-day shift strands. BOTH halves are captured: the ORDERCONTENT
        # rows AND the theoretical HARVEST/PURCHASE/WASH/CLEAN movements — the
        # latter carry order_content=NULL (their source FK is ``theoretical_*``),
        # so they are reached via their Theoretical* parent's order_content link.
        # The rebuild's own cascades only cover the NEW storages.
        from .past_days import not_yet_past
        from .theoretical_objects import recalculate_actual_corrections

        old_movements = list(
            MovementShareArticle.objects.for_order_contents(loaded_order_contents)
        )

        # A harvest, washing or cleaning amount of a day before today stays as
        # it was.
        for model in (
            TheoreticalHarvest,
            TheoreticalWashAmount,
            TheoreticalCleanAmount,
        ):
            not_yet_past(
                model.objects.filter(order_content__in=loaded_order_contents)
            ).delete()
        TheoreticalPurchase.objects.filter(
            order_content__in=loaded_order_contents
        ).delete()

        MovementShareArticle.objects.filter(
            order_content__in=loaded_order_contents,
            movement_type="ORDERCONTENT",
        ).delete()

        # Single-pass cascade (mirrors ShareContentService.recompute_for_shares):
        # collect every movement the rebuild touches and cascade ONCE at the
        # end, so the per-entity ``current_balance:*`` advisory locks are
        # acquired in one canonically-sorted pass instead of three separate
        # passes (theoretical → new → old) whose concatenation could AB/BA-
        # deadlock against a concurrent overlapping acquirer.
        deferred_movements: list[MovementShareArticle] = []
        OrderContentService.create_all_theoretical_objects(
            loaded_order_contents, collect_movements=deferred_movements
        )
        if old_movements:
            deferred_movements.extend(old_movements)
            # Re-derive actual harvest/purchase corrections for the OLD theoretical
            # dimensions too, before the ORDERCONTENT movements are allocated from
            # the ledger: create_theoretical_objects only recalcs the NEW ones'
            # dimensions, so a dimension whose theoreticals dropped to zero or
            # relocated would keep a stale correction (entity total ≠ counted).
            # (ORDERCONTENT keys match no actual correction: harmless no-ops.)
            recalculate_actual_corrections(
                old_movements, collect_movements=deferred_movements
            )

        OrderContentService.create_movements(
            loaded_order_contents, collect_movements=deferred_movements
        )

        if deferred_movements:
            SnapshotService.cascade_for_movements(deferred_movements)

        return [order_content.id for order_content in loaded_order_contents]

    @staticmethod
    @transaction.atomic
    def create_all_theoretical_objects(
        order_contents: list[OrderContent],
        *,
        collect_movements: list[MovementShareArticle] | None = None,
    ) -> dict[str, list]:
        """Create all theoretical objects in a single optimized operation.

        ``collect_movements`` defers the snapshot cascade to the caller —
        see ``theoretical_objects.create_theoretical_objects``.
        """
        from .theoretical_objects import (
            TheoreticalSourceData,
            build_theoretical_objects_from_rows,
        )

        # Ensure related objects are prefetched to avoid N+1
        order_content_ids = [order_content.id for order_content in order_contents]
        if order_content_ids:
            order_contents = list(
                OrderContent.objects.filter(id__in=order_content_ids).select_related(
                    "order", "offer", "offer__share_article", "share_article"
                )
            )

        # Batch the Forecast lookup into one query for all order contents. Index
        # by the (year, week, share_article, size) tuple, keeping the lowest-pk
        # row per tuple. ``unit`` is deliberately not part of the match, unlike
        # in the share-content planning: any forecast of the article that week
        # means it is harvested, so an order in bunches hangs off a forecast in
        # kg too (and goes with it, as the theoretical harvest cascades).
        # ``size`` is only a dict key here, so NULL sizes match cleanly (no
        # ``size__in`` NULL drop).
        forecast_article_ids: set = set()
        forecast_years: set = set()
        forecast_weeks: set = set()
        for order_content in order_contents:
            share_article = order_content.resolve_share_article()
            if not share_article:
                continue
            forecast_article_ids.add(share_article.id)
            forecast_years.add(order_content.order.year)
            forecast_weeks.add(order_content.order.delivery_week)

        forecast_by_key: dict = {}
        if forecast_article_ids:
            for forecast in Forecast.objects.filter(
                share_article_id__in=forecast_article_ids,
                year__in=forecast_years,
                delivery_week__in=forecast_weeks,
            ).order_by("pk"):
                forecast_by_key.setdefault(
                    (
                        forecast.year,
                        forecast.delivery_week,
                        forecast.share_article_id,
                        forecast.size,
                    ),
                    forecast,
                )

        def build_source(order_content, short_term, long_term):
            share_article = order_content.resolve_share_article()
            if not share_article:
                return None

            existing_forecast = forecast_by_key.get(
                (
                    order_content.order.year,
                    order_content.order.delivery_week,
                    share_article.id,
                    order_content.size,
                )
            )

            delivery_day = order_content.order.day_number
            harvesting_day = (
                order_content.order.harvesting_day
                if order_content.order.harvesting_day is not None
                else delivery_day
            )
            washing_day = (
                order_content.order.washing_day
                if order_content.order.washing_day is not None
                else harvesting_day
            )
            cleaning_day = (
                order_content.order.cleaning_day
                if order_content.order.cleaning_day is not None
                else washing_day
            )

            from_long_term = Storage.comes_from_long_term(order_content)
            storage = Storage.select_harvest(
                short_term=short_term,
                long_term=long_term,
                comes_from_long_term=from_long_term,
            )

            return TheoreticalSourceData(
                year=order_content.order.year,
                delivery_week=order_content.order.delivery_week,
                delivery_day=delivery_day,
                harvesting_day=harvesting_day,
                washing_day=washing_day,
                cleaning_day=cleaning_day,
                share_article=share_article,
                amount=order_content.amount,
                unit=order_content.unit,
                size=order_content.size,
                note=order_content.note,
                washing=order_content.washing,
                cleaning=order_content.cleaning,
                forecast=existing_forecast,
                is_purchased=share_article.is_purchased,
                order_content=order_content,
                storage=storage,
                comes_from_long_term_storage=from_long_term,
            )

        return build_theoretical_objects_from_rows(
            order_contents, build_source, collect_movements=collect_movements
        )

    @staticmethod
    @transaction.atomic
    def create_movements(
        order_contents: list[OrderContent],
        *,
        collect_movements: list[MovementShareArticle] | None = None,
    ) -> list[MovementShareArticle]:
        """Create MovementShareArticle objects for order contents with storage allocation.

        ``collect_movements`` defers the snapshot cascade to the caller —
        see ``movements.create_movements``.
        """
        from .movements import MovementSourceData, create_movements

        sources: list[MovementSourceData] = []

        for order_content in order_contents:
            share_article = order_content.resolve_share_article()
            if not share_article:
                continue
            if order_content.amount is None or order_content.amount == 0:
                continue

            packing_day = (
                order_content.order.packing_day
                if order_content.order.packing_day is not None
                else order_content.order.day_number
            )

            sources.append(
                MovementSourceData(
                    year=order_content.order.year,
                    delivery_week=order_content.order.delivery_week,
                    delivery_day=order_content.order.day_number,
                    packing_day=packing_day,
                    share_article=share_article,
                    unit=order_content.unit,
                    size=order_content.size,
                    amount=abs(Decimal(str(order_content.amount))),
                    movement_type="ORDERCONTENT",
                    order_content=order_content,
                )
            )

        return create_movements(sources, collect_movements=collect_movements)
