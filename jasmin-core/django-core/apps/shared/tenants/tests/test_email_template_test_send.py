"""Who an email template's test send may go to, and how often.

The template's body is the admin's to write, so the endpoint holds the same
recipient rule as the SMTP test send: the caller's own address or the tenant's
contact address, never anyone else's. The two also share one limit a minute.
"""

from __future__ import annotations

from unittest import mock

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import JasminUserFactory
from apps.shared.tenants.email_service import EmailService
from apps.shared.tenants.models import Tenant

URL = reverse(
    "email-template-test-send", kwargs={"slug": "commissioning.member_cancelled"}
)


@pytest.fixture()
def admin(tenant):
    return JasminUserFactory(roles=["admin"])


@pytest.fixture()
def admin_client(admin, tenant_host):
    # The test sends are throttled per tenant through the cache.
    cache.clear()
    client = APIClient(HTTP_HOST=tenant_host)
    client.force_authenticate(user=admin)
    yield client
    cache.clear()


@pytest.fixture()
def send_email():
    with mock.patch.object(
        EmailService, "send_email", autospec=True, return_value=True
    ) as send:
        yield send


@pytest.mark.django_db
class TestEmailTemplateTestSendRecipient:
    def test_without_a_recipient_it_goes_to_the_caller(
        self, admin_client, admin, send_email
    ):
        resp = admin_client.post(URL, {}, format="json")

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert send_email.call_args.kwargs["to_emails"] == [admin.email]

    def test_the_callers_own_address_is_allowed_in_any_case(
        self, admin_client, admin, send_email
    ):
        resp = admin_client.post(URL, {"recipient": admin.email.upper()}, format="json")

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert send_email.called

    def test_the_tenants_contact_address_is_allowed(
        self, admin_client, tenant, send_email
    ):
        Tenant.objects.filter(pk=tenant.pk).update(email="kontakt@example.org")

        resp = admin_client.post(
            URL, {"recipient": "kontakt@example.org"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert send_email.call_args.kwargs["to_emails"] == ["kontakt@example.org"]

    def test_any_other_address_is_refused_and_nothing_is_sent(
        self, admin_client, send_email
    ):
        resp = admin_client.post(
            URL, {"recipient": "victim@example.com"}, format="json"
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "email_config.test_recipient_not_allowed"
        assert not send_email.called


@pytest.mark.django_db
class TestEmailTemplateTestSendLimit:
    def test_five_a_minute_together_with_the_email_settings_test(
        self, admin_client, admin, send_email
    ):
        allowed = [admin_client.post(URL, {}, format="json") for _ in range(5)]

        refused = admin_client.post(URL, {}, format="json")
        mail_server_test = admin_client.post(
            reverse("tenant_email_config-test-email"),
            {"to_email": admin.email},
            format="json",
        )

        assert [resp.status_code for resp in allowed] == [status.HTTP_200_OK] * 5
        for resp in (refused, mail_server_test):
            assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
            assert resp.headers["Retry-After"]
        assert send_email.call_count == 5
        # Only the test sends are limited.
        templates = admin_client.get(reverse("email-template-list"))
        assert templates.status_code == status.HTTP_200_OK
