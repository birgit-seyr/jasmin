"""The email to the holder of an office, management or admin login after each
sign-in to it."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from django.template.loader import render_to_string
from django_otp.oath import totp
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.test import APIClient

from apps.accounts.models import TwoFactorDevice
from apps.accounts.services import two_factor_service
from apps.authz.roles import Role
from apps.commissioning.tests.factories import JasminUserFactory
from apps.notifications.registry import get_spec

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("email_config")]

PASSWORD = "Notice!Pass42xyz"
IP_ADDRESS = "203.0.113.7"


@pytest.fixture(autouse=True)
def queued_emails():
    with patch("apps.accounts.tasks.send_sign_in_email") as queued:
        yield queued


def _user(roles, **kwargs):
    user = JasminUserFactory(roles=roles, **kwargs)
    user.set_password(PASSWORD)
    user.save(update_fields=["password"])
    return user


def _login(client, user, password=PASSWORD):
    return client.post(
        "/api/auth/login/", {"email": user.email, "password": password}, format="json"
    )


def _code(device):
    return format(totp(device.bin_key, step=device.step, digits=device.digits), "06d")


class TestSignInNotice:
    @pytest.mark.parametrize("role", [Role.OFFICE, Role.MANAGEMENT, Role.ADMIN])
    def test_a_password_sign_in_queues_one_notice(self, tenant, queued_emails, role):
        user = _user([role], first_name="Maria", user_language="en")

        response = _login(APIClient(REMOTE_ADDR=IP_ADDRESS), user)

        assert response.status_code == 200, response.data
        assert queued_emails.call_count == 1
        sent = queued_emails.call_args.kwargs
        assert sent["schema_name"] == tenant.schema_name
        assert sent["slug"] == "accounts.signed_in"
        assert sent["to_emails"] == [user.email]
        assert sent["language"] == "en"
        assert sent["context"]["user"] == {"first_name": "Maria"}
        assert sent["context"]["ip_address"] == IP_ADDRESS
        assert sent["context"]["signed_in_at"]

    @pytest.mark.parametrize(
        "roles", [[Role.MEMBER], [Role.CUSTOMER], [Role.STAFF], [Role.GARDENER], []]
    )
    def test_other_logins_get_none(self, tenant, queued_emails, roles):
        assert _login(APIClient(), _user(roles)).status_code == 200
        assert not queued_emails.called

    @pytest.mark.parametrize("has_config_row", [True, False])
    def test_a_farm_without_a_mail_server_sends_none(
        self, tenant, queued_emails, email_config, has_config_row
    ):
        if has_config_row:
            email_config.smtp_host = ""
            email_config.save(update_fields=["smtp_host"])
        else:
            email_config.delete()

        assert _login(APIClient(), _user([Role.OFFICE])).status_code == 200
        assert not queued_emails.called

    def test_a_wrong_password_and_a_refresh_send_none(self, tenant, queued_emails):
        user = _user([Role.ADMIN])
        client = APIClient()
        assert _login(client, user, "Wrong!Pass42xyz").status_code == 400
        assert not queued_emails.called

        assert _login(client, user).status_code == 200
        queued_emails.reset_mock()
        refreshed = client.post("/api/auth/refresh/", {}, format="json")
        assert refreshed.status_code == 200
        assert not queued_emails.called

    def test_with_a_second_factor_it_goes_out_after_the_code(
        self, tenant, queued_emails
    ):
        user = _user([Role.OFFICE])
        two_factor_service.start_enrollment(user=user, issuer="Test")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        two_factor_service.confirm_enrollment(user=user, code=_code(device))
        # The enrolment used up this half minute's code.
        TwoFactorDevice.objects.filter(user=user).update(last_t=-1)
        queued_emails.reset_mock()
        client = APIClient(REMOTE_ADDR=IP_ADDRESS)

        challenge = _login(client, user).data["challenge_token"]
        assert not queued_emails.called
        response = client.post(
            "/api/auth/two-factor/verify/",
            {"challenge_token": challenge, "code": _code(device)},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert queued_emails.call_count == 1
        sent = queued_emails.call_args.kwargs
        assert sent["slug"] == "accounts.signed_in"
        assert sent["context"]["ip_address"] == IP_ADDRESS

    def test_an_unreachable_queue_does_not_fail_the_sign_in(
        self, tenant, queued_emails
    ):
        queued_emails.side_effect = RedisConnectionError
        response = _login(APIClient(), _user([Role.ADMIN]))
        assert response.status_code == 200
        assert response.data["access"]

    @pytest.mark.parametrize("language", ["de", "en"])
    @pytest.mark.parametrize("extension", ["txt", "html"])
    def test_the_body_names_the_time_the_address_and_the_farm(
        self, tenant, language, extension
    ):
        body = render_to_string(
            f"accounts/emails/signed_in.{language}.{extension}",
            get_spec("accounts.signed_in").sample,
        )
        assert "30.12.2026, 08:40" in body
        assert IP_ADDRESS in body
        assert "Beispiel-Solawi" in body
