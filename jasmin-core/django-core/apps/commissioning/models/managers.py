from __future__ import annotations

from datetime import date, timedelta
from typing import TypeVar

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, QuerySet
from django.db.models.expressions import Combinable
from django.utils import timezone

from apps.shared.iso_week_filters import iso_week_bound

from ..constants import CUT_OFF_DAYS, CUT_OFF_MONTHS


def active_on_date_q(target_date: date | Combinable, *, prefix: str = "") -> Q:
    """The canonical time-bound "active / priced on ``target_date``" window:
    ``valid_from <= date`` AND (``valid_until`` IS NULL OR ``>= date``).
    ``target_date`` may be an expression, e.g. a date an outer query computes.

    Newest-effective-wins is the caller's job (``order_by('-valid_from')``).
    ``prefix`` targets a relation for subquery / reverse-relation callers, e.g.
    ``active_on_date_q(d, prefix="pricing")`` →
    ``pricing__valid_from__lte=…`` etc. Single source of truth for the window —
    keep it here so a future semantics change (inclusive vs exclusive
    ``valid_until``, a soft-delete flag) lands in exactly one place."""
    p = f"{prefix}__" if prefix else ""
    return Q(
        Q(**{f"{p}valid_until__isnull": True})
        | Q(**{f"{p}valid_until__gte": target_date}),
        **{f"{p}valid_from__lte": target_date},
    )


def before_day_q(day: date) -> Q:
    """The documentation rows (``year``, ``delivery_week``, ``day_number``, an
    ISO year and week) of a day before ``day``. A row without a day counts as
    before it only from an earlier week."""
    iso = day.isocalendar()
    return iso_week_bound((iso.year, iso.week), "lt") | Q(
        year=iso.year, delivery_week=iso.week, day_number__lt=iso.weekday - 1
    )


class CurrentActiveManagerMixin(models.Manager):
    """Mixin that adds current-active filtering to any Manager."""

    def _get_date_range_filter(self, target_date: date) -> Q:
        return active_on_date_q(target_date)

    def active_at_date(self, target_date: date) -> QuerySet:
        """Get objects active for a specific date."""
        return self.filter(self._get_date_range_filter(target_date))

    def active_at_date_or_future(self, target_date: date) -> QuerySet:
        """Get objects that are currently active OR will become active."""
        return self.filter(
            self._get_date_range_filter(target_date) | Q(valid_from__gt=target_date),
        )


class CurrentActiveManager(CurrentActiveManagerMixin, models.Manager):
    """Manager that provides active filtering methods."""

    pass


_ModelT = TypeVar("_ModelT", bound=models.Model)


class _ArchiveCutoffManager(models.Manager[_ModelT]):
    """Base for managers that hide records older than ``archive_months``.

    Subclasses say what "older" means in ``_recent_q``.
    """

    def __init__(self, archive_months: int = CUT_OFF_MONTHS) -> None:
        super().__init__()
        self.archive_months: int = archive_months

    def _recent_q(self) -> Q:
        raise NotImplementedError

    def get_queryset(self) -> QuerySet[_ModelT]:
        return super().get_queryset().filter(self._recent_q())

    def for_period(self, is_past: bool = False) -> QuerySet:
        """Single entry point for views/services.

        ``is_past=False`` (default) → fast, recent-only queryset.
        ``is_past=True`` → unfiltered queryset, including archived records.
        """
        if is_past:
            return super().get_queryset()
        return self.get_queryset()


class DeliveryWeekActiveOnlyManager(_ArchiveCutoffManager):
    """Default queryset = records of a delivery week no older than the cutoff.

    The week a record is for decides, not when it was written: share contents,
    forecasts and the amounts planned from them are entered months ahead and
    must still be in their week's lists when that week comes. The model names
    the relation that carries ``year`` / ``delivery_week`` in
    ``archive_week_of`` (empty when it carries them itself).
    """

    def _recent_q(self) -> Q:
        week_of: str = getattr(self.model, "archive_week_of", "")
        prefix = f"{week_of}__" if week_of else ""
        return iso_week_bound(
            archive_cutoff_week(self.archive_months), "gte", prefix=prefix
        )


def archive_cutoff_week(archive_months: int = CUT_OFF_MONTHS) -> tuple[int, int]:
    """The ISO year and week of the oldest delivery week still current."""
    cutoff = timezone.localdate() - timedelta(days=CUT_OFF_DAYS * archive_months)
    iso = cutoff.isocalendar()
    return iso.year, iso.week


class DateActiveOnlyManager(_ArchiveCutoffManager):
    """Default queryset = records with ``date`` newer than the cutoff."""

    def _recent_q(self) -> Q:
        cutoff = timezone.now() - timedelta(days=CUT_OFF_DAYS * self.archive_months)
        return Q(date__gte=cutoff)


class FinalizedProtectedQuerySet(models.QuerySet):
    """QuerySet that protects finalized rows from bulk ``update()`` and
    ``delete()``.

    Pairs with ``FinalizedProtectedMixin``. Together with the per-table
    Postgres triggers (installed by migration
    ``0002_finalized_protection_and_reference_data``; CLAUDE.md lists the
    later rebuilds of their functions) this gives three layers of defence:

    1. ``FinalizedProtectedMixin`` — per-instance ``save()`` / ``delete()``.
    2. ``FinalizedProtectedQuerySet`` (this class) — ORM bulk paths
       (``QuerySet.update()``, ``QuerySet.delete()``, ``bulk_update`` which
       internally calls ``update()``).
    3. Postgres triggers — catches raw SQL and any ORM path that bypasses
       both Python layers.
    """

    def update(self, **kwargs):
        # One-way enforcement, mirroring the save() layer: a bulk
        # ``update(is_finalized=False)`` on a legally-immutable model must be
        # refused when the queryset touches any finalized row. The generic
        # whitelist check below subtracts ``is_finalized`` unconditionally, so
        # without this the unfinalize bulk path would slip past the Python
        # layer and rely on the Postgres trigger alone.
        if (
            getattr(self.model, "IS_FINALIZED_ONE_WAY", False)
            and kwargs.get("is_finalized") is False
            and self.filter(is_finalized=True).exists()
        ):
            from apps.commissioning.errors import FinalizedError

            raise FinalizedError(
                f"Cannot bulk-unfinalize {self.model.__name__} — finalized "
                "documents of this type are legally immutable. To reverse, "
                "create a storno; to revise, issue a correction document."
            )

        allowed = set(getattr(self.model, "ALLOWED_FINALIZED_UPDATES", []))
        disallowed = set(kwargs) - allowed - {"is_finalized"}
        # Only block when the queryset actually touches finalized rows AND the
        # caller is updating fields that are not whitelisted.
        if disallowed and self.filter(is_finalized=True).exists():
            raise ValidationError(
                f"Cannot bulk-update {self.model.__name__} — queryset includes "
                f"finalized rows. Disallowed fields: "
                f"{', '.join(sorted(disallowed))}. Only these fields can be "
                f"updated when finalized: "
                f"{', '.join(sorted(allowed)) or '(none)'}"
            )
        return super().update(**kwargs)

    def delete(self):
        if self.filter(is_finalized=True).exists():
            raise ValidationError(
                f"Cannot bulk-delete {self.model.__name__} — queryset includes "
                f"finalized rows."
            )
        return super().delete()
