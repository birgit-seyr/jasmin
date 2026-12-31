"""Deleting the last crate line of an order, a delivery note or an invoice that
holds only crates deletes the order or the document too, as deleting its last
article line does."""

from __future__ import annotations

from decimal import Decimal
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import (
    CrateContentInvoiceReseller,
    CrateDeliveryNoteContent,
    CrateOrderContent,
    DeliveryNoteReseller,
    InvoiceReseller,
    Order,
)
from apps.commissioning.tests.factories import (
    CrateFactory,
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    OrderFactory,
)


def _crate_row(model, **parent):
    return model.objects.create(
        **parent,
        crate_type=CrateFactory(),
        amount=3,
        price_per_unit=Decimal("2.50"),
        tax_rate=Decimal("19.00"),
    )


def _delete_line(api_client, basename, row, **query):
    url = reverse(f"{basename}-detail", args=[f"{row.crate_type_id}_{row.pk}"])
    return api_client.delete(f"{url}?{urlencode(query)}")


@pytest.mark.django_db
class TestDeletingTheLastCrateLine:
    def test_an_order_of_crates_alone_goes_with_it(self, api_client, tenant):
        order = OrderFactory(year=2026, delivery_week=15, day_number=2)
        row = _crate_row(CrateOrderContent, order=order)

        resp = _delete_line(
            api_client,
            "crate_contents",
            row,
            year=2026,
            delivery_week=15,
            day_number=2,
            reseller=order.reseller_id,
            order_id=order.pk,
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not Order.objects.filter(pk=order.pk).exists()

    def test_a_delivery_note_of_crates_alone_goes_with_it(self, api_client, tenant):
        delivery_note = DeliveryNoteResellerFactory()
        row = _crate_row(CrateDeliveryNoteContent, delivery_note=delivery_note)

        resp = _delete_line(
            api_client,
            "crate_delivery_note_content",
            row,
            delivery_note_id=delivery_note.pk,
            crate_type=row.crate_type_id,
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not DeliveryNoteReseller.objects.filter(pk=delivery_note.pk).exists()
        assert Order.objects.filter(pk=delivery_note.order_id).exists()

    def test_an_invoice_of_crates_alone_goes_with_it(self, api_client, tenant):
        invoice = InvoiceResellerFactory()
        row = _crate_row(CrateContentInvoiceReseller, invoice=invoice)

        resp = _delete_line(
            api_client,
            "crate_invoice_content",
            row,
            invoice_id=invoice.pk,
            crate_type=row.crate_type_id,
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not InvoiceReseller.objects.filter(pk=invoice.pk).exists()
