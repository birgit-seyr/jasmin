"""The windows of share types and their variations and what lies in them: a
share type's variations, and a variation's subscriptions, delivery pauses,
imported weekly demand and gross prices.

Each side is judged only when it moves outward on the child or inward on the
variation, so a save that leaves the windows as they were keeps working on
stored rows that already break them.
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q, QuerySet

from apps.shared.iso_week_filters import iso_week_bound

from ..errors import (
    DeliveryExceptionOutsideVariation,
    ShareTypeStartMoveStrandsVariation,
    ShareTypeVariationChangeStrandsImportedDemand,
    ShareTypeVariationGrossPriceOutsideVariation,
    ShareTypeVariationShorteningStrandsSubscriptions,
    ShareTypeVariationStartMoveStrandsSubscriptions,
)
from ..utils.iso_week_utils import iso_year_week
from .imported_demand_release import release_imported_demand_after
from .recompute import recompute_chains_with_virtual_demand

if TYPE_CHECKING:
    from ..models import ShareType, ShareTypeVariation, ShareTypeVariationGrossPrice


def sides_outside_variation(
    variation: ShareTypeVariation,
    valid_from: datetime.date,
    valid_until: datetime.date | None,
    *,
    open_end_within: bool = False,
) -> set[str]:
    """The sides of ``valid_from``–``valid_until`` lying outside ``variation``:
    ``valid_from`` for a start before it or after its end, ``valid_until`` for
    an end after its end. An open end lies after a variation that ends, unless
    ``open_end_within``: a child that ends with its variation."""
    until = variation.valid_until
    outside = set()
    if valid_from < variation.valid_from or (until is not None and valid_from > until):
        outside.add("valid_from")
    if until is not None and (
        valid_until > until if valid_until is not None else not open_end_within
    ):
        outside.add("valid_until")
    return outside


def refuse_pause_outside_variation(
    variation: ShareTypeVariation,
    valid_from: datetime.date,
    valid_until: datetime.date,
) -> None:
    """A delivery pause lies within its variation; outside it, it pauses
    nothing."""
    outside = sides_outside_variation(variation, valid_from, valid_until)
    if outside:
        raise DeliveryExceptionOutsideVariation(
            "The pause lies outside its share type variation.",
            field="valid_from" if "valid_from" in outside else "valid_until",
        )


def refuse_price_outside_variation(price: ShareTypeVariationGrossPrice) -> None:
    """A gross price starts within its variation, and once the variation ends
    it ends no later; an open price ends with the variation, so a successor
    price can still close it. Judged on a new price, another variation, a moved
    start and a later end."""
    from ..models import ShareTypeVariationGrossPrice

    if price.valid_from is None or price.share_type_variation_id is None:
        return
    stored = (
        None
        if price._state.adding
        else ShareTypeVariationGrossPrice.objects.filter(pk=price.pk)
        .values("share_type_variation_id", "valid_from", "valid_until")
        .first()
    )
    if stored is None or (
        price.share_type_variation_id != stored["share_type_variation_id"]
    ):
        start_moved = ends_later = True
    else:
        start_moved = price.valid_from != stored["valid_from"]
        ends_later = price.valid_until is not None and (
            stored["valid_until"] is None or price.valid_until > stored["valid_until"]
        )
    variation = price.share_type_variation
    outside = sides_outside_variation(
        variation, price.valid_from, price.valid_until, open_end_within=True
    )
    if start_moved and "valid_from" in outside:
        raise ShareTypeVariationGrossPriceOutsideVariation(
            f"The price starts ({price.valid_from}) outside its share type "
            f"variation ({variation.valid_from} – {variation.valid_until or 'open'}).",
            field="valid_from",
        )
    if ends_later and "valid_until" in outside:
        raise ShareTypeVariationGrossPriceOutsideVariation(
            f"The price ends ({price.valid_until}) after its share type "
            f"variation ({variation.valid_until}).",
            field="valid_until",
        )


def refuse_share_type_start_past_its_variations(share_type: ShareType) -> None:
    """A saved share type's start, moved later, stays on or before its
    variations' starts."""
    from ..models import ShareType

    if share_type._state.adding:
        return
    stored_from = (
        ShareType.objects.filter(pk=share_type.pk)
        .values_list("valid_from", flat=True)
        .first()
    )
    if stored_from is None or share_type.valid_from <= stored_from:
        return
    stranded_count = share_type.sharetypevariation_set.filter(
        valid_from__lt=share_type.valid_from
    ).count()
    if stranded_count:
        raise ShareTypeStartMoveStrandsVariation(
            share_type=str(share_type),
            new_valid_from=share_type.valid_from,
            stranded_count=stranded_count,
        )


@transaction.atomic
def end_sizes_with_share_type(
    share_type: ShareType, valid_until: datetime.date
) -> None:
    """End the sizes of ``share_type`` that would outlive ``valid_until`` on that
    day, for a host whose sync ends a share type before its sizes. A size that
    starts later can't end then: it stays as it is, and the share type's own
    save refuses the date."""
    outliving = share_type.sharetypevariation_set.filter(
        Q(valid_until__isnull=True) | Q(valid_until__gt=valid_until),
        valid_from__lte=valid_until,
    )
    ended = set()
    for variation in outliving:
        release_imported_demand_after(valid_until, share_type_variation_id=variation.pk)
        variation.valid_until = valid_until
        variation.save()
        ended.add(variation.pk)
    recompute_chains_with_virtual_demand(ended)


def refuse_stranding_children(variation: ShareTypeVariation) -> None:
    """A saved variation's window, narrowed by hand or by a successor closing
    it, still holds the subscriptions on it, a rejected one aside, and its
    uploaded weekly demand. Estimated demand is replaced by the next upload of
    its week, so it holds no variation back."""
    from ..models import ExternalShareDemand, ShareTypeVariation, Subscription

    if variation._state.adding:
        return
    stored = (
        ShareTypeVariation.objects.filter(pk=variation.pk)
        .values("valid_from", "valid_until")
        .first()
    )
    if stored is None:
        return
    subscriptions = Subscription.objects.filter(
        share_type_variation_id=variation.pk, admin_rejected_at__isnull=True
    )
    demand = ExternalShareDemand.objects.filter(
        share_type_variation_id=variation.pk, is_estimate=False
    )

    if variation.valid_until is not None and (
        stored["valid_until"] is None or variation.valid_until < stored["valid_until"]
    ):
        stranded_count = subscriptions.filter(
            Q(valid_until__isnull=True) | Q(valid_until__gt=variation.valid_until)
        ).count()
        if stranded_count:
            raise ShareTypeVariationShorteningStrandsSubscriptions(
                variation=str(variation),
                new_valid_until=variation.valid_until,
                stranded_count=stranded_count,
            )
        _refuse_stranded_demand(
            variation,
            demand,
            iso_week_bound(iso_year_week(variation.valid_until), "gt"),
        )

    if variation.valid_from > stored["valid_from"]:
        stranded_count = subscriptions.filter(
            valid_from__lt=variation.valid_from
        ).count()
        if stranded_count:
            raise ShareTypeVariationStartMoveStrandsSubscriptions(
                variation=str(variation),
                new_valid_from=variation.valid_from,
                stranded_count=stranded_count,
            )
        _refuse_stranded_demand(
            variation,
            demand,
            iso_week_bound(iso_year_week(variation.valid_from), "lt"),
        )


def _refuse_stranded_demand(
    variation: ShareTypeVariation, demand: QuerySet, outside: Q
) -> None:
    stranded_count = demand.filter(outside).count()
    if stranded_count:
        raise ShareTypeVariationChangeStrandsImportedDemand(
            variation=str(variation), stranded_count=stranded_count
        )
