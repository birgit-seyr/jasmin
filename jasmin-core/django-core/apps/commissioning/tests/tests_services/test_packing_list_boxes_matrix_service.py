"""Tests for PackingListBoxesMatrixService.

The pure box-combination logic (``_boxes_for_group``) is unit-tested with light
fakes; the full ``get_boxes_matrix`` wiring is exercised against the DB.
"""

from __future__ import annotations

import datetime
from collections import Counter
from decimal import Decimal
from types import SimpleNamespace

import pytest
import time_machine

from apps.commissioning.errors import PackingAmountsDivergeAcrossStations
from apps.commissioning.models import (
    ShareType,
    ShareTypeVariation,
    VirtualVariationComponent,
)
from apps.commissioning.services.packing_list_boxes_matrix_service import (
    PackingListBoxesMatrixService,
    _BoxLine,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    MemberFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationTargetWeightFactory,
    SubscriptionFactory,
)
from apps.commissioning.tests.factories.days import store_legacy_tour_number_zero


def _line(
    variation_id: str,
    *,
    additional: bool = False,
    quantity: int = 1,
    weight: str | None = None,
    sort_order: int = 0,
) -> _BoxLine:
    share_type = SimpleNamespace(is_additional_share_type=additional)
    variation = SimpleNamespace(
        id=variation_id,
        target_weight=Decimal(weight) if weight is not None else None,
        sort_order=sort_order,
        share_type=share_type,
    )
    return _BoxLine(variation, share_type, quantity)


def _boxes_for_group(lines: list[_BoxLine]):
    """``_boxes_for_group`` with each line's ``weight`` as its variation's
    target weight in the week."""
    target_weights = {line.variation.id: line.variation.target_weight for line in lines}
    return PackingListBoxesMatrixService._boxes_for_group(lines, target_weights)


# ═══════════════════════════════════════════════════════
# Pure combination logic
# ═══════════════════════════════════════════════════════


class TestBoxesForGroup:
    def test_single_base_no_addons(self):
        result = dict(_boxes_for_group([_line("M")]))
        assert result == {("M", ()): 1}

    def test_base_plus_one_addon(self):
        result = dict(_boxes_for_group([_line("M"), _line("H", additional=True)]))
        assert result == {("M", ("H",)): 1}

    def test_base_plus_two_addons_is_one_combination(self):
        # Two add-ons on one base = a single combined box (add-on ids sorted).
        result = dict(
            _boxes_for_group(
                [
                    _line("M"),
                    _line("H", additional=True),
                    _line("B", additional=True),
                ]
            )
        )
        assert result == {("M", ("B", "H")): 1}

    def test_quantity_gt_one_nests_addons_fullest_first(self):
        # base ×2 + add-on ×1 = one combined box + one base-only box.
        result = dict(
            _boxes_for_group(
                [_line("M", quantity=2), _line("H", additional=True, quantity=1)]
            )
        )
        assert result == {("M", ("H",)): 1, ("M", ()): 1}

    def test_quantity_matches_addon_quantity(self):
        # base ×2 + add-on ×2 = two identical combined boxes.
        result = dict(
            _boxes_for_group(
                [_line("M", quantity=2), _line("H", additional=True, quantity=2)]
            )
        )
        assert result == {("M", ("H",)): 2}

    def test_multiple_bases_addon_rides_heaviest(self):
        # Two base boxes; the add-on rides the heavier one by target weight.
        result = dict(
            _boxes_for_group(
                [
                    _line("M", weight="5.0"),
                    _line("S", weight="2.0"),
                    _line("H", additional=True),
                ]
            )
        )
        assert result == {("M", ("H",)): 1, ("S", ()): 1}

    def test_multiple_bases_weight_tie_breaks_on_sort_order(self):
        # Equal (null) weight → the lower sort_order base is primary.
        result = dict(
            _boxes_for_group(
                [
                    _line("A", sort_order=1),
                    _line("B", sort_order=0),
                    _line("H", additional=True),
                ]
            )
        )
        assert result == {("B", ("H",)): 1, ("A", ()): 1}

    def test_orphan_addons_without_base(self):
        result = dict(_boxes_for_group([_line("H", additional=True, quantity=3)]))
        assert result == {(None, ("H",)): 3}

    def test_empty_group(self):
        assert _boxes_for_group([]) == []

    def test_addon_overflow_spills_to_no_base_box(self):
        # base ×1 + add-on ×2: one combined box + one orphan add-on box (no
        # paid add-on unit is dropped).
        result = dict(
            _boxes_for_group([_line("M"), _line("H", additional=True, quantity=2)])
        )
        assert result == {("M", ("H",)): 1, (None, ("H",)): 1}

    def test_orphan_addons_nest_fullest_first(self):
        # No base; add-on A ×2, B ×1 → one {A,B} box + one {A} box (B is not
        # over-reported into a second box).
        result = dict(
            _boxes_for_group(
                [
                    _line("A", additional=True, quantity=2),
                    _line("B", additional=True, quantity=1),
                ]
            )
        )
        assert result == {(None, ("A", "B")): 1, (None, ("A",)): 1}

    def test_same_addon_across_two_lines_aggregates(self):
        # Two separate subscriptions to the SAME add-on = 2 units of one add-on
        # spread one-per-box (not stacked into "(H, H)").
        result = dict(
            _boxes_for_group(
                [
                    _line("M", quantity=2),
                    _line("H", additional=True, quantity=1),
                    _line("H", additional=True, quantity=1),
                ]
            )
        )
        assert result == {("M", ("H",)): 2}


class TestBuildColumns:
    def test_with_equal_sort_orders_the_base_with_the_smaller_size_is_first(self):
        variation_by_id = {
            variation_id: ShareTypeVariation(
                id=variation_id, share_type=ShareType(name=name), size=size
            )
            for variation_id, name, size in (
                ("vegetables-l", "Gemüse", "L"),
                ("fruit-s", "Obst", "S"),
            )
        }

        columns = PackingListBoxesMatrixService._build_columns(
            Counter({("vegetables-l", ()): 1, ("fruit-s", ()): 1}), variation_by_id
        )

        assert [
            (column["base_variation_id"], column["base_share_type_sort_index"])
            for column in columns
        ] == [("fruit-s", 0), ("vegetables-l", 1)]


# ═══════════════════════════════════════════════════════
# Full matrix (DB wiring)
# ═══════════════════════════════════════════════════════

_YEAR = 2026
_WEEK = 15
_DAY = 2


def _base_variation(size="M", size_name=""):
    return ShareTypeVariationFactory(
        share_type=ShareTypeFactory(
            share_option="HARVEST_SHARE", is_additional_share_type=False
        ),
        size=size,
        size_name=size_name,
    )


def _addon_variation(share_option, short_name, size="M", size_name=""):
    return ShareTypeVariationFactory(
        share_type=ShareTypeFactory(
            share_option=share_option,
            is_additional_share_type=True,
            short_name=short_name,
        ),
        size=size,
        size_name=size_name,
    )


def _share(variation, delivery_day):
    return ShareFactory(
        year=_YEAR,
        delivery_week=_WEEK,
        delivery_day=delivery_day,
        share_type_variation=variation,
    )


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestGetBoxesMatrix:
    @pytest.mark.parametrize(
        ("base_size_name", "addon_size_name"), [("", ""), ("Familienkiste", "Glas")]
    )
    def test_base_plus_addon_single_combination(
        self, tenant, base_size_name, addon_size_name
    ):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory()

        base_var = _base_variation("M", size_name=base_size_name)
        honey_var = _addon_variation("HONEY_SHARE", "HONIG", size_name=addon_size_name)

        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)

        base_sub = SubscriptionFactory(
            member=member,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        honey_sub = SubscriptionFactory(
            member=member,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day, subscription=base_sub
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=station_day, subscription=honey_sub
        )

        carrots = ShareArticleFactory(name="Möhren")
        honey = ShareArticleFactory(name="Honig")
        ShareContentFactory(
            share=base_share,
            share_article=carrots,
            delivery_station=station_day.delivery_station,
            amount=Decimal("3"),
            unit="KG",
            size="M",
        )
        ShareContentFactory(
            share=honey_share,
            share_article=honey,
            delivery_station=station_day.delivery_station,
            amount=Decimal("1"),
            unit="KG",
            size="M",
        )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert len(result["columns"]) == 1
        column = result["columns"][0]
        assert column["base_variation_id"] == base_var.id
        assert column["base_size"] == "M"
        assert column["base_size_name"] == base_size_name
        assert column["count"] == 1
        assert [addon["share_type_short_name"] for addon in column["add_ons"]] == [
            "HONIG"
        ]
        assert column["add_ons"][0]["size"] == "M"
        assert column["add_ons"][0]["size_name"] == addon_size_name

        key = column["key"]
        rows_by_name = {row["share_article_name"]: row for row in result["rows"]}
        # Base article + add-on article both land in the SAME combined column.
        assert rows_by_name["Möhren"][key] == 3
        assert rows_by_name["Honig"][key] == 1

    def test_two_addons_form_their_own_column(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory()

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        bread_var = _addon_variation("BREAD_SHARE", "BROT", size="L")

        for variation in (base_var, honey_var, bread_var):
            share = _share(variation, delivery_day)
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, subscription=sub
            )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert len(result["columns"]) == 1
        column = result["columns"][0]
        assert column["count"] == 1
        assert {addon["share_type_short_name"] for addon in column["add_ons"]} == {
            "HONIG",
            "BROT",
        }

    def test_quantity_two_base_one_addon_splits_into_two_columns(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory()

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")

        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)
        base_sub = SubscriptionFactory(
            member=member,
            share_type_variation=base_var,
            quantity=2,
            default_delivery_station_day=station_day,
        )
        honey_sub = SubscriptionFactory(
            member=member,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day, subscription=base_sub
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=station_day, subscription=honey_sub
        )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        counts = {
            len(column["add_ons"]): column["count"] for column in result["columns"]
        }
        # One combined box (M+Honig) + one base-only box (M).
        assert counts == {1: 1, 0: 1}

    def test_diverging_amounts_across_stations_raise(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day_a = DeliveryStationDayFactory(delivery_day=delivery_day)
        station_day_b = DeliveryStationDayFactory(delivery_day=delivery_day)

        base_var = _base_variation("M")
        base_share = _share(base_var, delivery_day)
        article = ShareArticleFactory(name="Möhren")

        for station_day, amount in (
            (station_day_a, Decimal("3")),
            (station_day_b, Decimal("5")),
        ):
            member = MemberFactory()
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=base_var,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=base_share, delivery_station_day=station_day, subscription=sub
            )
            ShareContentFactory(
                share=base_share,
                share_article=article,
                delivery_station=station_day.delivery_station,
                amount=amount,
                unit="KG",
                size="M",
            )

        # No station scope → the same (article, variation) has two amounts.
        with pytest.raises(PackingAmountsDivergeAcrossStations):
            PackingListBoxesMatrixService.get_boxes_matrix(
                year=_YEAR, delivery_week=_WEEK, day_number=_DAY
            )

    def test_two_members_same_combination_accumulate_count(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)

        for _ in range(2):
            member = MemberFactory()
            base_sub = SubscriptionFactory(
                member=member,
                share_type_variation=base_var,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            honey_sub = SubscriptionFactory(
                member=member,
                share_type_variation=honey_var,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=base_share,
                delivery_station_day=station_day,
                subscription=base_sub,
            )
            ShareDeliveryFactory(
                share=honey_share,
                delivery_station_day=station_day,
                subscription=honey_sub,
            )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert len(result["columns"]) == 1
        assert result["columns"][0]["count"] == 2

    def test_orphan_addon_forms_no_base_column(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory()

        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        honey_share = _share(honey_var, delivery_day)
        honey_sub = SubscriptionFactory(
            member=member,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=station_day, subscription=honey_sub
        )
        honey = ShareArticleFactory(name="Honig")
        ShareContentFactory(
            share=honey_share,
            share_article=honey,
            delivery_station=station_day.delivery_station,
            amount=Decimal("1"),
            unit="KG",
            size="M",
        )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert len(result["columns"]) == 1
        column = result["columns"][0]
        assert column["base_variation_id"] is None
        assert column["base_size_name"] == ""
        assert column["base_share_type_id"] is None
        assert [addon["share_type_short_name"] for addon in column["add_ons"]] == [
            "HONIG"
        ]
        assert column["count"] == 1

    def test_is_packed_bulk_filters_columns(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        base_share_type = ShareTypeFactory(
            share_option="HARVEST_SHARE", is_additional_share_type=False
        )
        boxed_var = ShareTypeVariationFactory(
            share_type=base_share_type, size="M", is_packed_bulk=False
        )
        bulk_var = ShareTypeVariationFactory(
            share_type=base_share_type, size="L", is_packed_bulk=True
        )

        for variation in (boxed_var, bulk_var):
            share = _share(variation, delivery_day)
            member = MemberFactory()
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, subscription=sub
            )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY, is_packed_bulk=False
        )

        assert len(result["columns"]) == 1
        assert result["columns"][0]["base_variation_id"] == boxed_var.id

    def test_a_packing_station_keeps_its_own_articles_and_every_box(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        variation = _base_variation("M")
        share = _share(variation, delivery_day)
        for _ in range(2):
            sub = SubscriptionFactory(
                member=MemberFactory(),
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, subscription=sub
            )
        for name, packing_station in (("Möhren", 1), ("Salat", 2)):
            ShareContentFactory(
                share=share,
                share_article=ShareArticleFactory(name=name),
                delivery_station=station_day.delivery_station,
                packing_station=packing_station,
                amount=Decimal("1"),
                unit="KG",
                size="M",
            )

        def matrix(packing_station=None):
            return PackingListBoxesMatrixService.get_boxes_matrix(
                year=_YEAR,
                delivery_week=_WEEK,
                day_number=_DAY,
                packing_station=packing_station,
            )

        everything = matrix()
        at_station_two = matrix(packing_station=2)

        assert [row["share_article_name"] for row in everything["rows"]] == [
            "Möhren",
            "Salat",
        ]
        assert [row["share_article_name"] for row in at_station_two["rows"]] == [
            "Salat"
        ]
        assert at_station_two["columns"] == everything["columns"]
        assert at_station_two["columns"][0]["count"] == 2

    def test_rows_go_by_name_and_size_with_the_add_ons_articles_last(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory()
        apples = ShareArticleFactory(name="Äpfel")
        for variation, contents in (
            (
                _base_variation("M"),
                [
                    (ShareArticleFactory(name="Zwiebeln"), "M"),
                    (apples, "L"),
                    (apples, "M"),
                    (apples, "S"),
                ],
            ),
            (
                _addon_variation("HONEY_SHARE", "HONIG"),
                [(ShareArticleFactory(name="Ahornsirup"), "M")],
            ),
        ):
            share = _share(variation, delivery_day)
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, subscription=sub
            )
            for article, size in contents:
                ShareContentFactory(
                    share=share,
                    share_article=article,
                    delivery_station=station_day.delivery_station,
                    amount=Decimal("1"),
                    unit="KG",
                    size=size,
                )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert [(row["share_article_name"], row["size"]) for row in result["rows"]] == [
            ("Äpfel", "S"),
            ("Äpfel", "M"),
            ("Äpfel", "L"),
            ("Zwiebeln", "M"),
            ("Ahornsirup", "M"),
        ]

    def test_columns_tell_whether_the_base_and_each_add_on_lie_loose(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        base_share_type = ShareTypeFactory(
            share_option="HARVEST_SHARE", is_additional_share_type=False
        )
        boxed_var = ShareTypeVariationFactory(
            share_type=base_share_type, size="M", is_packed_bulk=False
        )
        loose_var = ShareTypeVariationFactory(
            share_type=base_share_type, size="L", is_packed_bulk=True
        )
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        honey_var.is_packed_bulk = True
        honey_var.save()

        boxed_member = MemberFactory()
        for member, variation in (
            (boxed_member, boxed_var),
            (boxed_member, honey_var),
            (MemberFactory(), loose_var),
        ):
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=_share(variation, delivery_day),
                delivery_station_day=station_day,
                subscription=sub,
            )

        result = PackingListBoxesMatrixService.get_station_member_matrix(
            year=_YEAR,
            delivery_week=_WEEK,
            day_number=_DAY,
            delivery_station=station_day.delivery_station_id,
        )

        by_base = {col["base_variation_id"]: col for col in result["columns"]}
        assert by_base[boxed_var.id]["base_is_packed_bulk"] is False
        assert [
            addon["is_packed_bulk"] for addon in by_base[boxed_var.id]["add_ons"]
        ] == [True]
        assert by_base[loose_var.id]["base_is_packed_bulk"] is True

    def test_base_and_addon_on_different_dsd_rows_same_station_combine(self, tenant):
        # A member's base and add-on can land on different DeliveryStationDay
        # rows of the SAME station (e.g. across a DSD succession). Grouping by
        # station (not the DSD row) still pairs them into one combination.
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station = DeliveryStationFactory()
        dsd_old = DeliveryStationDayFactory(
            delivery_station=station,
            delivery_day=delivery_day,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 6, 28),
        )
        dsd_new = DeliveryStationDayFactory(
            delivery_station=station,
            delivery_day=delivery_day,
            valid_from=datetime.date(2026, 7, 6),
        )
        member = MemberFactory()

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)
        # Subscriptions cover the queried week and use the covering DSD row.
        base_sub = SubscriptionFactory(
            member=member,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=dsd_old,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 6, 28),
        )
        honey_sub = SubscriptionFactory(
            member=member,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=dsd_old,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 6, 28),
        )
        # Base ships on the OLD DSD row, honey on the NEW one — same station,
        # different DeliveryStationDay rows.
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=dsd_old, subscription=base_sub
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=dsd_new, subscription=honey_sub
        )

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        assert len(result["columns"]) == 1
        column = result["columns"][0]
        assert column["base_variation_id"] == base_var.id
        assert [addon["share_type_short_name"] for addon in column["add_ons"]] == [
            "HONIG"
        ]

    def test_tour_scope_limits_to_tour_stations(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day_t1 = DeliveryStationDayFactory(
            delivery_day=delivery_day, tour_number=1
        )
        station_day_t2 = DeliveryStationDayFactory(
            delivery_day=delivery_day, tour_number=2
        )

        base_var = _base_variation("M")
        base_share = _share(base_var, delivery_day)
        for station_day in (station_day_t1, station_day_t2):
            member = MemberFactory()
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=base_var,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=base_share, delivery_station_day=station_day, subscription=sub
            )

        # tour=1 → only the tour-1 station's member is counted.
        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY, tour=1
        )

        assert len(result["columns"]) == 1
        assert result["columns"][0]["count"] == 1


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestBoxesMatrixBackups:
    """The article planned to replace a row's own, with its amount per box."""

    @pytest.fixture
    def station_day(self, tenant):
        return DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=_DAY)
        )

    @pytest.fixture
    def spinach(self, tenant):
        return ShareArticleFactory(name="Spinat")

    @pytest.fixture
    def chard(self, tenant):
        return ShareArticleFactory(name="Mangold")

    @staticmethod
    def _delivered_share(variation, station_days, member=None):
        """The variation's share, with one box of it at each station."""
        share = _share(variation, station_days[0].delivery_day)
        for station_day in station_days:
            subscription = SubscriptionFactory(
                member=member or MemberFactory(),
                share_type_variation=variation,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=share,
                delivery_station_day=station_day,
                subscription=subscription,
            )
        return share

    @staticmethod
    def _plan(share, station_day, article, backup, backup_amount, **fields):
        planned = {
            "amount": Decimal("0.5"),
            "unit": "KG",
            "size": "M",
            "backup_unit": "KG",
            **fields,
        }
        return ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station_day.delivery_station,
            backup_share_article=backup,
            backup_amount=(
                Decimal(backup_amount) if backup_amount is not None else None
            ),
            **planned,
        )

    @staticmethod
    def _rows(**scope):
        return PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY, **scope
        )["rows"]

    def test_a_backup_comes_with_its_amount_in_the_sizes_that_have_one(
        self, station_day, spinach, chard
    ):
        small, medium = _base_variation("S"), _base_variation("M")
        small_share = self._delivered_share(small, [station_day])
        medium_share = self._delivered_share(medium, [station_day])
        # The planning writes the article on every size and 0 where none is meant.
        self._plan(small_share, station_day, spinach, chard, "0")
        self._plan(medium_share, station_day, spinach, chard, "0.2", backup_size="L")

        (row,) = self._rows()

        assert row["backups"] == [
            {
                "share_article_id": chard.id,
                "share_article_name": "Mangold",
                "unit": "KG",
                "size": "L",
                "amounts": {f"combo_{medium.id}|": 0.2},
            }
        ]
        # The article's own amounts stay as planned.
        assert row[f"combo_{small.id}|"] == 0.5
        assert row[f"combo_{medium.id}|"] == 0.5

    @pytest.mark.parametrize(
        ("has_article", "backup_amount"),
        [(False, None), (False, "0.2"), (True, None), (True, "0")],
    )
    def test_a_row_without_a_planned_backup_has_none(
        self, station_day, spinach, chard, has_article, backup_amount
    ):
        share = self._delivered_share(_base_variation("M"), [station_day])
        backup = chard if has_article else None
        self._plan(share, station_day, spinach, backup, backup_amount)

        (row,) = self._rows()

        assert row["backups"] == []

    def test_a_size_without_the_article_has_no_backup_for_it(
        self, station_day, spinach, chard
    ):
        small, medium = _base_variation("S"), _base_variation("M")
        small_share = self._delivered_share(small, [station_day])
        medium_share = self._delivered_share(medium, [station_day])
        self._plan(small_share, station_day, spinach, chard, "0.1", amount=Decimal("0"))
        self._plan(medium_share, station_day, spinach, chard, "0.2")

        (row,) = self._rows()

        assert [backup["amounts"] for backup in row["backups"]] == [
            {f"combo_{medium.id}|": 0.2}
        ]

    def test_a_backup_without_a_unit_takes_the_articles(
        self, station_day, spinach, chard
    ):
        share = self._delivered_share(_base_variation("M"), [station_day])
        self._plan(share, station_day, spinach, chard, "0.2", backup_unit=None)

        (row,) = self._rows()

        assert [backup["unit"] for backup in row["backups"]] == ["KG"]

    def test_the_same_backup_in_base_and_add_on_is_added_up(
        self, station_day, spinach, chard
    ):
        base, add_on = _base_variation("M"), _addon_variation("HONEY_SHARE", "HONIG")
        member = MemberFactory()
        base_share = self._delivered_share(base, [station_day], member)
        add_on_share = self._delivered_share(add_on, [station_day], member)
        self._plan(base_share, station_day, spinach, chard, "0.3")
        self._plan(add_on_share, station_day, spinach, chard, "0.1")

        (row,) = self._rows()

        assert [backup["amounts"] for backup in row["backups"]] == [
            {f"combo_{base.id}|{add_on.id}": 0.4}
        ]

    def test_different_backups_in_base_and_add_on_are_told_apart(
        self, station_day, spinach, chard
    ):
        base, add_on = _base_variation("M"), _addon_variation("HONEY_SHARE", "HONIG")
        member = MemberFactory()
        base_share = self._delivered_share(base, [station_day], member)
        add_on_share = self._delivered_share(add_on, [station_day], member)
        kale = ShareArticleFactory(name="Grünkohl")
        self._plan(base_share, station_day, spinach, chard, "0.3")
        self._plan(add_on_share, station_day, spinach, kale, "0.1")

        (row,) = self._rows()

        column_key = f"combo_{base.id}|{add_on.id}"
        assert [
            (backup["share_article_name"], backup["amounts"])
            for backup in row["backups"]
        ] == [("Grünkohl", {column_key: 0.1}), ("Mangold", {column_key: 0.3})]

    def test_backups_go_by_name_and_size_one_without_a_size_last(
        self, station_day, spinach
    ):
        apples = ShareArticleFactory(name="Äpfel")
        member = MemberFactory()
        for variation, backup, backup_size in (
            (_base_variation("M"), ShareArticleFactory(name="Zwiebeln"), "M"),
            (_addon_variation("HONEY_SHARE", "HONIG"), apples, ""),
            (_addon_variation("CHICKEN_SHARE", "HUHN"), apples, "L"),
        ):
            share = self._delivered_share(variation, [station_day], member)
            self._plan(
                share, station_day, spinach, backup, "0.1", backup_size=backup_size
            )

        (row,) = self._rows()

        assert [
            (backup["share_article_name"], backup["size"]) for backup in row["backups"]
        ] == [("Äpfel", "L"), ("Äpfel", ""), ("Zwiebeln", "M")]

    @pytest.mark.parametrize(
        ("other_amount", "expected"), [("0.2", 0.2), ("0.3", None), ("0", None)]
    )
    def test_stations_that_plan_different_amounts_leave_the_amount_open(
        self, station_day, spinach, chard, other_amount, expected
    ):
        """The list itself stays: the article's own amounts agree."""
        other_station_day = DeliveryStationDayFactory(
            delivery_day=station_day.delivery_day
        )
        variation = _base_variation("M")
        share = self._delivered_share(variation, [station_day, other_station_day])
        self._plan(share, station_day, spinach, chard, "0.2")
        self._plan(share, other_station_day, spinach, chard, other_amount)
        column_key = f"combo_{variation.id}|"

        (row,) = self._rows()
        (row_of_one_station,) = self._rows(
            delivery_station=station_day.delivery_station_id
        )

        assert row[column_key] == 0.5
        assert [backup["amounts"] for backup in row["backups"]] == [
            {column_key: expected}
        ]
        assert [backup["amounts"] for backup in row_of_one_station["backups"]] == [
            {column_key: 0.2}
        ]

    def test_a_backup_stays_with_its_article_at_a_packing_station(
        self, station_day, spinach, chard
    ):
        share = self._delivered_share(_base_variation("M"), [station_day])
        self._plan(share, station_day, spinach, chard, "0.2", packing_station=2)

        assert self._rows(packing_station=1) == []
        (row,) = self._rows(packing_station=2)
        assert [backup["share_article_name"] for backup in row["backups"]] == [
            "Mangold"
        ]


@pytest.mark.django_db
class TestGetStationMemberMatrix:
    def test_member_row_carries_their_combination_quantity(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        member = MemberFactory(first_name="Anna", last_name="Müller")

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)
        base_sub = SubscriptionFactory(
            member=member,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        honey_sub = SubscriptionFactory(
            member=member,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day, subscription=base_sub
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=station_day, subscription=honey_sub
        )

        result = PackingListBoxesMatrixService.get_station_member_matrix(
            year=_YEAR,
            delivery_week=_WEEK,
            day_number=_DAY,
            delivery_station=station_day.delivery_station_id,
        )

        # One combination column (M + HONIG), one member row.
        assert len(result["columns"]) == 1
        assert len(result["rows"]) == 1
        row = result["rows"][0]
        assert row["name"]  # member name resolved
        key = result["columns"][0]["key"]
        assert row[key] == 1

    def test_two_members_two_rows_shared_columns(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        base_var = _base_variation("M")
        base_share = _share(base_var, delivery_day)

        for first_name in ("Zora", "Änne"):
            member = MemberFactory(first_name=first_name, last_name="Müller")
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=base_var,
                quantity=1,
                default_delivery_station_day=station_day,
            )
            ShareDeliveryFactory(
                share=base_share, delivery_station_day=station_day, subscription=sub
            )

        result = PackingListBoxesMatrixService.get_station_member_matrix(
            year=_YEAR,
            delivery_week=_WEEK,
            day_number=_DAY,
            delivery_station=station_day.delivery_station_id,
        )
        assert len(result["columns"]) == 1  # both members share the M column
        assert [row["name"] for row in result["rows"]] == ["Änne Müller", "Zora Müller"]
        key = result["columns"][0]["key"]
        assert all(row[key] == 1 for row in result["rows"])

    @pytest.mark.parametrize(
        "pickup_name, listed_as",
        [
            ("Rübe 7", "Rübe 7"),
            (None, "Anna Müller"),
            ("", "Anna Müller"),
            ("   ", "Anna Müller"),
        ],
    )
    def test_a_member_is_listed_under_their_pickup_name(
        self, tenant, pickup_name, listed_as
    ):
        """The list hangs at the station, so a pseudonym replaces the name."""
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        base_var = _base_variation("M")
        subscription = SubscriptionFactory(
            member=MemberFactory(
                first_name="Anna", last_name="Müller", pickup_name=pickup_name
            ),
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=_share(base_var, delivery_day),
            delivery_station_day=station_day,
            subscription=subscription,
        )

        result = PackingListBoxesMatrixService.get_station_member_matrix(
            year=_YEAR,
            delivery_week=_WEEK,
            day_number=_DAY,
            delivery_station=station_day.delivery_station_id,
        )

        assert [row["name"] for row in result["rows"]] == [listed_as]


@pytest.mark.django_db
class TestGetStationCombinationCounts:
    """Per-STATION box-combination counts for a whole delivery day — the
    DeliveryStations tour overview renders one row per station with these."""

    def test_counts_group_per_station_with_shared_columns(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day_a = DeliveryStationDayFactory(delivery_day=delivery_day)
        station_day_b = DeliveryStationDayFactory(delivery_day=delivery_day)

        base_var = _base_variation("M")
        honey_var = _addon_variation("HONEY_SHARE", "HONIG")
        base_share = _share(base_var, delivery_day)
        honey_share = _share(honey_var, delivery_day)

        # Station A: member 1 has base + honey (one combined box), member 2 has
        # a base-only box.
        member_1 = MemberFactory()
        m1_base = SubscriptionFactory(
            member=member_1,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day_a,
        )
        m1_honey = SubscriptionFactory(
            member=member_1,
            share_type_variation=honey_var,
            quantity=1,
            default_delivery_station_day=station_day_a,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day_a, subscription=m1_base
        )
        ShareDeliveryFactory(
            share=honey_share, delivery_station_day=station_day_a, subscription=m1_honey
        )

        member_2 = MemberFactory()
        m2_base = SubscriptionFactory(
            member=member_2,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day_a,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day_a, subscription=m2_base
        )

        # Station B: member 3 has a base-only box.
        member_3 = MemberFactory()
        m3_base = SubscriptionFactory(
            member=member_3,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station_day_b,
        )
        ShareDeliveryFactory(
            share=base_share, delivery_station_day=station_day_b, subscription=m3_base
        )

        columns, counts_by_station = (
            PackingListBoxesMatrixService.get_station_combination_counts(
                year=_YEAR, delivery_week=_WEEK, day_number=_DAY
            )
        )

        # Two combinations occur across the day: base+honey and base-only —
        # both stations share these column definitions.
        assert len(columns) == 2
        combo_key = next(c["key"] for c in columns if c["add_ons"])
        base_only_key = next(c["key"] for c in columns if not c["add_ons"])

        station_a = station_day_a.delivery_station_id
        station_b = station_day_b.delivery_station_id
        assert counts_by_station[station_a][combo_key] == 1
        assert counts_by_station[station_a][base_only_key] == 1
        assert counts_by_station[station_b][base_only_key] == 1
        # Station B has no combined box.
        assert combo_key not in counts_by_station[station_b]


@pytest.mark.django_db
class TestGetWeeklyCombinationMatrix:
    """The whole-week AmountShares matrix: one ROW per delivery day (or day ×
    tour / day × station), COLUMNS = the box combinations, cell = box count."""

    def test_days_as_rows_with_combination_counts(self, tenant):
        day1 = SharesDeliveryDayFactory(day_number=0)
        day2 = SharesDeliveryDayFactory(day_number=3)
        station1 = DeliveryStationDayFactory(delivery_day=day1)
        station2 = DeliveryStationDayFactory(delivery_day=day2)

        base_var = _base_variation("M")
        share1 = _share(base_var, day1)
        share2 = _share(base_var, day2)

        # Day 0: two members each take one base box → count 2.
        for _ in range(2):
            member = MemberFactory()
            sub = SubscriptionFactory(
                member=member,
                share_type_variation=base_var,
                quantity=1,
                default_delivery_station_day=station1,
            )
            ShareDeliveryFactory(
                share=share1, delivery_station_day=station1, subscription=sub
            )
        # Day 3: one member takes one base box → count 1.
        member = MemberFactory()
        sub = SubscriptionFactory(
            member=member,
            share_type_variation=base_var,
            quantity=1,
            default_delivery_station_day=station2,
        )
        ShareDeliveryFactory(
            share=share2, delivery_station_day=station2, subscription=sub
        )

        result = PackingListBoxesMatrixService.get_weekly_combination_matrix(
            year=_YEAR, delivery_week=_WEEK, mode="day"
        )

        # One combination column (the plain base box), shared across the week.
        assert len(result["columns"]) == 1
        column_key = result["columns"][0]["key"]

        # Rows are the two delivery days, ordered by day_number, each carrying
        # that day's box count in the shared column.
        rows_by_day = {row["day_number"]: row for row in result["rows"]}
        assert sorted(rows_by_day) == [0, 3]
        assert rows_by_day[0][column_key] == 2
        assert rows_by_day[3][column_key] == 1
        # Day rows are not tour/station scoped.
        assert rows_by_day[0]["tour"] is None
        assert rows_by_day[0]["delivery_station_id"] is None

    def test_stations_mode_splits_rows_per_station(self, tenant):
        day = SharesDeliveryDayFactory(day_number=0)
        station_a = DeliveryStationDayFactory(
            delivery_day=day, delivery_station__short_name="Zentrum"
        )
        station_b = DeliveryStationDayFactory(
            delivery_day=day, delivery_station__short_name="Ökohof"
        )

        base_var = _base_variation("M")
        share = _share(base_var, day)

        for station_day, member_count in ((station_a, 2), (station_b, 1)):
            for _ in range(member_count):
                member = MemberFactory()
                sub = SubscriptionFactory(
                    member=member,
                    share_type_variation=base_var,
                    quantity=1,
                    default_delivery_station_day=station_day,
                )
                ShareDeliveryFactory(
                    share=share,
                    delivery_station_day=station_day,
                    subscription=sub,
                )

        result = PackingListBoxesMatrixService.get_weekly_combination_matrix(
            year=_YEAR, delivery_week=_WEEK, mode="stations"
        )

        column_key = result["columns"][0]["key"]
        # Without a stop number the stations stand by name.
        assert [row["delivery_station_name"] for row in result["rows"]] == [
            "Ökohof",
            "Zentrum",
        ]
        rows_by_station = {row["delivery_station_id"]: row for row in result["rows"]}
        assert rows_by_station[station_a.delivery_station_id][column_key] == 2
        assert rows_by_station[station_b.delivery_station_id][column_key] == 1

    def test_tours_mode_keeps_a_legacy_tour_zero_apart_from_tour_one(self, tenant):
        """A station day stored with tour 0 before tours started at 1 reads as
        tour 0, as every other tour reader shows it — not folded into tour 1."""
        day = SharesDeliveryDayFactory(day_number=0)
        tour_one = DeliveryStationDayFactory(delivery_day=day, tour_number=1)
        legacy = DeliveryStationDayFactory(delivery_day=day)
        store_legacy_tour_number_zero(legacy)

        base_var = _base_variation("M")
        share = _share(base_var, day)
        for station_day, member_count in ((tour_one, 2), (legacy, 1)):
            for _ in range(member_count):
                sub = SubscriptionFactory(
                    member=MemberFactory(),
                    share_type_variation=base_var,
                    quantity=1,
                    default_delivery_station_day=station_day,
                )
                ShareDeliveryFactory(
                    share=share, delivery_station_day=station_day, subscription=sub
                )

        result = PackingListBoxesMatrixService.get_weekly_combination_matrix(
            year=_YEAR, delivery_week=_WEEK, mode="tours"
        )

        column_key = result["columns"][0]["key"]
        counts_by_tour = {row["tour"]: row[column_key] for row in result["rows"]}
        assert counts_by_tour == {0: 1, 1: 2}

    def test_joker_flag_swaps_shipping_for_jokered_boxes(self, tenant):
        """The joker view (``joker=True``) counts the boxes skipped via a taken
        joker; the default (shipping) view excludes them — same column, mirror
        counts. This is what the AmountShareTypeVariations joker page renders."""
        day = SharesDeliveryDayFactory(day_number=0)
        station = DeliveryStationDayFactory(delivery_day=day)
        base_var = _base_variation("M")
        share = _share(base_var, day)

        # Two members ship their box; one member jokered theirs this week.
        for joker_taken, count in ((False, 2), (True, 1)):
            for _ in range(count):
                member = MemberFactory()
                sub = SubscriptionFactory(
                    member=member,
                    share_type_variation=base_var,
                    quantity=1,
                    default_delivery_station_day=station,
                )
                ShareDeliveryFactory(
                    share=share,
                    delivery_station_day=station,
                    subscription=sub,
                    joker_taken=joker_taken,
                )

        shipping = PackingListBoxesMatrixService.get_weekly_combination_matrix(
            year=_YEAR, delivery_week=_WEEK, mode="day"
        )
        jokered = PackingListBoxesMatrixService.get_weekly_combination_matrix(
            year=_YEAR, delivery_week=_WEEK, mode="day", joker=True
        )

        # Same single base-box column in both scopes.
        column_key = shipping["columns"][0]["key"]
        assert jokered["columns"][0]["key"] == column_key

        # Shipping counts the 2 non-jokered boxes; the joker view counts the 1
        # skipped box — the jokered delivery never leaks into the shipping view.
        assert shipping["rows"][0][column_key] == 2
        assert jokered["rows"][0][column_key] == 1


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestVirtualFolding:
    """A virtual variation is folded into its physical components before box
    derivation: it packs as its component boxes (× component quantity), the
    columns are physical (never the virtual wrapper), and add-ons ride a physical
    base."""

    @staticmethod
    def _physical(weight, size):
        variation = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HARVEST_SHARE", is_additional_share_type=False
            ),
            size=size,
        )
        ShareTypeVariationTargetWeightFactory(
            share_type_variation=variation, target_weight=Decimal(weight)
        )
        return variation

    @staticmethod
    def _virtual(size, components):
        virtual = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HARVEST_SHARE_FRUIT", is_additional_share_type=False
            ),
            variation_type="virtual",
            size=size,
        )
        for physical, quantity in components:
            VirtualVariationComponent.objects.create(
                virtual_variation=virtual,
                physical_variation=physical,
                quantity=Decimal(quantity),
            )
        return virtual

    def _subscribe(self, member, variation, station_day, delivery_day, quantity=1):
        sub = SubscriptionFactory(
            member=member,
            share_type_variation=variation,
            quantity=quantity,
            default_delivery_station_day=station_day,
        )
        ShareDeliveryFactory(
            share=_share(variation, delivery_day),
            delivery_station_day=station_day,
            subscription=sub,
        )

    def test_virtual_sub_packs_as_component_boxes(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        veggie = self._physical("3.0", "M")  # heavier
        fruit = self._physical("1.0", "S")
        virtual = self._virtual("L", [(veggie, "1"), (fruit, "2")])

        self._subscribe(MemberFactory(), virtual, station_day, delivery_day)

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        by_base = {col["base_variation_id"]: col["count"] for col in result["columns"]}
        # Folded into the two physical components (× component quantity); the
        # virtual wrapper never appears as a column.
        assert virtual.pk not in by_base
        assert by_base[veggie.pk] == 1
        assert by_base[fruit.pk] == 2

    def test_addon_rides_physical_base_never_virtual(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        veggie = self._physical("3.0", "M")  # heaviest physical → primary base
        fruit = self._physical("1.0", "S")
        virtual = self._virtual("L", [(veggie, "1"), (fruit, "1")])
        honey = _addon_variation("HONEY_SHARE", "HONIG")

        member = MemberFactory()
        self._subscribe(member, virtual, station_day, delivery_day)
        self._subscribe(member, honey, station_day, delivery_day)

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        combos = {
            (col["base_variation_id"], tuple(a["variation_id"] for a in col["add_ons"]))
            for col in result["columns"]
        }
        # The add-on rides the heaviest PHYSICAL base (veggie); fruit is base-only;
        # nothing is based on the virtual wrapper.
        assert (veggie.pk, (honey.pk,)) in combos
        assert (fruit.pk, ()) in combos
        assert all(col["base_variation_id"] != virtual.pk for col in result["columns"])

    def test_the_addon_rides_the_base_heaviest_in_the_packing_week(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        veggie = self._physical("3.0", "M")
        fruit = self._physical("1.0", "S")
        # From the packing week on, fruit outweighs veggie.
        ShareTypeVariationTargetWeightFactory(
            share_type_variation=fruit,
            valid_from=datetime.date(2026, 4, 6),
            target_weight=Decimal("5.0"),
        )
        virtual = self._virtual("L", [(veggie, "1"), (fruit, "1")])
        honey = _addon_variation("HONEY_SHARE", "HONIG")
        member = MemberFactory()
        self._subscribe(member, virtual, station_day, delivery_day)
        self._subscribe(member, honey, station_day, delivery_day)

        # Packed a week ahead, while veggie is still the heavier one today.
        with time_machine.travel(datetime.datetime(2026, 3, 30, 12, 0), tick=False):
            result = PackingListBoxesMatrixService.get_boxes_matrix(
                year=_YEAR, delivery_week=_WEEK, day_number=_DAY
            )

        combos = {
            (col["base_variation_id"], tuple(a["variation_id"] for a in col["add_ons"]))
            for col in result["columns"]
        }
        assert (fruit.pk, (honey.pk,)) in combos
        assert (veggie.pk, ()) in combos

    def test_folded_virtual_box_carries_component_content(self, tenant):
        """The folded box shows the physical component's real ShareContent — the
        empty-cell virtual box is gone. (Planned content lives on the physical
        component's Share, as prod recompute materialises it, NOT on the virtual.)"""
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        veggie = self._physical("3.0", "M")
        virtual = self._virtual("L", [(veggie, "1")])

        veggie_share = _share(veggie, delivery_day)
        carrots = ShareArticleFactory(name="Möhren")
        ShareContentFactory(
            share=veggie_share,
            share_article=carrots,
            delivery_station=station_day.delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

        self._subscribe(MemberFactory(), virtual, station_day, delivery_day)

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        veggie_col = next(
            col for col in result["columns"] if col["base_variation_id"] == veggie.pk
        )
        rows_by_name = {row["share_article_name"]: row for row in result["rows"]}
        assert rows_by_name["Möhren"][veggie_col["key"]] == 5

    def test_folded_virtual_box_carries_its_components_backup(self, tenant):
        delivery_day = SharesDeliveryDayFactory(day_number=_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        veggie = self._physical("3.0", "M")
        virtual = self._virtual("L", [(veggie, "1")])
        ShareContentFactory(
            share=_share(veggie, delivery_day),
            delivery_station=station_day.delivery_station,
            backup_share_article=ShareArticleFactory(name="Mangold"),
            backup_unit="KG",
            backup_amount=Decimal("0.2"),
        )
        self._subscribe(MemberFactory(), virtual, station_day, delivery_day)

        result = PackingListBoxesMatrixService.get_boxes_matrix(
            year=_YEAR, delivery_week=_WEEK, day_number=_DAY
        )

        (row,) = result["rows"]
        assert [backup["amounts"] for backup in row["backups"]] == [
            {f"combo_{veggie.id}|": 0.2}
        ]
