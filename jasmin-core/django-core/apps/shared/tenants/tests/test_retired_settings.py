"""Retired tenant settings: gone from the database and the API, accepted and
ignored on write.

``require_admin_approval_for_gdpr_deletion`` (every deletion request waits for
an admin's approval anyway), ``uses_pledge_round``,
``allows_share_type_variation_change`` and ``max_share_type_variation_changes``
(nothing reads them) and the tenant-wide Skonto (a reseller's Skonto is its
own) have neither a model field nor a column. A frontend built before the
retirement echoes them back on every autosave, so a write carrying them must
still save what else it changes.

``Tenant.days_until_payment_due`` (nothing reads it) is gone as well.
"""

from __future__ import annotations

import datetime

import pytest
from django.db import connection
from django.utils import timezone

from apps.shared.tenants.models import Tenant, TenantSettings

# Each retired setting with a value an old frontend might echo back.
RETIRED_ECHO = {
    "require_admin_approval_for_gdpr_deletion": False,
    "uses_pledge_round": True,
    "allows_share_type_variation_change": True,
    "max_share_type_variation_changes": 3,
    "early_payment_discount_percent": 2.0,
    "early_payment_discount_days": 10,
}
RETIRED = tuple(RETIRED_ECHO)


def _ensure_settings(tenant) -> TenantSettings:
    settings, _ = TenantSettings.objects.get_or_create(
        tenant=tenant,
        valid_until=None,
        defaults={"valid_from": timezone.now() - datetime.timedelta(days=365)},
    )
    return settings


def _put(api_client, tenant, settings_payload):
    return api_client.put(
        f"/api/tenants/settings/update_current_settings/?tenant_id={tenant.id}",
        {"settings": settings_payload},
        format="json",
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("model", "retired"),
    [(TenantSettings, RETIRED), (Tenant, ("days_until_payment_due",))],
)
def test_retired_columns_are_gone(model, retired):
    with connection.cursor() as cursor:
        columns = {
            column.name
            for column in connection.introspection.get_table_description(
                cursor, model._meta.db_table
            )
        }

    assert {field.column for field in model._meta.concrete_fields} <= columns
    assert columns.isdisjoint(retired)


@pytest.mark.django_db
class TestRetiredSettingsOnWrite:
    def test_write_carrying_retired_keys_saves_the_other_changes(
        self, api_client, tenant
    ):
        current = _ensure_settings(tenant)
        new_terms = 21 if current.payment_terms_reseller_in_days != 21 else 22

        resp = _put(
            api_client,
            tenant,
            {"payment_terms_reseller_in_days": new_terms, **RETIRED_ECHO},
        )

        assert resp.status_code == 200, resp.data
        assert resp.data["settings"]["payment_terms_reseller_in_days"] == new_terms
        for key in RETIRED:
            assert key not in resp.data["settings"]


@pytest.mark.django_db
def test_settings_list_leaves_the_retired_settings_out(api_client, tenant):
    _ensure_settings(tenant)

    resp = api_client.get("/api/tenants/settings/")

    assert resp.status_code == 200
    assert resp.data
    for key in RETIRED:
        assert key not in resp.data[0]
