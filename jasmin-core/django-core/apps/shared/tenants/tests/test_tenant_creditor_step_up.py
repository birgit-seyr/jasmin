"""Step-up gate on the tenant's own SEPA creditor identity.

``TenantViewSet`` lets a tenant admin PATCH the tenant row. The IBAN and the
SEPA creditor id / name / BIC decide where SEPA collections are paid, so
changing any of them demands a fresh step-up claim, and only when a value
actually changes: the configuration autosave echoes the stored values next to
every unrelated edit, and that must not prompt.
"""

from __future__ import annotations

from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import JasminUserFactory
from apps.shared.tenants.models import Tenant

STORED_CREDITOR = {
    "iban": "CH9300762011623852957",
    "sepa_creditor_id": "CH51ZZZ12345678901",
    "sepa_creditor_name": "Stored Creditor",
    "sepa_creditor_bic": "POFICHBEXXX",
}

CHANGED_CREDITOR = {
    "iban": "DE89370400440532013000",
    "sepa_creditor_id": "DE98ZZZ09999999999",
    "sepa_creditor_name": "Other Creditor",
    "sepa_creditor_bic": "COBADEFFXXX",
}

# The "authz" logger doesn't propagate, so the report is read off mocks.
SECURITY_LOG = "apps.shared.tenants.sensitive_changes._security_log"
ALERT = "apps.shared.tenants.sensitive_changes.alert_operator"
MASKED_IBAN_CHANGE = "iban:CH •••• 2957->DE •••• 3000"


def _detail_url(tenant) -> str:
    return f"/api/tenants/tenants/{tenant.id}/"


@pytest.fixture()
def admin(tenant):
    return JasminUserFactory(roles=["admin"])


@pytest.fixture()
def admin_client(admin, tenant_host):
    client = APIClient(HTTP_HOST=tenant_host)
    client.force_authenticate(user=admin)
    return client


@pytest.fixture()
def admin_step_up_client(admin, tenant_host):
    client = APIClient(HTTP_HOST=tenant_host)
    client.force_authenticate(user=admin, token=make_step_up_token(admin))
    return client


@pytest.fixture()
def stored_creditor(tenant):
    """Give the shared test tenant a known creditor identity, then put the
    original values back so no other test sees these."""
    fields = [*STORED_CREDITOR, "phone_number", "sepa_remittance_template"]
    original = Tenant.objects.filter(pk=tenant.pk).values(*fields).get()
    Tenant.objects.filter(pk=tenant.pk).update(**STORED_CREDITOR)
    yield
    Tenant.objects.filter(pk=tenant.pk).update(**original)


def _stored(tenant, field: str):
    return Tenant.objects.values_list(field, flat=True).get(pk=tenant.pk)


def _logged_line(security_log: mock.Mock) -> str:
    message, *args = security_log.warning.call_args.args
    return message % tuple(args)


@pytest.mark.django_db
@pytest.mark.usefixtures("stored_creditor")
class TestTenantCreditorStepUp:
    @pytest.mark.parametrize("field", sorted(CHANGED_CREDITOR))
    def test_changing_a_creditor_field_without_step_up_is_refused(
        self, admin_client, tenant, field
    ):
        resp = admin_client.patch(
            _detail_url(tenant), {field: CHANGED_CREDITOR[field]}, format="json"
        )
        assert resp.status_code == 403, resp.content
        assert resp.data["code"] == "auth.step_up_required"
        assert _stored(tenant, field) == STORED_CREDITOR[field]

    @pytest.mark.parametrize("field", sorted(CHANGED_CREDITOR))
    def test_each_creditor_field_is_stored_when_sent_alone_with_step_up(
        self, admin_step_up_client, tenant, field
    ):
        resp = admin_step_up_client.patch(
            _detail_url(tenant), {field: CHANGED_CREDITOR[field]}, format="json"
        )
        assert resp.status_code == 200, resp.content
        assert _stored(tenant, field) == CHANGED_CREDITOR[field]

    def test_the_remittance_text_is_stored_without_step_up(self, admin_client, tenant):
        resp = admin_client.patch(
            _detail_url(tenant),
            {"sepa_remittance_template": "Share {month}"},
            format="json",
        )
        assert resp.status_code == 200, resp.content
        assert _stored(tenant, "sepa_remittance_template") == "Share {month}"

    def test_the_iban_is_stored_without_spaces_in_upper_case(
        self, admin_step_up_client, tenant
    ):
        resp = admin_step_up_client.patch(
            _detail_url(tenant),
            {"iban": "de89 3704 0044 0532 0130 00"},
            format="json",
        )
        assert resp.status_code == 200, resp.content
        assert _stored(tenant, "iban") == CHANGED_CREDITOR["iban"]

    def test_non_bank_change_skips_step_up(self, admin_client, tenant):
        resp = admin_client.patch(
            _detail_url(tenant), {"phone_number": "+41 44 000 00 00"}, format="json"
        )
        assert resp.status_code == 200, resp.content
        assert _stored(tenant, "phone_number") == "+41 44 000 00 00"

    def test_echoing_unchanged_creditor_values_skips_step_up(
        self, admin_client, tenant
    ):
        # The autosave shape: the whole form, bank fields unchanged, one
        # unrelated field edited.
        resp = admin_client.patch(
            _detail_url(tenant),
            {**STORED_CREDITOR, "phone_number": "+41 44 111 11 11"},
            format="json",
        )
        assert resp.status_code == 200, resp.content
        assert _stored(tenant, "phone_number") == "+41 44 111 11 11"
        assert _stored(tenant, "iban") == STORED_CREDITOR["iban"]


@pytest.mark.django_db
@pytest.mark.usefixtures("stored_creditor")
class TestTenantUpdateTrail:
    """The Tenant row is outside django-auditlog's reach, so an admin's edit
    leaves a ``tenant.updated`` line naming the actor and the changed fields —
    never the values."""

    def test_an_edit_logs_the_actor_and_the_changed_fields(
        self, admin_step_up_client, admin, tenant, caplog
    ):
        with caplog.at_level("INFO", logger="apps.shared.tenants.viewsets"):
            resp = admin_step_up_client.patch(
                _detail_url(tenant),
                {**STORED_CREDITOR, "iban": CHANGED_CREDITOR["iban"]},
                format="json",
            )

        assert resp.status_code == 200, resp.content
        lines = [r.getMessage() for r in caplog.records if "tenant.updated" in r.msg]
        assert len(lines) == 1
        assert f"actor={admin.id}" in lines[0]
        assert "fields=iban" in lines[0]
        assert CHANGED_CREDITOR["iban"] not in lines[0]

    def test_an_unchanged_autosave_logs_nothing(self, admin_client, tenant, caplog):
        with caplog.at_level("INFO", logger="apps.shared.tenants.viewsets"):
            resp = admin_client.patch(
                _detail_url(tenant), STORED_CREDITOR, format="json"
            )

        assert resp.status_code == 200, resp.content
        assert not [r for r in caplog.records if "tenant.updated" in r.msg]


@pytest.mark.django_db
@pytest.mark.usefixtures("stored_creditor")
class TestBankDetailsChangeReport:
    """A changed bank field goes to the security log and to the operator with
    its old and new value masked."""

    def test_an_iban_change_is_logged_masked_and_mailed(
        self, admin_step_up_client, admin, tenant
    ):
        with mock.patch(SECURITY_LOG) as security_log, mock.patch(ALERT) as alert:
            resp = admin_step_up_client.patch(
                _detail_url(tenant), {"iban": CHANGED_CREDITOR["iban"]}, format="json"
            )

        assert resp.status_code == 200, resp.content
        security_log.warning.assert_called_once()
        line = _logged_line(security_log)
        assert line.startswith("tenant.bank_details_changed ")
        assert f"actor={admin.id}" in line
        assert f"tenant={tenant.schema_name}" in line
        assert line.endswith(f" changes={MASKED_IBAN_CHANGE}")
        alert.assert_called_once()
        subject, message = alert.call_args.args
        assert subject == f"Bank details changed: {tenant.schema_name}"
        assert MASKED_IBAN_CHANGE in message
        for text in (line, message):
            assert STORED_CREDITOR["iban"] not in text
            assert CHANGED_CREDITOR["iban"] not in text

    def test_every_creditor_field_is_reported(self, admin_step_up_client, tenant):
        with mock.patch(SECURITY_LOG) as security_log, mock.patch(ALERT) as alert:
            resp = admin_step_up_client.patch(
                _detail_url(tenant), CHANGED_CREDITOR, format="json"
            )

        assert resp.status_code == 200, resp.content
        line = _logged_line(security_log)
        assert line.endswith(
            f" changes={MASKED_IBAN_CHANGE}; "
            "sepa_creditor_bic:POFICHBEXXX->COBADEFFXXX; "
            "sepa_creditor_id:CH •••• 8901->DE •••• 9999; "
            "sepa_creditor_name:S••••• C•••••••->O•••• C•••••••"
        )
        assert "Stored Creditor" not in line
        assert "Other Creditor" not in line
        alert.assert_called_once()

    def test_an_edit_outside_the_bank_details_reports_nothing(
        self, admin_client, tenant
    ):
        with mock.patch(SECURITY_LOG) as security_log, mock.patch(ALERT) as alert:
            resp = admin_client.patch(
                _detail_url(tenant), {"phone_number": "+41 44 222"}, format="json"
            )

        assert resp.status_code == 200, resp.content
        security_log.warning.assert_not_called()
        alert.assert_not_called()

    def test_an_unchanged_echo_reports_nothing(self, admin_client, tenant):
        with mock.patch(SECURITY_LOG) as security_log, mock.patch(ALERT) as alert:
            resp = admin_client.patch(
                _detail_url(tenant), STORED_CREDITOR, format="json"
            )

        assert resp.status_code == 200, resp.content
        security_log.warning.assert_not_called()
        alert.assert_not_called()

    def test_a_change_refused_for_lack_of_step_up_reports_nothing(
        self, admin_client, tenant
    ):
        with mock.patch(SECURITY_LOG) as security_log, mock.patch(ALERT) as alert:
            resp = admin_client.patch(
                _detail_url(tenant), {"iban": CHANGED_CREDITOR["iban"]}, format="json"
            )

        assert resp.status_code == 403, resp.content
        assert resp.data["code"] == "auth.step_up_required"
        security_log.warning.assert_not_called()
        alert.assert_not_called()
