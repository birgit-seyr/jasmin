"""Letting a host application end a size or a station day that the amounts it
imported for later weeks still lie on.
"""

from __future__ import annotations

import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.shared.iso_week_filters import iso_week_bound

from ..utils.iso_week_utils import iso_year_week


@transaction.atomic
def release_imported_demand_after(valid_until: datetime.date, **ended: str) -> None:
    """Turn the demand imported after ``valid_until`` for the size or station
    day in ``ended`` (``share_type_variation_id=…`` or
    ``delivery_station_day_id=…``) into an estimate, which doesn't hold its end
    back. For a host that ends it itself and sends every coming week again.
    Never for a successor closing it: the host may still have the old one, and
    its amounts would be lost.

    The imports of those weeks no longer count as applied. An estimate in an
    applied week is dropped by the next upload, and the file in force is
    refused as already used, so an unchanged file would never bring the amounts
    back. A week that has passed isn't sent again and keeps holding the end
    back."""
    from ..models import ExternalShareDemand, ShareImportBatch

    released = ExternalShareDemand.objects.filter(
        iso_week_bound(iso_year_week(valid_until), "gt"),
        iso_week_bound(iso_year_week(timezone.localdate()), "gte"),
        is_estimate=False,
        **ended,
    )
    in_released_weeks = Q(pk__in=[])
    for year, week in set(released.values_list("year", "delivery_week")):
        in_released_weeks |= Q(year=year, delivery_week=week)
    ShareImportBatch.objects.filter(
        in_released_weeks, status=ShareImportBatch.STATUS_APPLIED
    ).update(status=ShareImportBatch.STATUS_SUPERSEDED)
    released.update(is_estimate=True)
