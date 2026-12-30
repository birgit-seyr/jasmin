"""Every endpoint that answers without a login has a rate limit of its own.

A viewset opens an action through ``RolePermissionsMixin.public_read_actions``,
and the mixin puts a visitor without a login under ``public_read``. A view that
opens itself through its permission classes has to name a ``throttle_scope``; a
missing one is silent, as DRF then applies no limit.
"""

from __future__ import annotations

from unittest import mock

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.permissions import AllowAny
from rest_framework.test import APIClient

from apps.shared.tests.test_serializer_exposure_guards import _routed_view_classes
from core.throttling import TenantScopedRateThrottle

PUBLIC_LIST = "share_type-list"


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def two_public_reads():
    rates = {**TenantScopedRateThrottle.THROTTLE_RATES, "public_read": "2/minute"}
    with mock.patch.object(TenantScopedRateThrottle, "THROTTLE_RATES", rates):
        yield


def _statuses(client: APIClient, count: int) -> list[int]:
    return [client.get(reverse(PUBLIC_LIST)).status_code for _ in range(count)]


def test_every_view_open_to_anyone_names_a_scope():
    unthrottled = sorted(
        name
        for name, view_class in _routed_view_classes().items()
        # The API documentation, which only a DEBUG server routes.
        if not view_class.__module__.startswith("drf_spectacular")
        and (
            not view_class.permission_classes
            or AllowAny in view_class.permission_classes
        )
        and not getattr(view_class, "throttle_scope", None)
        and not hasattr(view_class, "public_read_actions")
    )
    assert not unthrottled, (
        f"These views answer without a login and have no throttle_scope: {unthrottled}"
    )


@pytest.mark.django_db
class TestPublicReads:
    def test_a_visitor_without_a_login_is_limited(self, tenant, two_public_reads):
        assert _statuses(APIClient(), 3) == [200, 200, 429]

    def test_a_signed_in_user_is_not(self, api_client, two_public_reads):
        assert _statuses(api_client, 3) == [200, 200, 200]
