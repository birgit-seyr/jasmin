"""Tests for ShareContentService."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
import time_machine

from apps.commissioning.errors import RequiredFieldMissing, ShareContentAlreadyPlanned
from apps.commissioning.models import ShareArticle, ShareContent
from apps.commissioning.services.planning_slots import PlanningSlot
from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ForecastFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
)
from apps.commissioning.tests.factories.days import store_legacy_tour_number_zero
from core.errors import JasminError


# ---------------------------------------------------------------------------
# _extract_day_variations  (pure — no DB)
# ---------------------------------------------------------------------------
class TestExtractDayVariations:
    def test_extracts_basic_key(self):
        data = {"day_1_variation_2": "5.5", "other_key": "ignored"}
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        day, var, amount, tour, station = result[0]
        assert day == "1"
        assert var == "2"
        assert amount == Decimal("5.5")
        assert tour is None
        assert station is None

    def test_extracts_tour_key(self):
        data = {"day_1_variation_2_tour_3": "10"}
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        _, _, _, tour, station = result[0]
        assert tour == "3"
        assert station is None

    def test_extracts_station_key(self):
        data = {"day_1_variation_2_station_99": "7"}
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        _, _, _, tour, station = result[0]
        assert tour is None
        assert station == "99"

    def test_skips_none_and_empty(self):
        data = {
            "day_1_variation_2": None,
            "day_1_variation_3": "",
            "day_1_variation_4": "undefined",
        }
        result = ShareContentService._extract_day_variations(data)
        assert result == []

    def test_raises_invalid_amount_on_invalid_decimal(self):
        """Bad amount values surface as an ``InvalidAmount`` (JasminError) whose
        ``field`` names the offending key so the frontend can flag the input.
        """
        from apps.commissioning.errors import InvalidAmount

        data = {"day_1_variation_2": "not_a_number"}
        with pytest.raises(InvalidAmount) as exc_info:
            ShareContentService._extract_day_variations(data)
        assert exc_info.value.field == "day_1_variation_2"

    def test_bare_dropped_when_station_specific_also_present(self):
        """In stations/tours planning mode the frontend ships BOTH the
        bare row-level amount AND the station/tour-specific amount for
        the same ``(day, variation)``. Both representations carry the
        same value (the bare key is the UI's sum across stations) —
        keeping both creates the same ShareContent twice and trips
        the downstream ``(share, station)`` dedupe with "Duplicate
        planning entry …".

        The extractor must keep ONLY the specific entry in that case.
        """
        data = {
            "day_X_variation_Y": "4",  # bare
            "day_X_variation_Y_station_Z": "4",  # specific
        }
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        day, var, amount, tour, station = result[0]
        assert (day, var, amount) == ("X", "Y", Decimal("4"))
        assert tour is None
        assert station == "Z"

    def test_station_wins_over_tour_when_both_present(self):
        """If a single ``(day, variation)`` group has BOTH a station
        entry AND a tour entry, the extractor must keep ONLY the
        station entries — they're more specific (name an exact
        delivery station). Keeping the tour entry too would let it
        expand to every station on that tour at create-time, and
        any tour station that's already named explicitly would
        collide and trip the ``Duplicate planning entry …`` guard
        downstream.
        """
        data = {
            "day_X_variation_Y": "5",  # bare
            "day_X_variation_Y_tour_1": "5",  # tour
            "day_X_variation_Y_station_Z": "5",  # station (wins)
        }
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        day, var, amount, tour, station = result[0]
        assert (day, var, amount, tour, station) == (
            "X",
            "Y",
            Decimal("5"),
            None,
            "Z",
        )

    def test_tour_kept_when_only_tour_specifics_present(self):
        """A group with tour entries but NO station entries is in
        tours-tier mode — keep the tour entries, drop the bare."""
        data = {
            "day_X_variation_Y": "5",  # bare (dropped)
            "day_X_variation_Y_tour_1": "5",  # tour (kept)
        }
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        day, var, amount, tour, station = result[0]
        assert (day, var, amount, tour, station) == (
            "X",
            "Y",
            Decimal("5"),
            "1",
            None,
        )

    def test_bare_kept_when_no_specific_entry(self):
        """In basic (non-stations/tours) planning mode only the bare
        key comes back. The extractor must NOT drop it — the bare
        amount is the canonical value that fans out to every
        station downstream.
        """
        data = {"day_X_variation_Y": "4"}
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        assert result[0] == ("X", "Y", Decimal("4"), None, None)

    def test_multiple_specifics_under_same_group_all_kept(self):
        """If a row genuinely has different amounts split across
        multiple stations (or tours) for the same variation, every
        specific entry must come through — only the bare aggregate
        is the duplicate."""
        data = {
            "day_X_variation_Y": "10",  # bare aggregate
            "day_X_variation_Y_station_A": "3",
            "day_X_variation_Y_station_B": "7",
        }
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 2
        stations = sorted(entry[4] for entry in result)
        assert stations == ["A", "B"]
        amounts = sorted(entry[2] for entry in result)
        assert amounts == [Decimal("3"), Decimal("7")]

    def test_zero_amount_entries_dropped(self):
        """The frontend planning grid ships a zero-filled scaffold
        for EVERY tour/station on the row regardless of what the
        user touched. Treating those zeros as real planning entries
        spawns phantom ``ShareContent`` rows, and the zero-amount
        tour entry would expand to all stations on the tour and
        clash with the explicit station entry the user did fill in
        — the exact "Duplicate planning entry …" symptom that
        triggers the dedupe guard downstream.
        """
        data = {
            "day_X_variation_Y_station_A": "5",
            "day_X_variation_Y_tour_1": 0,  # noise
            "day_X_variation_Y_station_B": 0,  # noise
        }
        result = ShareContentService._extract_day_variations(data)
        assert len(result) == 1
        day, var, amount, tour, station = result[0]
        assert (day, var, amount, tour, station) == (
            "X",
            "Y",
            Decimal("5"),
            None,
            "A",
        )

    def test_zero_bare_dropped_even_without_specifics(self):
        """A row where the user typed nothing should not produce
        a planning entry at all. ``0`` for the bare key is the
        scaffold's default, not a deliberate user input.
        """
        data = {"day_X_variation_Y": 0}
        result = ShareContentService._extract_day_variations(data)
        assert result == []


# ---------------------------------------------------------------------------
# _get_share_article
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetShareArticle:
    def test_returns_article(self, tenant):
        article = ShareArticleFactory()
        result = ShareContentService._get_share_article(str(article.pk))
        assert result == article

    def test_raises_for_nonexistent(self, tenant):
        with pytest.raises(JasminError, match="Share article not found"):
            ShareContentService._get_share_article("999999")


# ---------------------------------------------------------------------------
# process_share_planning_data
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestProcessSharePlanningData:
    @patch.object(
        ShareContentService, "create_all_theoretical_objects", return_value={}
    )
    @patch.object(ShareContentService, "create_movements", return_value=[])
    def test_creates_share_contents(self, _mock_movements, _mock_theo, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        _station_day = DeliveryStationDayFactory(delivery_day=delivery_day)

        data = {
            "year": 2026,
            "delivery_week": 15,
            "share_article": str(article.pk),
            "unit": "KG",
            "size": "M",
            f"day_{delivery_day.pk}_variation_{variation.pk}": "3.5",
        }

        svc = ShareContentService()
        result = svc.process_share_planning_data(data)

        assert len(result) >= 1
        assert all(isinstance(sc, ShareContent) for sc in result)
        assert result[0].share_article == article
        assert result[0].amount == Decimal("3.5")

    @patch.object(
        ShareContentService, "create_all_theoretical_objects", return_value={}
    )
    @patch.object(ShareContentService, "create_movements", return_value=[])
    def test_refuses_a_slot_planned_since_the_page_was_loaded(
        self, _mock_movements, _mock_theo, tenant
    ):
        """A second create of the same slot, from a page loaded before the
        first, is refused in words instead of with a bare integrity error."""
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        data = {
            "year": 2026,
            "delivery_week": 15,
            "share_article": str(article.pk),
            "unit": "KG",
            "size": "M",
            f"day_{delivery_day.pk}_variation_{variation.pk}": "3.5",
        }
        svc = ShareContentService()
        svc.process_share_planning_data(data)

        with pytest.raises(ShareContentAlreadyPlanned):
            svc.process_share_planning_data(
                {**data, f"day_{delivery_day.pk}_variation_{variation.pk}": "2"}
            )

        assert ShareContent.objects.filter(share_article=article).count() == 1

    def test_raises_for_missing_fields(self, tenant):
        svc = ShareContentService()
        with pytest.raises(JasminError, match="Missing required fields"):
            svc.process_share_planning_data({"year": 2026})

    def test_a_slot_without_a_unit_is_refused(self, tenant):
        article = ShareArticleFactory()
        svc = ShareContentService()
        with pytest.raises(RequiredFieldMissing):
            svc.process_share_planning_data(
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "share_article": str(article.pk),
                    "size": "M",
                }
            )

    @patch.object(
        ShareContentService, "create_all_theoretical_objects", return_value={}
    )
    @patch.object(ShareContentService, "create_movements", return_value=[])
    def test_a_slot_without_a_size_plans_the_default_size(
        self, _mock_movements, _mock_theo, tenant
    ):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)

        result = ShareContentService().process_share_planning_data(
            {
                "year": 2026,
                "delivery_week": 15,
                "share_article": str(article.pk),
                "unit": "KG",
                f"day_{delivery_day.pk}_variation_{variation.pk}": "3.5",
            }
        )

        assert result
        assert all(share_content.size == "M" for share_content in result)

    @patch.object(
        ShareContentService, "create_all_theoretical_objects", return_value={}
    )
    @patch.object(ShareContentService, "create_movements", return_value=[])
    def test_returns_empty_when_no_day_variations(self, _m1, _m2, tenant):
        # "All cells zero" (or no day_variation_ keys at all) is a valid
        # UPDATE: it means the user cleared every cell on this slot, which
        # in this codebase means "no human plan" (equivalent to amount =
        # NULL/0 — see ``forecast_service._delete_orphaned_share_contents``).
        # ``process_share_planning_data`` returns ``[]`` and lets the
        # caller (``replace_share_planning``) decide what survives the
        # clear — forecast-attached rows stay, ad-hoc rows go. The CREATE
        # viewset enforces "no empty payload" separately.
        article = ShareArticleFactory()
        data = {
            "year": 2026,
            "delivery_week": 15,
            "share_article": str(article.pk),
            "unit": "KG",
            "size": "M",
        }
        svc = ShareContentService()
        assert svc.process_share_planning_data(data) == []


# ---------------------------------------------------------------------------
# replace_share_planning  (empty-clear semantics)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestReplaceSharePlanningEmptyClear:
    """Pins the "user cleared every cell" branch: forecast-attached rows
    survive with amount=None so the row stays visible in the planning
    list; ad-hoc (no-forecast) rows are deleted because their only
    reason to exist was the now-cleared amount.
    """

    @patch(
        "apps.commissioning.services.recompute.recompute_shares",
        return_value=None,
    )
    @patch(
        "apps.commissioning.services.snapshot_service.SnapshotService.cascade_for_movements",
        return_value=None,
    )
    def test_empty_data_spares_forecast_attached_rows(
        self, _mock_cascade, _mock_recompute, tenant
    ):
        from apps.commissioning.tests.factories import ForecastFactory

        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
        )
        forecast_row = ShareContentFactory(
            share=share,
            share_article=article,
            forecast=forecast,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )
        adhoc_row = ShareContentFactory(
            share=share,
            share_article=article,
            forecast=None,
            amount=Decimal("3"),
            unit="KG",
            size="M",
        )

        svc = ShareContentService()
        # Empty data == every cell on this slot was cleared on the
        # frontend.
        result = svc.replace_share_planning(
            slot=PlanningSlot(
                year=2026,
                delivery_week=15,
                share_article_id=str(article.pk),
                unit="KG",
                size="M",
            ),
            data={},
        )

        forecast_row.refresh_from_db()
        assert forecast_row.amount is None
        assert not ShareContent.objects.filter(pk=adhoc_row.pk).exists()
        # Response includes the surviving forecast row so the frontend
        # still renders the planning row (amount=None reads as 0).
        result_ids = {sc.pk for sc in result}
        assert forecast_row.pk in result_ids

    @patch(
        "apps.commissioning.services.snapshot_service.SnapshotService.cascade_for_movements",
        return_value=None,
    )
    @patch(
        "apps.commissioning.services.recompute.recompute_shares",
        return_value=None,
    )
    def test_empty_data_recomputes_affected_shares(
        self, mock_recompute, _mock_cascade, tenant
    ):
        """Clearing every cell must rebuild theoreticals + SHARECONTENT
        movements for the affected shares. A spared forecast row keeps its
        amount set to None, so without a recompute its harvest/production
        demand built off the old amount would linger and overstate output.
        """
        from apps.commissioning.tests.factories import ForecastFactory

        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
        )
        ShareContentFactory(
            share=share,
            share_article=article,
            forecast=forecast,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

        svc = ShareContentService()
        svc.replace_share_planning(
            slot=PlanningSlot(
                year=2026,
                delivery_week=15,
                share_article_id=str(article.pk),
                unit="KG",
                size="M",
            ),
            data={},
        )

        mock_recompute.assert_called_once()
        recomputed_ids = mock_recompute.call_args.args[0]
        assert share.id in recomputed_ids

    @patch(
        "apps.commissioning.services.snapshot_service.SnapshotService.cascade_for_movements",
        return_value=None,
    )
    def test_empty_clear_runs_real_recompute_over_none_amount_row(
        self, _mock_cascade, tenant
    ):
        """Clearing every cell sets the spared forecast row's amount to None,
        then recompute runs FOR REAL (not mocked, unlike the sibling tests).
        create_movements must not choke on ``Decimal(str(None))`` — a
        None-amount row simply contributes no SHARECONTENT movement, instead of
        raising decimal.InvalidOperation → HTTP 500 on the PUT.
        """
        from apps.commissioning.models import MovementShareArticle
        from apps.commissioning.tests.factories import ForecastFactory

        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
        )
        forecast_row = ShareContentFactory(
            share=share,
            share_article=article,
            forecast=forecast,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

        svc = ShareContentService()
        # Must NOT raise (Decimal(str(None)) → InvalidOperation).
        result = svc.replace_share_planning(
            slot=PlanningSlot(
                year=2026,
                delivery_week=15,
                share_article_id=str(article.pk),
                unit="KG",
                size="M",
            ),
            data={},
        )

        forecast_row.refresh_from_db()
        assert forecast_row.amount is None
        assert forecast_row.pk in {sc.pk for sc in result}
        # The cleared row produces no SHARECONTENT movement (skipped, not 0).
        assert not MovementShareArticle.objects.filter(
            share_content=forecast_row, movement_type="SHARECONTENT"
        ).exists()


# ---------------------------------------------------------------------------
# replace_share_planning  (backup preservation)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestReplaceSharePlanningPreservesBackup:
    """A row edit (non-empty payload) wipes-and-rebuilds the slot's
    ShareContent rows; the backup plan (substitute article + per-cell
    backup_amount, keyed by (delivery_day, variation)) must SURVIVE the
    rebuild. It lives on ShareContent, but the rebuild payload carries only
    the MAIN amounts — so without explicit preservation it is silently lost.
    """

    @patch.object(
        ShareContentService, "create_all_theoretical_objects", return_value={}
    )
    @patch.object(ShareContentService, "create_movements", return_value=[])
    def test_backup_survives_row_amount_update(
        self, _mock_movements, _mock_theo, tenant
    ):
        article = ShareArticleFactory()
        backup_article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station = DeliveryStationFactory()
        DeliveryStationDayFactory(delivery_day=delivery_day, delivery_station=station)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        row = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station,
            amount=Decimal("10"),
            unit="KG",
            size="M",
        )
        row.backup_share_article = backup_article
        row.backup_unit = "KG"
        row.backup_size = "M"
        row.backup_amount = Decimal("4")
        row.save()

        # Edit the MAIN amount (10 -> 20) for THIS station — the wipe-and-rebuild
        # must keep the backup on the rebuilt (share, station) row.
        ShareContentService().replace_share_planning(
            slot=PlanningSlot(
                year=2026,
                delivery_week=15,
                share_article_id=str(article.pk),
                unit="KG",
                size="M",
            ),
            data={
                # year/delivery_week ride along in the real frontend payload
                "year": 2026,
                "delivery_week": 15,
                (
                    f"day_{delivery_day.pk}_variation_{variation.pk}"
                    f"_station_{station.pk}"
                ): "20",
            },
        )

        rebuilt = ShareContent.objects.get(
            share=share,
            share_article=article,
            delivery_station=station,
            unit="KG",
            size="M",
        )
        assert rebuilt.amount == Decimal("20")  # main amount updated
        assert rebuilt.backup_share_article_id == backup_article.id
        assert rebuilt.backup_unit == "KG"
        assert rebuilt.backup_size == "M"
        assert rebuilt.backup_amount == Decimal("4")  # backup preserved per station


@pytest.mark.django_db
class TestReplaceSharePlanningKeepsTheFinalization:
    """A finalized planning row stays finalized when its amounts are corrected,
    with the packing percentages frozen when it was finalized."""

    @pytest.fixture
    def setup(self, tenant, user):
        """One size planned at two stations."""
        article = ShareArticleFactory(
            percentage_added_to_commissioning_list_packing=5,
            percentage_added_to_bulk_packing_list=10,
        )
        day = SharesDeliveryDayFactory(day_number=2)
        stations = [
            DeliveryStationFactory(percentage_added_to_bulk_packing_list=percentage)
            for percentage in (1, 2, 3)
        ]
        for station in stations:
            DeliveryStationDayFactory(delivery_day=day, delivery_station=station)
        variation = ShareTypeVariationFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=day,
            share_type_variation=variation,
        )
        return {
            "article": article,
            "day": day,
            "stations": stations,
            "variation": variation,
            "user": user,
            "contents": [
                ShareContentFactory(
                    share=share, share_article=article, delivery_station=station
                )
                for station in stations[:2]
            ],
        }

    @staticmethod
    def _finalize(setup, contents):
        """Finalize on the Thursday before, then change the percentages."""
        with time_machine.travel(datetime(2026, 4, 2, 12, 0), tick=False):
            for content in contents:
                content.finalize(user=setup["user"])
        article = setup["article"]
        article.percentage_added_to_commissioning_list_packing = 50
        article.percentage_added_to_bulk_packing_list = 20
        article.save()

    @staticmethod
    def _replace(setup, *cells):
        """Save the slot with ``cells`` of variation, station and amount."""
        day = f"day_{setup['day'].pk}"
        with (
            patch.object(
                ShareContentService, "create_all_theoretical_objects", return_value={}
            ),
            patch.object(ShareContentService, "create_movements", return_value=[]),
        ):
            returned = ShareContentService().replace_share_planning(
                slot=PlanningSlot(
                    year=2026,
                    delivery_week=15,
                    share_article_id=str(setup["article"].pk),
                    unit="KG",
                    size="M",
                ),
                data={
                    f"{day}_variation_{variation.pk}_station_{station.pk}": amount
                    for variation, station, amount in cells
                },
            )
        stored = {
            (
                content.share.share_type_variation_id,
                content.delivery_station_id,
            ): content
            for content in ShareContent.objects.filter(
                share_article=setup["article"]
            ).select_related("share")
        }
        # The response is built from the returned rows.
        assert {content.pk: content.is_finalized for content in returned} == {
            content.pk: content.is_finalized for content in stored.values()
        }
        return [stored[variation.pk, station.pk] for variation, station, _ in cells]

    @staticmethod
    def _percentages(content):
        return (
            content.percentage_added_to_commissioning_list_packing,
            content.percentage_added_to_bulk_packing_list,
        )

    def test_a_corrected_row_keeps_what_finalizing_wrote(self, setup):
        self._finalize(setup, setup["contents"])
        first, second, _ = setup["stations"]

        rows = self._replace(
            setup, (setup["variation"], first, "7"), (setup["variation"], second, "8")
        )

        assert [row.amount for row in rows] == [Decimal("7"), Decimal("8")]
        assert [self._percentages(row) for row in rows] == [(5, 11), (5, 12)]
        for row, old in zip(rows, setup["contents"], strict=True):
            assert row.pk != old.pk
            assert row.is_finalized
            assert row.finalized_at == old.finalized_at
            assert row.finalized_by_id == setup["user"].pk

    def test_a_size_or_station_new_to_the_slot_is_finalized_with_it(self, setup):
        self._finalize(setup, setup["contents"])
        first, second, added_station = setup["stations"]
        added_size = ShareTypeVariationFactory()

        rows = self._replace(
            setup,
            (setup["variation"], first, "5"),
            (added_size, second, "3"),
            (setup["variation"], added_station, "4"),
        )

        assert all(row.is_finalized for row in rows)
        finalized_at = setup["contents"][0].finalized_at
        assert {row.finalized_at for row in rows} == {finalized_at}
        # A station the slot already had keeps its frozen percentage; the added
        # one takes the article's and its own of today.
        assert [self._percentages(row) for row in rows] == [(5, 11), (5, 12), (5, 23)]

    def test_a_partly_finalized_slot_is_open_after_a_correction(self, setup):
        self._finalize(setup, setup["contents"][:1])
        first, second, _ = setup["stations"]

        rows = self._replace(
            setup, (setup["variation"], first, "7"), (setup["variation"], second, "8")
        )

        for row in rows:
            assert not row.is_finalized
            assert row.finalized_at is None
            assert self._percentages(row) == (None, None)

    def test_an_empty_row_a_forecast_added_doesnt_open_the_slot(self, setup):
        """Saving a forecast adds an open row without an amount for a size the
        office left out."""
        self._finalize(setup, setup["contents"])
        first, second, _ = setup["stations"]
        added_size = ShareTypeVariationFactory()
        ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                delivery_day=setup["contents"][0].share.delivery_day,
                share_type_variation=added_size,
            ),
            share_article=setup["article"],
            delivery_station=first,
            unit="KG",
            size="M",
            amount=Decimal("0"),
        )

        rows = self._replace(
            setup,
            (setup["variation"], first, "7"),
            (setup["variation"], second, "8"),
            (added_size, first, "3"),
        )

        assert all(row.is_finalized for row in rows)
        assert [self._percentages(row) for row in rows] == [(5, 11), (5, 12), (5, 11)]

    def test_an_emptied_slot_planned_anew_is_open(self, setup):
        """The forecast keeps its emptied, finalized rows in the list."""
        forecast = ForecastFactory(share_article=setup["article"])
        self._finalize(setup, setup["contents"])
        ShareContent.objects.filter(share_article=setup["article"]).update(
            forecast=forecast, amount=None
        )

        (row,) = self._replace(setup, (setup["variation"], setup["stations"][0], "7"))

        assert not row.is_finalized
        assert row.finalized_at is None


@pytest.mark.django_db
class TestUpdateBackupFields:
    @staticmethod
    def _row_with_backup():
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        variation = ShareTypeVariationFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        row = ShareContentFactory(share=share, unit="KG", size="M")
        row.backup_share_article = ShareArticleFactory()
        row.backup_unit = "KG"
        row.backup_size = "L"
        row.backup_amount = Decimal("4")
        row.save()
        return row

    @staticmethod
    def _update(row, data):
        return ShareContentService().update_backup_fields(
            slot=PlanningSlot(
                year=2026,
                delivery_week=15,
                share_article_id=str(row.share_article_id),
                unit="KG",
                size="M",
            ),
            data=data,
        )

    def test_sets_the_backup(self, tenant):
        row = self._row_with_backup()
        backup_article = ShareArticleFactory()
        cell = f"day_{row.share.delivery_day_id}_variation_{row.share.share_type_variation_id}"

        self._update(
            row,
            {
                "backup_share_article": str(backup_article.pk),
                "backup_unit": "ST",
                "backup_size": "S",
                cell: "2.5",
            },
        )

        row.refresh_from_db()
        assert row.backup_share_article_id == backup_article.pk
        assert row.backup_unit == "ST"
        assert row.backup_size == "S"
        assert row.backup_amount == Decimal("2.5")

    @pytest.mark.parametrize(
        "cleared", [{}, {"backup_size": None}, {"backup_size": ""}], ids=str
    )
    def test_a_cleared_backup_takes_the_default_size(self, tenant, cleared):
        row = self._row_with_backup()

        self._update(row, {"backup_share_article": None, "backup_unit": "", **cleared})

        row.refresh_from_db()
        assert row.backup_share_article_id is None
        assert row.backup_unit is None
        assert row.backup_size == "M"
        assert row.backup_amount == Decimal("0")

    @staticmethod
    def _two_tours():
        """One planned size on a day with a station on tour 1 and one on
        tour 2; returns the cell key of the day and size and both rows."""
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        variation = ShareTypeVariationFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        article = ShareArticleFactory()
        rows = []
        for tour_number in (1, 2):
            station_day = DeliveryStationDayFactory(
                delivery_day=delivery_day, tour_number=tour_number
            )
            rows.append(
                ShareContentFactory(
                    share=share,
                    share_article=article,
                    delivery_station=station_day.delivery_station,
                    unit="KG",
                    size="M",
                )
            )
        return f"day_{delivery_day.pk}_variation_{variation.pk}", rows

    def test_sets_each_station_its_own_backup(self, tenant):
        cell, (first, second) = self._two_tours()

        self._update(
            first,
            {
                f"{cell}_station_{first.delivery_station_id}": "1.5",
                f"{cell}_station_{second.delivery_station_id}": "3",
                # The whole day's key is overruled by the stations'.
                cell: "9",
            },
        )

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.backup_amount == Decimal("1.5")
        assert second.backup_amount == Decimal("3")

    def test_sets_each_tour_its_own_backup(self, tenant):
        cell, (first, second) = self._two_tours()

        self._update(first, {f"{cell}_tour_1": "2", f"{cell}_tour_2": "0", cell: "9"})

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.backup_amount == Decimal("2")
        assert second.backup_amount == Decimal("0")

    def test_a_station_without_its_own_key_falls_back_to_its_tour_then_the_day(
        self, tenant
    ):
        cell, (first, second) = self._two_tours()

        self._update(
            first,
            {f"{cell}_station_{first.delivery_station_id}": "1", cell: "5"},
        )

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.backup_amount == Decimal("1")
        assert second.backup_amount == Decimal("5")

        self._update(first, {f"{cell}_tour_2": "3", cell: "5"})

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.backup_amount == Decimal("5")
        assert second.backup_amount == Decimal("3")

    def test_the_whole_day_key_sets_every_station(self, tenant):
        cell, rows = self._two_tours()

        self._update(rows[0], {cell: "2"})

        for row in rows:
            row.refresh_from_db()
            assert row.backup_amount == Decimal("2")


# ---------------------------------------------------------------------------
# get_share_content_as_frontend_data
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetShareContentAsFrontendData:
    @pytest.fixture(autouse=True)
    def _freeze(self):
        # The shares sit in 2026-W15; Monday of W10 keeps that week ahead.
        with time_machine.travel(datetime(2026, 3, 2, 12, 0), tick=False):
            yield

    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_groups_by_article(self, _mock_stock, tenant):
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)

        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )

        article = ShareArticleFactory()
        sc = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station_day.delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

        svc = ShareContentService()
        result = svc.get_share_content_as_frontend_data([sc])

        assert len(result) == 1
        assert result[0]["share_article"] == article.pk
        assert result[0]["unit"] == "KG"

    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_a_finalized_row_keeps_the_packing_buffer_it_was_finalized_with(
        self, _mock_stock, tenant
    ):
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=ShareTypeVariationFactory(),
        )
        finalized_article, open_article = (
            ShareArticleFactory(percentage_added_to_commissioning_list_packing=5)
            for _ in range(2)
        )
        finalized = ShareContentFactory(share=share, share_article=finalized_article)
        ShareContentFactory(share=share, share_article=open_article)
        finalized.finalize()
        ShareArticle.objects.filter(
            pk__in=[finalized_article.pk, open_article.pk]
        ).update(percentage_added_to_commissioning_list_packing=10)

        rows = ShareContentService().get_share_content_as_frontend_data(
            ShareContent.objects.filter(share=share)
        )

        buffers = {
            row["share_article"]: row["percentage_added_to_commissioning_list_packing"]
            for row in rows
        }
        assert buffers == {finalized_article.pk: 5, open_article.pk: 10}

    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_empty_for_no_data(self, _mock_stock, tenant):
        svc = ShareContentService()
        result = svc.get_share_content_as_frontend_data([])
        assert result == []

    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_carries_the_backup_per_tour_and_station(self, _mock_stock, tenant):
        cell, rows = TestUpdateBackupFields._two_tours()
        for row, backup in zip(rows, ("1.5", "3"), strict=True):
            row.amount = Decimal("5")
            row.backup_amount = Decimal(backup)
            row.save()

        (result,) = ShareContentService().get_share_content_as_frontend_data(rows)

        first, second = rows
        expected = {
            f"backup_{cell}_station_{first.delivery_station_id}": Decimal("1.5"),
            f"backup_{cell}_station_{second.delivery_station_id}": Decimal("3"),
            f"backup_{cell}_tour_1": Decimal("1.5"),
            f"backup_{cell}_tour_2": Decimal("3"),
        }
        assert {key: Decimal(result[key]) for key in expected} == expected

    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_each_unit_row_carries_only_its_own_forecast(self, _mock_stock, tenant):
        # A forecast belongs to exactly one (article, unit, size): with a KG
        # and a PCS forecast for the same article, the KG row shows the KG
        # amount and the PCS row the PCS amount, never the other's.
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        article = ShareArticleFactory()
        ForecastFactory(share_article=article, unit="KG", size="M", amount=40)
        ForecastFactory(share_article=article, unit="PCS", size="M", amount=120)
        contents = [
            ShareContentFactory(
                share=share,
                share_article=article,
                delivery_station=station_day.delivery_station,
                amount=Decimal("1"),
                unit=unit,
                size="M",
            )
            for unit in ("KG", "PCS")
        ]

        result = ShareContentService().get_share_content_as_frontend_data(contents)

        by_unit = {row["unit"]: row for row in result}
        assert by_unit["KG"]["forecast_unit"] == "KG"
        assert by_unit["KG"]["forecast_available_amount"] == Decimal("40")
        assert by_unit["PCS"]["forecast_unit"] == "PCS"
        assert by_unit["PCS"]["forecast_available_amount"] == Decimal("120")

    @pytest.mark.parametrize("tour_number", [0, 1, 2])
    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_carries_the_tour_cell_of_the_station_tour(
        self, _mock_stock, tenant, tour_number
    ):
        # Tours start at 1, but rows written before that rule may still hold a
        # tour 0; the save path writes their ``_tour_0`` cell, so reading must
        # carry it back.
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, tour_number=max(tour_number, 1)
        )
        if tour_number == 0:
            store_legacy_tour_number_zero(station_day)
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        content = ShareContentFactory(
            share=share,
            share_article=ShareArticleFactory(),
            delivery_station=station_day.delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

        [row] = ShareContentService().get_share_content_as_frontend_data([content])

        base_key = f"day_{delivery_day.pk}_variation_{variation.pk}"
        tour_keys = [key for key in row if key.startswith(f"{base_key}_tour_")]
        assert tour_keys == [f"{base_key}_tour_{tour_number}"]
        assert row[f"{base_key}_tour_{tour_number}"] == "5"

    @time_machine.travel(datetime(2026, 11, 4, 12, 0), tick=False)
    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_carries_each_week_under_the_tour_the_station_has_that_week(
        self, _mock_stock, tenant
    ):
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station = DeliveryStationFactory()
        DeliveryStationDayFactory(
            delivery_station=station, delivery_day=delivery_day, tour_number=3
        )
        DeliveryStationDayFactory(
            delivery_station=station,
            delivery_day=delivery_day,
            tour_number=1,
            valid_from=date(2026, 12, 28),
        )
        article = ShareArticleFactory()
        contents = [
            ShareContentFactory(
                share=ShareFactory(
                    year=year,
                    delivery_week=week,
                    delivery_day=delivery_day,
                    share_type_variation=variation,
                ),
                share_article=article,
                delivery_station=station,
                amount=Decimal("5"),
                unit="KG",
                size="M",
            )
            for year, week in ((2026, 52), (2027, 1))
        ]

        rows = ShareContentService().get_share_content_as_frontend_data(contents)

        base_key = f"day_{delivery_day.pk}_variation_{variation.pk}"
        tours_by_week = {
            row["delivery_week"]: [
                key for key in row if key.startswith(f"{base_key}_tour_")
            ]
            for row in rows
        }
        assert tours_by_week == {
            52: [f"{base_key}_tour_3"],
            1: [f"{base_key}_tour_1"],
        }


# ---------------------------------------------------------------------------
# get_share_content_for_week
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestGetShareContentForWeek:
    @patch(
        "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
        return_value={},
    )
    def test_returns_data_for_week(self, _mock_stock, tenant):
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)

        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )

        article = ShareArticleFactory()
        ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station_day.delivery_station,
            amount=Decimal("7"),
            unit="KG",
            size="M",
        )

        svc = ShareContentService()
        result = svc.get_share_content_for_week(
            year=2026,
            delivery_week=15,
            share_option="HARVEST_SHARE",
        )

        assert len(result) >= 1


# ---------------------------------------------------------------------------
# _get_kg_per_piece_with_fallback
# ---------------------------------------------------------------------------
class TestGetKgPerPieceWithFallback:
    def test_returns_from_share_content(self):
        sc = MagicMock()
        sc.kg_per_piece = Decimal("0.5")
        assert ShareContentService._get_kg_per_piece_with_fallback(sc) == Decimal("0.5")

    def test_fallback_to_article(self):
        sc = MagicMock()
        sc.kg_per_piece = None
        sc.unit = "PCS"
        sc.size = "M"
        sc.share_article = ShareArticle(kg_per_piece_M=Decimal("0.3"))
        result = ShareContentService._get_kg_per_piece_with_fallback(sc)
        assert result == Decimal("0.3")

    def test_fallback_to_the_articles_bunch_weight(self):
        sc = MagicMock()
        sc.kg_per_piece = None
        sc.unit = "BUNCH"
        sc.size = "S"
        sc.share_article = ShareArticle(kg_per_bunch_S=Decimal("0.2"))
        result = ShareContentService._get_kg_per_piece_with_fallback(sc)
        assert result == Decimal("0.2")

    def test_none_for_kg_unit(self):
        sc = MagicMock()
        sc.kg_per_piece = None
        sc.unit = "KG"
        sc.size = "M"
        sc.share_article = ShareArticle(kg_per_piece_M=Decimal("0.3"))
        assert ShareContentService._get_kg_per_piece_with_fallback(sc) is None


# ---------------------------------------------------------------------------
# get_share_content_for_week — stock-only rows are share_option scoped
# ---------------------------------------------------------------------------


_STOCK_PATCH = (
    "apps.commissioning.services.share_content_frontend."
    "StockService.get_theoretical_current_stock"
)


def _stock_entry(amount: float) -> dict:
    """A single (article, unit, size, storage) theoretical-stock value with
    no physical count, mirroring ``StockService.get_theoretical_current_stock``."""
    return {
        "theoretical_current_stock": amount,
        "current_stock_amount": None,
        "note": "",
    }


@pytest.mark.django_db
class TestStockOnlyRowsShareOptionFilter:
    """``get_share_content_for_week`` synthesizes "stock-only" rows for
    articles that still have leftover stock at the start of the week. Those
    rows must be limited to articles actually assigned to the requested
    ``share_option`` (via ``share_option`` / ``share_option2`` /
    ``share_option3`` on ShareArticle) — otherwise leftover broccoli would
    surface on the honey-share planner.

    No ``ShareContent`` is created, so every returned row is a synthesized
    stock-only row.
    """

    def test_excludes_article_of_other_share_option(self, tenant):
        broccoli = ShareArticleFactory(name="Broccoli", share_option="HARVEST_SHARE")
        honey = ShareArticleFactory(name="Honey", share_option="HONEY_SHARE")

        with patch(_STOCK_PATCH) as mock_stock:
            mock_stock.return_value = {
                (broccoli.id, "KG", "", "storage-1"): _stock_entry(12.0),
                (honey.id, "KG", "", "storage-1"): _stock_entry(5.0),
            }
            rows = ShareContentService().get_share_content_for_week(
                year=2026, delivery_week=10, share_option="HONEY_SHARE"
            )

        article_ids = {row["share_article"] for row in rows}
        assert honey.id in article_ids
        assert broccoli.id not in article_ids

    def test_includes_article_of_requested_share_option(self, tenant):
        broccoli = ShareArticleFactory(name="Broccoli", share_option="HARVEST_SHARE")

        with patch(_STOCK_PATCH) as mock_stock:
            mock_stock.return_value = {
                (broccoli.id, "KG", "", "storage-1"): _stock_entry(12.0),
            }
            rows = ShareContentService().get_share_content_for_week(
                year=2026, delivery_week=10, share_option="HARVEST_SHARE"
            )

        assert broccoli.id in {row["share_article"] for row in rows}

    def test_secondary_share_option_counts_as_assignment(self, tenant):
        # Primary harvest, secondary honey → it belongs to the honey planner too.
        dual = ShareArticleFactory(
            name="Dual",
            share_option="HARVEST_SHARE",
            share_option2="HONEY_SHARE",
        )

        with patch(_STOCK_PATCH) as mock_stock:
            mock_stock.return_value = {
                (dual.id, "KG", "", "storage-1"): _stock_entry(3.0),
            }
            rows = ShareContentService().get_share_content_for_week(
                year=2026, delivery_week=10, share_option="HONEY_SHARE"
            )

        assert dual.id in {row["share_article"] for row in rows}
