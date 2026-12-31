"""Tests for DeliveryNoteService."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest

from apps.commissioning.models import CrateOrderContent, Offer
from apps.commissioning.services.delivery_note_service import DeliveryNoteService
from apps.commissioning.tests.factories import (
    CrateFactory,
    DeliveryNoteContentFactory,
    DeliveryNoteResellerFactory,
    JasminUserFactory,
    OfferFactory,
    OrderContentFactory,
    OrderFactory,
    ShareArticleFactory,
)
from core.errors import JasminError


# ---------------------------------------------------------------------------
# create_from_order
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateFromOrder:
    def test_creates_delivery_note_from_order(self, tenant):
        order = OrderFactory()
        OrderContentFactory(order=order)

        dn = DeliveryNoteService.create_from_order(order)

        assert dn.pk is not None
        assert dn.order == order

    def test_copies_order_contents_to_delivery_note(self, tenant):
        article = ShareArticleFactory()
        order = OrderFactory()
        OrderContentFactory(order=order, share_article=article, amount=Decimal("5.000"))
        OrderContentFactory(order=order, share_article=article, amount=Decimal("3.000"))

        dn = DeliveryNoteService.create_from_order(order)

        assert dn.items.count() == 2

    def test_copies_the_longest_offer_description(self, tenant):
        description = "x" * Offer._meta.get_field("description").max_length
        offer = OfferFactory(description=description)
        order = OrderFactory()
        OrderContentFactory(order=order, offer=offer, share_article=None)

        dn = DeliveryNoteService.create_from_order(order)

        assert dn.items.get().description == description

    def test_copies_crate_contents(self, tenant):
        from apps.commissioning.models import CrateOrderContent

        order = OrderFactory()
        OrderContentFactory(order=order)
        crate = CrateFactory()
        CrateOrderContent.objects.create(
            order=order,
            crate_type=crate,
            amount=10,
            price_per_unit=Decimal("1.00"),
            tax_rate=Decimal("19.00"),
        )

        dn = DeliveryNoteService.create_from_order(order)

        assert dn.crate_items.count() == 1

    def test_leaves_out_a_line_set_back_to_zero(self, tenant):
        order = OrderFactory()
        ordered = OrderContentFactory(order=order, amount=Decimal("5.000"))
        OrderContentFactory(order=order, amount=Decimal("0"))

        dn = DeliveryNoteService.create_from_order(order)

        assert dn.items.get().order_content == ordered

    def test_refuses_an_order_of_nothing_but_zeros(self, tenant):
        order = OrderFactory()
        OrderContentFactory(order=order, amount=Decimal("0"))

        with pytest.raises(JasminError) as refused:
            DeliveryNoteService.create_from_order(order)

        assert refused.value.code == "delivery_note.nothing_ordered"
        order.refresh_from_db()
        assert order.is_finalized is False

    def test_crates_kept_off_documents_do_not_make_up_for_the_zeros(self, tenant):
        order = OrderFactory()
        OrderContentFactory(order=order, amount=Decimal("0"))
        CrateOrderContent.objects.create(
            order=order,
            crate_type=CrateFactory(),
            amount=2,
            price_per_unit=Decimal("1.00"),
            tax_rate=Decimal("19.00"),
        )

        with (
            patch(
                "apps.commissioning.services.delivery_note_service."
                "crates_should_be_on_documents",
                return_value=False,
            ),
            pytest.raises(JasminError) as refused,
        ):
            DeliveryNoteService.create_from_order(order)

        assert refused.value.code == "delivery_note.nothing_ordered"

    def test_refuses_an_order_without_any_line(self, tenant):
        order = OrderFactory()

        with pytest.raises(JasminError) as refused:
            DeliveryNoteService.create_from_order(order)

        assert refused.value.code == "delivery_note.nothing_ordered"
        order.refresh_from_db()
        assert order.is_finalized is False

    @pytest.mark.parametrize("crates_on_documents", [True, False])
    def test_an_order_of_crates_alone_needs_crates_on_documents(
        self, tenant, crates_on_documents
    ):
        order = OrderFactory()
        CrateOrderContent.objects.create(
            order=order,
            crate_type=CrateFactory(),
            amount=2,
            price_per_unit=Decimal("1.00"),
            tax_rate=Decimal("19.00"),
        )

        with patch(
            "apps.commissioning.services.delivery_note_service."
            "crates_should_be_on_documents",
            return_value=crates_on_documents,
        ):
            if crates_on_documents:
                dn = DeliveryNoteService.create_from_order(order)
                assert dn.crate_items.get().amount == 2
            else:
                with pytest.raises(JasminError) as refused:
                    DeliveryNoteService.create_from_order(order)
                assert refused.value.code == "delivery_note.nothing_ordered"

        order.refresh_from_db()
        assert order.is_finalized is crates_on_documents

    def test_finalizes_order_on_creation(self, tenant):
        order = OrderFactory()
        OrderContentFactory(order=order)

        DeliveryNoteService.create_from_order(order)

        order.refresh_from_db()
        assert order.is_finalized is True

    def test_raises_if_delivery_note_already_exists(self, tenant):
        order = OrderFactory()
        OrderContentFactory(order=order)
        DeliveryNoteService.create_from_order(order)

        with pytest.raises(JasminError, match="already exists"):
            DeliveryNoteService.create_from_order(order)


# ---------------------------------------------------------------------------
# finalize_delivery_note
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestFinalizeDeliveryNote:
    def test_finalizes_successfully(self, tenant):
        user = JasminUserFactory()
        dn = DeliveryNoteResellerFactory()
        DeliveryNoteContentFactory(delivery_note=dn)

        result = DeliveryNoteService.finalize_delivery_note(dn, user=user)

        assert result is True
        dn.refresh_from_db()
        assert dn.is_finalized is True

    def test_raises_if_already_finalized(self, tenant):
        user = JasminUserFactory()
        dn = DeliveryNoteResellerFactory()
        DeliveryNoteContentFactory(delivery_note=dn)
        dn.finalize(user=user)

        with pytest.raises(JasminError, match="already finalized"):
            DeliveryNoteService.finalize_delivery_note(dn, user=user)

    def test_raises_if_no_items(self, tenant):
        dn = DeliveryNoteResellerFactory()

        with pytest.raises(JasminError, match="no items"):
            DeliveryNoteService.finalize_delivery_note(dn)
