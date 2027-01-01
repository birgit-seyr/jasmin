"""The label a charge schedule gives its subscription: share type and size, the
size by its name where the size has one, else by its code."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from apps.commissioning.tests.factories import (
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.payments.serializers import ChargeScheduleSerializer


@pytest.mark.django_db
class TestSubscriptionLabel:
    @pytest.mark.parametrize(
        ("size_name", "label"),
        [("", "Gemüse XL"), ("Familienkiste", "Gemüse Familienkiste")],
    )
    def test_names_the_size(self, tenant, size_name, label):
        subscription = SubscriptionFactory(
            share_type_variation=ShareTypeVariationFactory(
                share_type=ShareTypeFactory(
                    share_option="HARVEST_SHARE", name="Gemüse"
                ),
                size="XL",
                size_name=size_name,
            )
        )

        schedule = SimpleNamespace(subscription=subscription)

        assert ChargeScheduleSerializer().get_subscription_label(schedule) == label
