"""An admin resets the 2FA of a user who lost the authenticator and the
recovery codes, behind a fresh password, never for their own account."""

from __future__ import annotations

import pytest
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from apps.authz.roles import Role
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import JasminUserFactory

pytestmark = pytest.mark.django_db

STEP_UP_CODE = "auth.step_up_required"
LIST_URL = "/api/auth/admin/users/"


def _client(user, *, stepped_up: bool = False) -> APIClient:
    client = APIClient()
    if stepped_up:
        client.force_authenticate(user=user, token=make_step_up_token(user))
    else:
        client.force_authenticate(user=user)
    return client


def _url(user) -> str:
    return f"/api/auth/admin/users/{user.id}/reset-two-factor/"


def _enrolled(**kwargs):
    user = JasminUserFactory(**kwargs)
    TOTPDevice.objects.create(user=user, name="phone", confirmed=True)
    StaticDevice.objects.create(user=user, name="recovery", confirmed=True)
    return user


def _device_count(user) -> int:
    return (
        TOTPDevice.objects.filter(user=user).count()
        + StaticDevice.objects.filter(user=user).count()
    )


class TestResetTwoFactor:
    def test_needs_a_fresh_password(self, tenant):
        target = _enrolled(roles=[Role.OFFICE])
        admin = JasminUserFactory(roles=[Role.ADMIN])

        response = _client(admin).post(_url(target), data={}, format="json")

        assert response.status_code == 403
        assert response.data["code"] == STEP_UP_CODE
        assert _device_count(target) == 2

    def test_removes_the_authenticator_and_the_recovery_codes(self, tenant):
        target = _enrolled(roles=[Role.OFFICE])
        admin = JasminUserFactory(roles=[Role.ADMIN])

        response = _client(admin, stepped_up=True).post(
            _url(target), data={}, format="json"
        )

        assert response.status_code == 200
        assert response.data["id"] == target.id
        assert _device_count(target) == 0

    def test_refuses_the_admins_own_account(self, tenant):
        admin = _enrolled(roles=[Role.ADMIN])

        response = _client(admin, stepped_up=True).post(
            _url(admin), data={}, format="json"
        )

        assert response.status_code == 400
        assert response.data["code"] == "admin_user.own_two_factor_reset"
        assert _device_count(admin) == 2

    def test_refuses_a_user_without_two_factor(self, tenant):
        target = JasminUserFactory(roles=[Role.OFFICE])
        admin = JasminUserFactory(roles=[Role.ADMIN])

        response = _client(admin, stepped_up=True).post(
            _url(target), data={}, format="json"
        )

        assert response.status_code == 400
        assert response.data["code"] == "auth.two_factor.not_enrolled"

    def test_a_non_admin_cannot_reset(self, tenant):
        target = _enrolled(roles=[Role.OFFICE])
        office = JasminUserFactory(roles=[Role.OFFICE])

        response = _client(office, stepped_up=True).post(
            _url(target), data={}, format="json"
        )

        assert response.status_code == 403
        assert _device_count(target) == 2

    def test_an_unknown_user_is_a_404(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])

        response = _client(admin, stepped_up=True).post(
            "/api/auth/admin/users/no-such-user/reset-two-factor/",
            data={},
            format="json",
        )

        assert response.status_code == 404


class TestUserListShowsTwoFactor:
    def test_each_row_says_whether_two_factor_is_on(self, tenant):
        enrolled = _enrolled(roles=[Role.OFFICE])
        plain = JasminUserFactory(roles=[Role.OFFICE])
        # An enrolment never confirmed is no second factor yet.
        unconfirmed = JasminUserFactory(roles=[Role.OFFICE])
        TOTPDevice.objects.create(user=unconfirmed, name="phone", confirmed=False)
        admin = JasminUserFactory(roles=[Role.ADMIN])

        response = _client(admin).get(LIST_URL)

        assert response.status_code == 200
        by_id = {row["id"]: row["has_two_factor"] for row in response.data}
        assert by_id[enrolled.id] is True
        assert by_id[plain.id] is False
        assert by_id[unconfirmed.id] is False
