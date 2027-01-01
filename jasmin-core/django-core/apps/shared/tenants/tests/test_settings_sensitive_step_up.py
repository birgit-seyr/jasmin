"""Step-up gate on high-impact tenant-settings changes.

``TenantSettingsViewSet.update_current_settings`` lets any office user
rewrite tenant config. Changing the billing / SEPA / tax fields or the
onboarding mode is high-impact, so those specific fields demand a fresh
step-up claim — and only when the value actually changes (echoing the
current value is a no-op and must not prompt). A plain office session may
still change benign fields unprompted.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest import mock

import pytest
from django.utils import timezone

from apps.commissioning.tests.conftest import make_step_up_token
from apps.shared.tenants.models import TenantSettings


def _update(api_client, tenant, **settings_kwargs):
    return api_client.put(
        f"/api/tenants/settings/update_current_settings/?tenant_id={tenant.id}",
        {"settings": settings_kwargs},
        format="json",
    )


def _current_collection_day(tenant) -> int:
    current = TenantSettings.get_current_settings(tenant=tenant)
    if current is not None:
        return current.sepa_collection_day_of_month
    return TenantSettings._meta.get_field("sepa_collection_day_of_month").get_default()


STORED = {
    "default_tax_rate_crates": Decimal("19.00"),
    "sepa_collection_day_of_month": 5,
    "onboarding_mode": False,
}


def _store_settings(tenant) -> None:
    """The tenant's open settings row, holding ``STORED``."""
    TenantSettings.objects.update_or_create(
        tenant=tenant,
        valid_until=None,
        defaults=STORED,
        create_defaults={
            "valid_from": timezone.now() - datetime.timedelta(days=365),
            **STORED,
        },
    )


@pytest.mark.django_db
class TestSensitiveSettingsStepUp:
    def test_change_sepa_collection_day_without_step_up_is_refused(
        self, api_client, tenant
    ):
        """Refused before any settings version is written."""
        new_day = 15 if _current_collection_day(tenant) != 15 else 16
        resp = _update(api_client, tenant, sepa_collection_day_of_month=new_day)
        assert resp.status_code == 403
        assert resp.data["code"] == "auth.step_up_required"

    def test_change_sepa_collection_day_with_step_up_succeeds(
        self, api_client, user, tenant
    ):
        previous_day = _current_collection_day(tenant)
        new_day = 15 if previous_day != 15 else 16
        api_client.force_authenticate(user=user, token=make_step_up_token(user))
        try:
            resp = _update(api_client, tenant, sepa_collection_day_of_month=new_day)
            assert resp.status_code == 200
            assert resp.data["settings"]["sepa_collection_day_of_month"] == new_day
        finally:
            # The test_pytest tenant is session-scoped and these writes persist
            # across tests; put the previous day back.
            current = TenantSettings.get_current_settings(tenant=tenant)
            if current is not None:
                current.sepa_collection_day_of_month = previous_day
                current.save(update_fields=["sepa_collection_day_of_month"])

    def test_non_sensitive_change_skips_step_up(self, api_client, tenant):
        # ``payment_terms_reseller_in_days`` is not step-up-sensitive, so a
        # plain office session (no step-up claim) changes it unprompted.
        resp = _update(api_client, tenant, payment_terms_reseller_in_days=30)
        assert resp.status_code == 200

    def test_echoing_unchanged_sensitive_value_skips_step_up(self, api_client, tenant):
        # Resending the CURRENT collection day is a no-op — the step-up gate
        # fires only on an actual change, so this passes without a step-up
        # claim.
        resp = _update(
            api_client,
            tenant,
            sepa_collection_day_of_month=_current_collection_day(tenant),
        )
        assert resp.status_code == 200


@pytest.mark.django_db
class TestValuesAreComparedAsTheFieldStoresThem:
    """An older bundle sends the whole settings row back, its numbers as numbers
    or as text."""

    @pytest.mark.parametrize(
        ("field", "echoed"),
        [
            ("default_tax_rate_crates", 19),
            ("default_tax_rate_crates", 19.0),
            ("default_tax_rate_crates", "19"),
            ("default_tax_rate_crates", "19.0"),
            ("default_tax_rate_crates", "19.00"),
            ("sepa_collection_day_of_month", "5"),
            ("onboarding_mode", 0),
            ("onboarding_mode", "False"),
        ],
    )
    def test_the_stored_value_in_another_notation_is_no_change(
        self, api_client, tenant, field, echoed
    ):
        _store_settings(tenant)

        resp = _update(
            api_client, tenant, payment_terms_reseller_in_days=33, **{field: echoed}
        )

        assert resp.status_code == 200, resp.data
        current = TenantSettings.objects.get(tenant=tenant, valid_until=None)
        assert current.payment_terms_reseller_in_days == 33
        assert getattr(current, field) == STORED[field]

    @pytest.mark.parametrize(
        ("field", "changed"),
        [
            ("default_tax_rate_crates", 19.5),
            ("default_tax_rate_crates", "19.01"),
            ("default_tax_rate_crates", None),
            ("sepa_collection_day_of_month", "6"),
            ("onboarding_mode", "True"),
        ],
    )
    def test_another_value_still_needs_the_password(
        self, api_client, tenant, field, changed
    ):
        _store_settings(tenant)

        resp = _update(api_client, tenant, **{field: changed})

        assert resp.status_code == 403
        assert resp.data["code"] == "auth.step_up_required"
        current = TenantSettings.objects.get(tenant=tenant, valid_until=None)
        assert getattr(current, field) == STORED[field]

    def test_a_value_the_field_cannot_take_is_a_change_and_refused(
        self, api_client, user, tenant
    ):
        _store_settings(tenant)

        without_step_up = _update(api_client, tenant, default_tax_rate_crates="abc")
        api_client.force_authenticate(user=user, token=make_step_up_token(user))
        with_step_up = _update(api_client, tenant, default_tax_rate_crates="abc")

        assert without_step_up.status_code == 403
        assert with_step_up.status_code == 400
        assert with_step_up.data["code"] == "tenant_settings.invalid_value"
        current = TenantSettings.objects.get(tenant=tenant, valid_until=None)
        assert current.default_tax_rate_crates == STORED["default_tax_rate_crates"]


@pytest.mark.django_db
class TestSensitiveChangesReachTheSecurityLog:
    def test_a_change_is_logged_as_a_warning_with_both_values(
        self, api_client, user, tenant
    ):
        _store_settings(tenant)
        api_client.force_authenticate(user=user, token=make_step_up_token(user))

        with mock.patch("apps.shared.tenants.viewsets._security_log") as security_log:
            resp = _update(api_client, tenant, sepa_collection_day_of_month=6)

        assert resp.status_code == 200, resp.data
        security_log.warning.assert_called_once()
        message, *args = security_log.warning.call_args.args
        line = message % tuple(args)
        assert line.startswith(f"tenant_settings.sensitive_changed actor={user.pk} ")
        assert line.endswith("changes=sepa_collection_day_of_month:5->6")

    def test_an_unchanged_value_logs_nothing(self, api_client, tenant):
        _store_settings(tenant)

        with mock.patch("apps.shared.tenants.viewsets._security_log") as security_log:
            resp = _update(api_client, tenant, sepa_collection_day_of_month=5)

        assert resp.status_code == 200, resp.data
        security_log.warning.assert_not_called()
