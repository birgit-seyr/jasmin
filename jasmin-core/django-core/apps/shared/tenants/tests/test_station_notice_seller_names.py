"""``TenantSettings.show_seller_name_on_station_notices``: whether the station
notices name the supplier of a bought-in article, apart from whether the member
pages do. Its migration starts it on the member pages' value.
"""

from __future__ import annotations

import datetime
import importlib

import pytest
from django.apps import apps as django_apps
from django.utils import timezone

from apps.shared.tenants.models import TenantSettings

MEMBER_PAGES = "show_seller_name_of_share_article_in_share_for_member_on_page"
STATION_NOTICES = "show_seller_name_on_station_notices"

migration = importlib.import_module(
    "apps.shared.tenants.migrations."
    "0036_tenantsettings_show_seller_name_on_station_notices"
)


@pytest.mark.django_db
class TestSellerNamesOnStationNotices:
    def test_is_on_by_default(self):
        assert TenantSettings().show_seller_name_on_station_notices is True

    def test_switching_it_off_leaves_the_member_pages_setting_on(
        self, api_client, tenant
    ):
        response = api_client.put(
            f"/api/tenants/settings/update_current_settings/?tenant_id={tenant.id}",
            {"settings": {MEMBER_PAGES: True, STATION_NOTICES: False}},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert response.data["settings"][STATION_NOTICES] is False
        assert response.data["settings"][MEMBER_PAGES] is True


@pytest.mark.django_db
class TestMigrationCopiesTheMemberPagesSetting:
    @pytest.mark.parametrize(
        ("closed_value", "current_value"), [(True, False), (False, True)]
    )
    def test_every_version_takes_its_own_value(
        self, tenant, closed_value, current_value
    ):
        TenantSettings.objects.filter(tenant=tenant).delete()
        changed_at = timezone.now() - datetime.timedelta(days=30)
        # Both start on the new column's default, as after adding it.
        closed = TenantSettings.objects.create(
            tenant=tenant,
            valid_from=changed_at - datetime.timedelta(days=365),
            valid_until=changed_at,
            show_seller_name_of_share_article_in_share_for_member_on_page=closed_value,
        )
        current = TenantSettings.objects.create(
            tenant=tenant,
            valid_from=changed_at,
            show_seller_name_of_share_article_in_share_for_member_on_page=current_value,
        )

        migration.copy_from_the_member_pages_setting(django_apps, None)

        closed.refresh_from_db()
        current.refresh_from_db()
        assert closed.show_seller_name_on_station_notices is closed_value
        assert current.show_seller_name_on_station_notices is current_value
