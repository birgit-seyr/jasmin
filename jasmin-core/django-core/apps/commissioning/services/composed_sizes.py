"""Composed sizes (``variation_type="virtual"``) and the sizes they are packed as.

A composed size is planned as the sizes it consists of, one level deep and
along their succession chains (``VirtualComponents``): every row of a
component's share type and size stands for it in the weeks that row runs. Were
such a row composed itself, its part of the first size would be counted
nowhere. So a composed row and a composed row on one of its components' chains
never run in the same week, whichever of the two is saved last.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from django.db.models import Q
from django.utils import timezone

from ..errors import ShareTypeVariationPartOfComposedSize, VirtualComponentComposed
from ..models import ShareTypeVariation, VirtualVariationComponent
from ..utils.iso_week_utils import iso_year_week
from ..utils.share_type_variation_amounts import VirtualComponents
from ..utils.sort_order import size_rank

_COMPOSED = ShareTypeVariation.VariationType.VIRTUAL


def _run_together(one: ShareTypeVariation, other: ShareTypeVariation) -> bool:
    return (one.valid_until is None or one.valid_until >= other.valid_from) and (
        other.valid_until is None or other.valid_until >= one.valid_from
    )


def composed_sizes_holding(
    variations: Iterable[ShareTypeVariation],
) -> dict[str, list[ShareTypeVariation]]:
    """For each of ``variations``, the composed sizes with a component on its
    chain that run while it does, in one query."""
    variations = list(variations)
    by_chain: dict[tuple[str, str], list[ShareTypeVariation]] = defaultdict(list)
    for component in (
        VirtualVariationComponent.objects.filter(
            physical_variation__share_type_id__in={
                variation.share_type_id for variation in variations
            }
        )
        .select_related("virtual_variation", "physical_variation")
        .order_by("virtual_variation__valid_from", "virtual_variation_id")
    ):
        part = component.physical_variation
        by_chain[(part.share_type_id, part.size)].append(component.virtual_variation)
    return {
        variation.pk: [
            composed
            for composed in by_chain.get((variation.share_type_id, variation.size), ())
            if _run_together(composed, variation)
        ]
        for variation in variations
    }


def refuse_composed_component(component: VirtualVariationComponent) -> None:
    """A component's chain holds no composed row while the composed size runs."""
    part = component.physical_variation
    composed_rows = ShareTypeVariation.objects.filter(
        variation_type=_COMPOSED, share_type_id=part.share_type_id, size=part.size
    )
    if any(_run_together(row, component.virtual_variation) for row in composed_rows):
        raise VirtualComponentComposed(component=part.size_label)


def refuse_nested_composition(variation: ShareTypeVariation) -> None:
    """A size is composed of others or part of one, never both. Judged where a
    row becomes composed, moves to another chain or, composed, runs longer, so
    other edits keep working on stored rows that already break the rule."""
    if variation.valid_from is None:
        return
    composed = variation.variation_type == _COMPOSED
    stored = (
        None
        if variation._state.adding
        else ShareTypeVariation.objects.filter(pk=variation.pk).first()
    )
    if stored is not None:
        same_chain = (stored.share_type_id, stored.size) == (
            variation.share_type_id,
            variation.size,
        )
        already_composed = stored.variation_type == _COMPOSED
        if same_chain and (
            not composed or (already_composed and not _runs_longer(variation, stored))
        ):
            return

    if composed:
        holding = composed_sizes_holding([variation])[variation.pk]
        if holding:
            labels = dict.fromkeys(row.size_label for row in holding)
            raise ShareTypeVariationPartOfComposedSize(composed_sizes=", ".join(labels))
    if stored is None:
        return
    for component in VirtualVariationComponent.objects.filter(
        Q(virtual_variation=variation.pk) | Q(physical_variation=variation.pk)
    ).select_related("virtual_variation", "physical_variation"):
        # The row as it is about to be saved, not as it is stored.
        if component.virtual_variation_id == variation.pk:
            component.virtual_variation = variation
        else:
            component.physical_variation = variation
        refuse_composed_component(component)


def _runs_longer(variation: ShareTypeVariation, stored: ShareTypeVariation) -> bool:
    return variation.valid_from < stored.valid_from or (
        stored.valid_until is not None
        and (
            variation.valid_until is None or variation.valid_until > stored.valid_until
        )
    )


def components_of(
    variations: Iterable[ShareTypeVariation],
) -> dict[str, list[dict[str, Any]]]:
    """What each composed size among ``variations`` is packed as today, or on
    the nearest day it runs: ``size``, ``size_name`` and ``quantity`` of each
    component's running row, in the order of the sizes."""
    composed = [row for row in variations if row.variation_type == _COMPOSED]
    if not composed:
        return {}
    components = VirtualComponents.of(row.pk for row in composed)
    today = timezone.localdate()
    shown: dict[str, list[dict[str, Any]]] = {}
    for row in composed:
        day = max(row.valid_from, min(today, row.valid_until or today))
        parts = components.in_week(row.pk, *iso_year_week(day))
        parts.sort(
            key=lambda part: (
                part[0].sort_order,
                size_rank(part[0].size),
                part[0].pk,
            )
        )
        shown[row.pk] = [
            {"size": part.size, "size_name": part.size_name, "quantity": quantity}
            for part, quantity in parts
        ]
    return shown
