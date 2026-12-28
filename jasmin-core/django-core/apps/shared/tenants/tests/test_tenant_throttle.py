"""``TenantScopedRateThrottle`` namespaces each scope's cache bucket by
schema so a shared egress IP can't burn one tenant's login/register limit and
429 another tenant's users through the shared Redis cache.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from django.db import connection
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import ScopedRateThrottle

from apps.shared.request_utils import rate_limit_address
from core.throttling import TenantScopedRateThrottle


@pytest.mark.django_db
class TestTenantScopedRateThrottle:
    def test_cache_key_is_prefixed_with_current_schema(self, tenant):
        throttle = TenantScopedRateThrottle()
        with patch.object(
            ScopedRateThrottle, "get_cache_key", return_value="throttle_login_1.2.3.4"
        ):
            key = throttle.get_cache_key(request=None, view=None)

        # Same IP + scope resolves to a DIFFERENT bucket per tenant schema.
        assert key == f"{connection.schema_name}:throttle_login_1.2.3.4"
        assert connection.schema_name  # not the empty-prefix degenerate case

    def test_none_key_passes_through(self, tenant):
        """When the base returns None (unscoped view), stay None — don't
        fabricate a ``schema:None`` bucket."""
        throttle = TenantScopedRateThrottle()
        with patch.object(ScopedRateThrottle, "get_cache_key", return_value=None):
            assert throttle.get_cache_key(request=None, view=None) is None

    def test_an_ipv6_client_is_counted_under_its_64(self):
        throttle = TenantScopedRateThrottle()
        factory = APIRequestFactory()
        first = factory.get("/", REMOTE_ADDR="2001:db8:12:34::1")
        second = factory.get("/", REMOTE_ADDR="2001:db8:12:34:a:b:c:d")
        elsewhere = factory.get("/", REMOTE_ADDR="2001:db8:12:35::1")

        assert throttle.get_ident(first) == "2001:db8:12:34::"
        assert throttle.get_ident(second) == throttle.get_ident(first)
        assert throttle.get_ident(elsewhere) != throttle.get_ident(first)


class TestRateLimitAddress:
    @pytest.mark.parametrize(
        ("address", "counted_under"),
        [
            ("198.51.100.23", "198.51.100.23"),
            ("2001:db8:12:34:a:b:c:d", "2001:db8:12:34::"),
            ("2001:db8::1", "2001:db8::"),
            # An IPv4 client written as IPv6 stays one client.
            ("::ffff:198.51.100.23", "::ffff:198.51.100.23"),
            ("", ""),
            ("not-an-address", "not-an-address"),
        ],
    )
    def test_only_an_ipv6_address_is_reduced_to_its_network(
        self, address, counted_under
    ):
        assert rate_limit_address(address) == counted_under
