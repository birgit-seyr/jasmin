"""Deleting a forecast, and settling the stock its planning leaves behind."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from ..models import Forecast, MovementShareArticle, ShareContent
from ..models.movements import share_content_movement_q
from .order_content_locks import lock_order_lines_of_forecast
from .recompute import recompute_order_contents
from .snapshot_service import SnapshotService
from .theoretical_objects import recalculate_actual_corrections


def delete_forecast(forecast: Forecast) -> None:
    """Delete ``forecast`` with the share contents and planned harvests it
    holds, and bring the stock and the order lines of its week up to date.

    The caller checks whether the week is read-only.
    """
    with transaction.atomic():
        order_content_ids = lock_order_lines_of_forecast(forecast)
        # The delete cascades to the forecast's share contents and to its
        # theoretical harvests from today on, and with them to their stock
        # movements, so these are read first: without them the stock would stay
        # too high. A theoretical harvest linked through ``forecast`` has no
        # share content, so the share contents alone don't reach its movements.
        share_contents = ShareContent.objects.filter(forecast=forecast)
        affected_movements = list(
            MovementShareArticle.objects.filter(
                share_content_movement_q(share_contents)
                | Q(theoretical_harvest__forecast=forecast)
            )
        )

        forecast.delete()

        # The theoretical_sum locks before the current_balance ones, as in every
        # other path, and one cascade over everything.
        deferred_movements = list(affected_movements)
        if affected_movements:
            recalculate_actual_corrections(
                affected_movements, collect_movements=deferred_movements
            )
        # An order line's harvest went with the forecast, unless another one of
        # the article, in another unit, still plans it.
        recompute_order_contents(
            order_content_ids, collect_movements=deferred_movements
        )
        if deferred_movements:
            SnapshotService.cascade_for_movements(deferred_movements)
