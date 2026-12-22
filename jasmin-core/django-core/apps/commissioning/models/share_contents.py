from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models, transaction

from .base import JasminModel
from .choices import UnitOptions
from .fields import delivery_week_field, size_vegetable_field, unit_field
from .mixin import ArchivableMixin, CreatedMixin, FinalizableMixin

if TYPE_CHECKING:
    from apps.accounts.models import JasminUser


class ShareContent(CreatedMixin, FinalizableMixin, ArchivableMixin, JasminModel):
    archive_week_of = "share"  # a content's delivery week is its share's

    share = models.ForeignKey("Share", on_delete=models.CASCADE)
    share_article = models.ForeignKey(
        "ShareArticle", on_delete=models.PROTECT, related_name="+"
    )
    forecast = models.ForeignKey(
        "Forecast", on_delete=models.CASCADE, blank=True, null=True
    )
    seller = models.ForeignKey(
        "Reseller", on_delete=models.PROTECT, blank=True, null=True
    )
    unit = unit_field()
    size = size_vegetable_field()
    amount = models.DecimalField(max_digits=5, decimal_places=3, blank=True, null=True)
    kg_per_piece = models.DecimalField(
        max_digits=5, decimal_places=3, blank=True, null=True
    )
    price_per_unit = models.DecimalField(
        max_digits=6, decimal_places=2, blank=True, null=True
    )
    backup_share_article = models.ForeignKey(
        "ShareArticle",
        on_delete=models.PROTECT,
        related_name="+",
        blank=True,
        null=True,
    )
    backup_unit = models.CharField(
        max_length=10, choices=UnitOptions.choices, blank=True, null=True
    )
    backup_size = size_vegetable_field()
    backup_amount = models.DecimalField(
        max_digits=5, decimal_places=3, blank=True, null=True
    )
    percentage_without_backup = models.PositiveSmallIntegerField(
        blank=True, null=True, validators=[MaxValueValidator(100)]
    )
    available_for_all = models.BooleanField(default=False)

    note = models.CharField(max_length=500, blank=True, null=True)
    packing_station = models.PositiveSmallIntegerField(default=1)
    packing_station_backup = models.PositiveSmallIntegerField(default=1)

    # Every content row is scoped to one station: demand is keyed by
    # (day, variation, station) — see ShareContentService.total_quantity_for.
    delivery_station = models.ForeignKey(
        "DeliveryStation",
        on_delete=models.PROTECT,
        related_name="+",
    )

    cleaning = models.BooleanField(default=False, blank=True, null=True)
    washing = models.BooleanField(default=False, blank=True, null=True)
    comes_from_long_term_storage = models.BooleanField(
        default=False, blank=True, null=True
    )
    cleaning_backup = models.BooleanField(default=False, blank=True, null=True)
    washing_backup = models.BooleanField(default=False, blank=True, null=True)

    # The packing lists' buffers in percent, frozen when the row is finalized:
    # the article's on the commissioning list, the article's and the delivery
    # station's together on the bulk packing list. Empty while the row is
    # open; the lists then take them from the article and the station.
    percentage_added_to_commissioning_list_packing = models.PositiveSmallIntegerField(
        blank=True, null=True, editable=False
    )
    percentage_added_to_bulk_packing_list = models.PositiveSmallIntegerField(
        blank=True, null=True, editable=False
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["share", "share_article", "delivery_station", "unit", "size"],
                name="sharecontent_unique_share_article_station_unit_size",
            ),
            # A line is washed OR cleaned, never both — the planning grid enforces
            # this in the UI (checking one clears the other). Mirror it at the DB so
            # the API / imports / bulk paths can't drift: both flags true makes the
            # goods-flow relocate a long-term line long→short TWICE (phantom stock).
            # NULL/False combos pass; only (True, True) is rejected.
            models.CheckConstraint(
                condition=~(models.Q(washing=True) & models.Q(cleaning=True)),
                name="sharecontent_washing_cleaning_mutually_exclusive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.share_article} x{self.amount} ({self.share})"

    def save(self, *args, **kwargs) -> None:
        # ``JasminModel.save`` does NOT call ``full_clean``, so enforce the
        # forecast-dimension invariant here too — otherwise serializer.save() /
        # .objects.create() / factories would skip it (clean() only fires on an
        # explicit full_clean()). Bulk paths (bulk_create/bulk_update) still
        # bypass this; the forecast service builds matching dimensions there.
        self._validate_forecast_dimensions()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        self._validate_forecast_dimensions()

    def finalize(self, user: JasminUser | None = None) -> bool:
        """Finalize the row and freeze its packing buffers, so a later change
        to the article's or the station's percentages leaves the week's
        packing lists as they were."""
        with transaction.atomic():
            if not super().finalize(user=user):
                return False
            article = self.share_article
            self._store_packing_buffers(
                commissioning_list=(
                    article.percentage_added_to_commissioning_list_packing or 0
                ),
                bulk_packing_list=(
                    (article.percentage_added_to_bulk_packing_list or 0)
                    + (self.delivery_station.percentage_added_to_bulk_packing_list or 0)
                ),
            )
            return True

    def unfinalize(self) -> None:
        """Reopen the row; its packing lists follow the article and the
        station again."""
        with transaction.atomic():
            super().unfinalize()
            self._store_packing_buffers(commissioning_list=None, bulk_packing_list=None)

    def _store_packing_buffers(
        self, *, commissioning_list: int | None, bulk_packing_list: int | None
    ) -> None:
        self.percentage_added_to_commissioning_list_packing = commissioning_list
        self.percentage_added_to_bulk_packing_list = bulk_packing_list
        # An UPDATE, not ``save()``: the forecast check there concerns other
        # columns and would cost a query per row of a bulk finalize.
        type(self).objects.filter(pk=self.pk).update(
            percentage_added_to_commissioning_list_packing=commissioning_list,
            percentage_added_to_bulk_packing_list=bulk_packing_list,
        )

    def _validate_forecast_dimensions(self) -> None:
        """A linked Forecast is this content's harvest-planning source, so the
        two must describe the SAME produce: the theoretical HARVEST is derived
        on the forecast while the actual-harvest correction lands on the
        content's own (share_article, unit, size). If they diverge the two sit
        on different ledger dimensions and the produce is double-counted (the
        actual never offsets the theoretical). Keep them identical.
        """
        forecast = self.forecast
        if forecast is None:
            return
        mismatched = []
        if self.share_article_id != forecast.share_article_id:
            mismatched.append("share_article")
        if self.unit != forecast.unit:
            mismatched.append("unit")
        if self.size != forecast.size:
            mismatched.append("size")
        if mismatched:
            raise ValidationError(
                "A ShareContent linked to a Forecast must match it on "
                + ", ".join(mismatched)
                + "."
            )


class DefaultShareContent(JasminModel):
    year = models.PositiveSmallIntegerField()
    delivery_week = delivery_week_field()
    share_type_variation = models.ForeignKey(
        "ShareTypeVariation", on_delete=models.PROTECT
    )
    share_article = models.ForeignKey("ShareArticle", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=5, decimal_places=3)
    unit = unit_field()
    size = size_vegetable_field()
    seller = models.ForeignKey(
        "Reseller", on_delete=models.SET_NULL, blank=True, null=True
    )
    note = models.CharField(max_length=500, blank=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "year",
                    "delivery_week",
                    "share_type_variation",
                    "share_article",
                    "size",
                    "unit",
                ],
                condition=models.Q(unit__isnull=False, size__isnull=False),
                name="defaultsharecontent_unique_year_week_var_article_size_unit",
            ),
        ]
        indexes = [
            models.Index(fields=["year", "delivery_week"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.share_article} x{self.amount} (W{self.delivery_week}/{self.year})"
        )
