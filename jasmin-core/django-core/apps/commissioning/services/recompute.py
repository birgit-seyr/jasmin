from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from ..models import Share

logger = logging.getLogger(__name__)


def _expand_to_dependent_physical_shares(share_ids: set) -> set:
    """Expand a recompute set to include the PHYSICAL Shares fed by any VIRTUAL
    Share in it.

    A Share on a virtual variation has no ShareContent of its own; the demand a
    virtual delivery contributes is distributed onto the physical sizes its
    components pack as that week (``VirtualComponents``), so the ShareContent
    whose theoreticals/SHARECONTENT movements actually change lives on the
    PHYSICAL-variation Shares for the same (year, week, delivery_day). Recompute
    callers only pass the directly-edited share id (the virtual one), so without
    this expansion those dependent physical shares stay computed off the old
    virtual demand. No-op for tenants without virtual variations (one cheap
    indexed query that returns empty).
    """
    from django.db.models import Q

    from ..models import Share
    from ..utils.share_type_variation_amounts import VirtualComponents

    virtual_shares = list(
        Share.objects.filter(
            id__in=share_ids, share_type_variation__variation_type="virtual"
        ).values("share_type_variation_id", "year", "delivery_week", "delivery_day_id")
    )
    if not virtual_shares:
        return share_ids

    components = VirtualComponents.of(
        {s["share_type_variation_id"] for s in virtual_shares}
    )

    # Match the dependent physical Shares at the SAME (year, week, day) as each
    # virtual share, for the physical sizes its components pack as that week.
    match = Q()
    for s in virtual_shares:
        physical_ids = {
            physical.id
            for physical, _ in components.in_week(
                s["share_type_variation_id"], s["year"], s["delivery_week"]
            )
        }
        if not physical_ids:
            continue
        match |= Q(
            year=s["year"],
            delivery_week=s["delivery_week"],
            delivery_day_id=s["delivery_day_id"],
            share_type_variation_id__in=physical_ids,
        )
    if not match:
        return share_ids

    physical_share_ids = set(Share.objects.filter(match).values_list("id", flat=True))
    return share_ids | physical_share_ids


def recompute_shares(
    share_ids: Iterable[Any],
    *,
    collect_movements: list | None = None,
    replaced_movements: list | None = None,
) -> list[Any]:
    """Rebuild theoreticals + SHARECONTENT movements for the given Shares.

    Call this at the end of any service operation that:

    * created / updated / deleted a ``ShareContent``,
    * created / updated / deleted a ``ShareDelivery``,
    * updated a ``Forecast`` that any ``ShareContent`` is linked to.

    When a passed Share is on a VIRTUAL variation, the physical-variation Shares
    it feeds are recomputed too (see ``_expand_to_dependent_physical_shares``).

    Idempotent — calling it twice with the same ids just wastes a query.

    ``collect_movements``: for callers that run this INSIDE a transaction that
    also cascades other movements (e.g. a slot delete capturing old movements) —
    the recompute's own single union cascade is deferred into this list so the
    caller keeps the whole transaction at ONE sorted advisory-lock pass. See
    ``ShareContentService.recompute_for_shares``.

    ``replaced_movements``: see ``ShareContentService.recompute_for_shares``.

    Returns the touched ``ShareContent`` ids (from ``recompute_for_shares``) so
    callers can report what changed or invalidate caches.
    """
    ids = {share_id for share_id in share_ids if share_id is not None}
    if not ids:
        return []

    # Local imports to avoid an import cycle at app-load time.
    from .share_content_service import ShareContentService

    ids = _expand_to_dependent_physical_shares(ids)

    try:
        return ShareContentService().recompute_for_shares(
            ids,
            collect_movements=collect_movements,
            replaced_movements=replaced_movements,
        )
    except Exception:
        logger.exception(
            "Recompute of theoreticals/movements failed for shares=%s",
            sorted(str(s) for s in ids),
        )
        raise


def writable_chain_shares(variation_ids: Iterable[str]) -> QuerySet[Share]:
    """The shares, in the weeks not yet read-only, of ``variation_ids`` and of
    every physical size in their succession chains: a virtual size's demand
    lands on the member of a chain running in the week, so it moves between
    them when a component or a member's window changes. A virtual size is on no
    chain and counts with its own shares, whose demand moves to its components
    when it is composed and back when it is dissolved."""
    from apps.shared.iso_week_filters import iso_week_bound

    from ..models import Share
    from ..utils.read_only_week import first_writable_week
    from ..utils.share_type_variation_amounts import succession_chains

    ids = set(variation_ids)
    first_week = first_writable_week()
    return Share.objects.filter(
        iso_week_bound((first_week.year, first_week.week), "gte"),
        share_type_variation_id__in=[*succession_chains(ids), *ids],
    )


def recompute_chain_shares(variation_ids: Iterable[str]) -> None:
    """Rebuild the :func:`writable_chain_shares`. A read-only week's stock
    ledger keeps its figures."""
    ids = set(variation_ids)
    if ids:
        recompute_shares(list(writable_chain_shares(ids).values_list("id", flat=True)))


def recompute_chains_with_virtual_demand(physical_variation_ids: Iterable[str]) -> None:
    """:func:`recompute_chain_shares` where a virtual size has a component on
    one of the chains, for a size created, moved or deleted on it."""
    from ..models import VirtualVariationComponent
    from ..utils.share_type_variation_amounts import succession_chains

    chain_ids = list(succession_chains(set(physical_variation_ids)))
    if VirtualVariationComponent.objects.filter(
        physical_variation_id__in=chain_ids
    ).exists():
        recompute_chain_shares(chain_ids)


def recompute_order_contents(
    order_content_ids: Iterable[Any], *, collect_movements: list | None = None
) -> None:
    """Rebuild theoreticals + ORDERCONTENT movements for the given OrderContents.

    Call this at the end of any service operation that created / updated /
    deleted an ``OrderContent``, or a ``Forecast`` its harvest hangs off.
    Mirrors ``recompute_shares`` but for the reseller (Order) chain;
    ``collect_movements`` does the same as there.

    Wired into ``OrderContentService.create_order_with_content_and_crates``
    and ``update_order_content``; the delete path cascades inventories via
    ``SnapshotService`` instead. Covered by
    ``tests_services/test_order_content_signal_recompute.py``.
    """
    ids = {
        order_content_id
        for order_content_id in order_content_ids
        if order_content_id is not None
    }
    if not ids:
        return

    from ..models import OrderContent
    from .order_content_service import OrderContentService

    order_contents = list(OrderContent.objects.filter(id__in=ids))
    if not order_contents:
        return

    try:
        OrderContentService().recompute_for_order_contents(
            order_contents, collect_movements=collect_movements
        )
    except Exception:
        logger.exception(
            "Recompute of theoreticals/movements failed for order_contents=%s",
            sorted(str(o) for o in ids),
        )
        raise
