"""Share types, sizes and their prices keep a change history with the acting
user."""

from __future__ import annotations

from decimal import Decimal

import pytest
from auditlog.models import LogEntry

from apps.commissioning.tests.factories import (
    ShareTypeFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationGrossPriceFactory,
)


@pytest.mark.django_db
class TestShareTypeAuditlog:
    def test_a_share_type_edit_is_logged(self, tenant):
        share_type = ShareTypeFactory()
        share_type.amount_of_jokers = 4
        share_type.save()

        changes = LogEntry.objects.get_for_object(share_type).first().changes_dict
        assert "amount_of_jokers" in changes

    def test_a_size_edit_is_logged(self, tenant):
        variation = ShareTypeVariationFactory()
        variation.capacity = 42
        variation.save()

        changes = LogEntry.objects.get_for_object(variation).first().changes_dict
        assert changes["capacity"][1] == "42"

    def test_a_price_edit_is_logged(self, tenant):
        price = ShareTypeVariationGrossPriceFactory()
        price.price_per_delivery = Decimal("12.50")
        price.save()

        changes = LogEntry.objects.get_for_object(price).first().changes_dict
        assert changes["price_per_delivery"][1] == "12.50"
