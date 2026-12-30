"""An order line's note is copied from its planned amounts to the other rows of
its slot, and nothing links a copy to the customer. The erasure finds the copies
by the text of the customer's own order line, and the notes on purchases by
their supplier; every other note stays.
"""

from __future__ import annotations

from collections import Counter

import pytest

from apps.commissioning.constants import PURCHASE_DAY
from apps.commissioning.models import OrderContent, Reseller
from apps.commissioning.tests.factories import (
    AdditionalTheoreticalCleanAmountFactory,
    AdditionalTheoreticalHarvestFactory,
    AdditionalTheoreticalPurchaseFactory,
    AdditionalTheoreticalWashAmountFactory,
    HarvestFactory,
    MovementShareArticleFactory,
    OrderContentFactory,
    OrderFactory,
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    TheoreticalCleanAmountFactory,
    TheoreticalHarvestFactory,
    TheoreticalPurchaseFactory,
    TheoreticalWashAmountFactory,
)
from apps.gdpr.services import GDPRService
from apps.gdpr.services.reseller_notes import clear_reseller_document_notes
from apps.gdpr.services.subjects import ErasureSubject

NOTE = "bei Huber abgeben"


def _planned(article, note=NOTE, share_content=None, order_content=None):
    """The planned harvest, purchase, washing and cleaning amount of a line."""
    return [
        factory(
            share_article=article,
            day_number=PURCHASE_DAY,
            share_content=share_content,
            order_content=order_content,
            note=note,
        )
        for factory in (
            TheoreticalHarvestFactory,
            TheoreticalPurchaseFactory,
            TheoreticalWashAmountFactory,
            TheoreticalCleanAmountFactory,
        )
    ]


def _order_line(reseller, article, note=NOTE, planned_note=NOTE):
    line = OrderContentFactory(
        order=OrderFactory(reseller=reseller), share_article=article, note=note
    )
    return [line, *_planned(article, note=planned_note, order_content=line)]


def _copies(article, note=NOTE, **slot):
    """The documented and additional rows of a slot, all with ``note``."""
    fields = {
        "share_article": article,
        "day_number": PURCHASE_DAY,
        "note": note,
        **slot,
    }
    harvest = HarvestFactory(amount=20, **fields)
    purchase = PurchaseFactory(amount=20, **fields)
    return [
        harvest,
        purchase,
        MovementShareArticleFactory(harvest=harvest, share_article=article, note=note),
        MovementShareArticleFactory(
            purchase=purchase,
            movement_type="PURCHASE",
            share_article=article,
            note=note,
        ),
        AdditionalTheoreticalHarvestFactory(**fields),
        AdditionalTheoreticalPurchaseFactory(**fields),
        AdditionalTheoreticalWashAmountFactory(**fields),
        AdditionalTheoreticalCleanAmountFactory(**fields),
    ]


def _assert_notes(rows, note):
    for row in rows:
        row.refresh_from_db()
        assert row.note == note, row._meta.label


@pytest.mark.django_db
class TestCopiesOfAnOrderLinesNote:
    @pytest.mark.parametrize("share_note", [None, "", "Beet 3"])
    def test_every_copy_on_the_slot_is_cleared_and_the_amounts_stay(
        self, tenant, share_note
    ):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        share_line = ShareContentFactory(share_article=article, note=share_note)
        rows = [
            *_order_line(reseller, article),
            *_planned(article, share_content=share_line),
            *_copies(article),
        ]
        amounts = [row.amount for row in rows]

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(rows, None)
        assert [row.amount for row in rows] == amounts
        _assert_notes([share_line], share_note)

    def test_another_text_on_the_slot_stays(self, tenant):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        _order_line(reseller, article)
        others = _copies(article, note="Beet 3")

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(others, "Beet 3")

    @pytest.mark.parametrize(
        "other_slot",
        [
            {"day_number": PURCHASE_DAY + 1},
            {"unit": "PCS"},
            {"size": "L"},
            {"delivery_week": 16},
            {"year": 2025},
        ],
        ids=["day", "unit", "size", "week", "year"],
    )
    def test_the_same_text_on_another_slot_stays(self, tenant, other_slot):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        _order_line(reseller, article)
        others = _copies(article, **other_slot)

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(others, NOTE)

    def test_the_same_text_on_another_article_stays(self, tenant):
        reseller = ResellerFactory()
        _order_line(reseller, ShareArticleFactory())
        others = _copies(ShareArticleFactory())

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(others, NOTE)

    def test_a_text_a_share_line_of_the_slot_carries_too_stays(self, tenant):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        own = _order_line(reseller, article)
        share_line = ShareContentFactory(share_article=article, note=NOTE)
        shared = [
            share_line,
            *_planned(article, share_content=share_line),
            *_copies(article),
        ]

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(own, None)
        _assert_notes(shared, NOTE)

    def test_a_text_of_two_customers_goes_with_the_second(self, tenant):
        first, second = ResellerFactory(), ResellerFactory()
        article = ShareArticleFactory()
        of_first = _order_line(first, article)
        of_second = _order_line(second, article)
        copies = _copies(article)

        GDPRService._anonymize_reseller(first)

        _assert_notes(of_first, None)
        _assert_notes([*of_second, *copies], NOTE)

        GDPRService._anonymize_reseller(second)

        _assert_notes([*of_second, *copies], None)

    def test_the_offices_hint_over_the_orders_row_stays_on_the_others(self, tenant):
        """A list save writes the office's text to every row of the slot, the
        planned rows of the order line included."""
        reseller, article = ResellerFactory(), ShareArticleFactory()
        own = _order_line(reseller, article, planned_note="Beet 3")
        share_line = ShareContentFactory(share_article=article)
        others = [
            *_planned(article, note="Beet 3", share_content=share_line),
            *_copies(article, note="Beet 3"),
        ]

        GDPRService._anonymize_reseller(reseller)

        _assert_notes(own, None)
        _assert_notes(others, "Beet 3")

    def test_the_note_of_a_stock_count_stays(self, tenant):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        _order_line(reseller, article)
        count = MovementShareArticleFactory(
            movement_type="INVENTORY", share_article=article, note=NOTE
        )

        GDPRService._anonymize_reseller(reseller)

        _assert_notes([count], NOTE)

    def test_the_preview_counts_what_is_cleared(self, tenant):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        rows = [*_order_line(reseller, article), *_copies(article)]
        _copies(ShareArticleFactory())

        preview = GDPRService.preview_subject_deletion(
            ErasureSubject.of_reseller(reseller)
        )
        GDPRService._anonymize_reseller(reseller)

        _assert_notes(rows, None)
        cleared = dict(Counter(row._meta.label for row in rows))
        counted = {entry["model"]: entry["row_count"] for entry in preview["models"]}
        assert {label: counted.get(label) for label in cleared} == cleared

    def test_a_second_run_finds_nothing(self, tenant):
        reseller, article = ResellerFactory(), ShareArticleFactory()
        rows = [*_order_line(reseller, article), *_copies(article)]
        itself = Reseller.objects.filter(pk=reseller.pk)

        assert clear_reseller_document_notes(itself, itself) == len(rows)
        assert clear_reseller_document_notes(itself, itself) == 0


def _purchases(article, seller):
    """A purchase with its stock movement, an additional and a planned one."""
    fields = {
        "share_article": article,
        "day_number": PURCHASE_DAY,
        "seller": seller,
        "note": "Frau Huber anrufen",
    }
    purchase = PurchaseFactory(amount=20, **fields)
    return [
        purchase,
        MovementShareArticleFactory(
            purchase=purchase,
            movement_type="PURCHASE",
            share_article=article,
            note=fields["note"],
        ),
        AdditionalTheoreticalPurchaseFactory(**fields),
        TheoreticalPurchaseFactory(share_content=None, **fields),
    ]


@pytest.mark.django_db
class TestNotesOnPurchases:
    def test_those_from_the_supplier_are_cleared_and_the_others_stay(self, tenant):
        supplier, other = ResellerFactory(), ResellerFactory()
        article = ShareArticleFactory(is_purchased=True)
        cleared = _purchases(article, supplier)
        kept = [*_purchases(article, other), *_purchases(article, None)]

        GDPRService._anonymize_reseller(supplier)

        _assert_notes(cleared, None)
        _assert_notes(kept, "Frau Huber anrufen")

    def test_a_planned_purchase_keeps_the_text_of_its_share_line(self, tenant):
        supplier = ResellerFactory()
        article = ShareArticleFactory(is_purchased=True)
        share_line = ShareContentFactory(share_article=article, note="nur Bio")
        same, own = (
            TheoreticalPurchaseFactory(
                share_article=article,
                day_number=PURCHASE_DAY,
                share_content=share_line,
                seller=supplier,
                note=note,
            )
            for note in ("nur Bio", "Frau Huber anrufen")
        )

        GDPRService._anonymize_reseller(supplier)

        _assert_notes([share_line, same], "nur Bio")
        _assert_notes([own], None)

    def test_clearing_a_customers_notes_leaves_the_purchases_from_it(self, tenant):
        """The two roles are told apart: a row back in use as a supplier only
        keeps its new purchase notes."""
        reseller, article = ResellerFactory(), ShareArticleFactory()
        own = _order_line(reseller, article)
        purchases = _purchases(ShareArticleFactory(is_purchased=True), reseller)

        clear_reseller_document_notes(
            customers=Reseller.objects.filter(pk=reseller.pk),
            suppliers=Reseller.objects.none(),
        )

        assert OrderContent.objects.get(pk=own[0].pk).note is None
        _assert_notes(purchases, "Frau Huber anrufen")
