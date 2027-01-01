"""What the members collecting at one delivery station find in their shares.

The notice printed for a station: one entry per physical share type variation
somebody collects there on the delivery day, each with the amount one share of
it holds of every article. Planned contents are copied to every station the day
serves, whoever collects there, so the variations come from the station's
demand, not from its contents.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from ..models import ShareArticle, SharesDeliveryDay
from ..utils.packing_queries import packing_share_contents
from ..utils.share_type_variation_amounts import fold_virtual_ids_to_physical
from .packing_list_service import PackingListService
from .share_demand_service import ShareDemandService


def get_station_contents(
    *,
    year: int,
    delivery_week: int,
    day_number: int,
    delivery_station: str,
    is_past: bool,
) -> dict[str, Any]:
    """The shares collected at ``delivery_station`` with their contents.

    Shares come in the member-amounts order (base share types before
    additional ones, then by sort order and size); a share whose contents are
    all zero is left out, and so is a variation nobody collects there.
    """
    matrix = PackingListService.get_member_amounts_matrix(
        year=year,
        delivery_week=delivery_week,
        day_number=day_number,
        is_past=is_past,
        delivery_station=delivery_station,
    )
    collected = _collected_variation_ids(
        year=year,
        delivery_week=delivery_week,
        day_number=day_number,
        delivery_station=delivery_station,
    )
    content_details = _content_details_by_variation(
        year=year,
        delivery_week=delivery_week,
        day_number=day_number,
        delivery_station=delivery_station,
        is_past=is_past,
    )
    organic_status_by_article = dict(
        ShareArticle.objects.filter(
            id__in={row["share_article_id"] for row in matrix["rows"]}
        ).values_list("id", "organic_status")
    )

    shares: list[dict[str, Any]] = []
    for column in matrix["columns"]:
        variation_id = column["base_variation_id"]
        if variation_id not in collected:
            continue
        items = [
            _station_contents_item(
                row,
                row[column["key"]],
                content_details.get((variation_id, row["id"]), _ContentDetails()),
                organic_status_by_article[row["share_article_id"]],
            )
            for row in matrix["rows"]
            if row.get(column["key"])
        ]
        if not items:
            continue
        shares.append(
            {
                "variation_id": variation_id,
                "size": column["base_size"],
                "size_name": column["base_size_name"],
                "share_type_id": column["base_share_type_id"],
                "share_type_name": column["base_share_type_name"],
                "is_packed_bulk": column["base_is_packed_bulk"],
                "items": items,
            }
        )
    return {"shares": shares}


class _ContentDetails(NamedTuple):
    note: str = ""
    seller_name_for_member_pages: str = ""
    backup: dict[str, Any] | None = None


def _station_contents_item(
    row: dict[str, Any],
    amount: Any,
    details: _ContentDetails,
    organic_status: str,
) -> dict[str, Any]:
    """One article of a share: the member-amounts row with the share's own
    amount, note, seller and backup."""
    return {
        "id": row["id"],
        "share_article_id": row["share_article_id"],
        "share_article_name": row["share_article_name"],
        "amount": amount,
        "unit": row["unit"] or "",
        "size": row["size"] or "",
        "note": details.note,
        "seller_name_for_member_pages": details.seller_name_for_member_pages,
        "organic_status": organic_status,
        "backup": details.backup,
    }


def _collected_variation_ids(
    *, year: int, delivery_week: int, day_number: int, delivery_station: str
) -> set[str]:
    """The physical variations collected at the station on the delivery day.

    Read through the demand service, so a tenant that imports its weekly
    demand gets the same answer as one that derives it from subscriptions. A
    virtual variation has no contents of its own and counts as the physical
    sizes it packs as that week.
    """
    demanded = {
        row["variation_id"]
        for row in ShareDemandService.aggregated_rows(
            year=year,
            delivery_week=delivery_week,
            delivery_day_ids=SharesDeliveryDay.objects.filter(
                day_number=day_number
            ).values_list("id", flat=True),
            delivery_station_id=delivery_station,
        )
        if row["count"] > 0
    }
    return fold_virtual_ids_to_physical(demanded, year, delivery_week)


def _content_details_by_variation(
    *,
    year: int,
    delivery_week: int,
    day_number: int,
    delivery_station: str,
    is_past: bool,
) -> dict[tuple[str, str], _ContentDetails]:
    """Each share's own details of an article, keyed by its variation and the
    member-amounts row id (article, unit and size). The member-amounts matrix
    keeps one note per row, whichever variation's it read first, and neither
    seller nor backup."""
    contents = packing_share_contents(
        year,
        delivery_week,
        day_number,
        is_past=is_past,
        delivery_station=delivery_station,
    ).values(
        "share__share_type_variation_id",
        "share_article_id",
        "unit",
        "size",
        "note",
        "seller__name_for_member_pages",
        "backup_share_article__name",
        "backup_share_article__organic_status",
        "backup_amount",
        "backup_unit",
        "backup_size",
    )
    return {
        (
            content["share__share_type_variation_id"],
            f"{content['share_article_id']}_{content['unit']}_{content['size']}",
        ): _ContentDetails(
            note=content["note"] or "",
            seller_name_for_member_pages=content["seller__name_for_member_pages"] or "",
            backup=_backup(content),
        )
        for content in contents
    }


def _backup(content: Mapping[str, Any]) -> dict[str, Any] | None:
    """The article planned to replace the content's own should it run out.

    None without an amount, too: the planning writes the backup article on
    every size of its row, and an amount of zero means this size gets none.
    """
    if not content["backup_share_article__name"] or not content["backup_amount"]:
        return None
    return {
        "share_article_name": content["backup_share_article__name"],
        "amount": content["backup_amount"],
        # A backup without a unit of its own is planned in the article's.
        "unit": content["backup_unit"] or content["unit"] or "",
        "size": content["backup_size"] or "",
        "organic_status": content["backup_share_article__organic_status"],
    }
