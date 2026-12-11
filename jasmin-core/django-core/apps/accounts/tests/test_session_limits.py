"""A session ends ``SESSION_MAX_AGE`` after its sign-in however often it is
refreshed; a blacklisted refresh token sent again later ends its sign-in;
and a role that comes to require 2FA ends the password-only
sessions of those without a device."""

from __future__ import annotations

import datetime
from datetime import timedelta
from unittest.mock import patch

import jwt
import pytest
import time_machine
from django.conf import settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.errors import InvalidToken
from apps.accounts.services import (
    blacklist_refresh,
    end_replaced_sign_in,
    issue_post_two_factor_tokens,
    refresh_access_token,
    revoke_all_sessions,
    two_factor_service,
)
from apps.accounts.services.auth_service import AUTH_TIME_CLAIM, SESSION_ID_CLAIM
from apps.commissioning.tests.factories import JasminUserFactory
from apps.shared.auth_cookies import TENANT_REFRESH_COOKIE

pytestmark = pytest.mark.django_db

SIGNED_IN = datetime.datetime(2026, 3, 2, 9, 0, tzinfo=datetime.UTC)


def _sign_in(user, tenant) -> str:
    return issue_post_two_factor_tokens(user=user, tenant=tenant).refresh


def _refresh(token: str, tenant) -> str:
    return refresh_access_token(refresh_token=token, tenant_schema=tenant.schema_name)[
        "refresh"
    ]


class TestSessionMaxAge:
    def test_refreshing_never_carries_a_session_past_its_max_age(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            token = _sign_in(user, tenant)
        # Every rotation restarts the token's own 7 days; the sign-in stays.
        for day in range(5, 31, 5):
            with time_machine.travel(SIGNED_IN + timedelta(days=day), tick=False):
                token = _refresh(token, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(days=31), tick=False):
            with pytest.raises(InvalidToken):
                _refresh(token, tenant)

    def test_a_token_without_a_sign_in_time_counts_from_its_first_refresh(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            minted = RefreshToken(_sign_in(user, tenant))
            del minted[AUTH_TIME_CLAIM]
            old_token = str(minted)
        first_refresh = SIGNED_IN + timedelta(days=3)

        with time_machine.travel(first_refresh, tick=False):
            rotated = RefreshToken(_refresh(old_token, tenant))

        assert rotated[AUTH_TIME_CLAIM] == int(first_refresh.timestamp())


class TestAccessTokenClaims:
    """An access token carries its sign-in's claims from the first one on, as
    every refreshed one does."""

    @staticmethod
    def _session_claims(token: str) -> dict:
        claims = jwt.decode(token, options={"verify_signature": False})
        return {
            name: claims.get(name)
            for name in (
                "tenant_id",
                "tenant_name",
                "user_role",
                "session_generation",
                AUTH_TIME_CLAIM,
                SESSION_ID_CLAIM,
            )
        }

    def test_the_sign_in_access_token_matches_a_refreshed_one(self, tenant):
        user = JasminUserFactory()
        signed_in = issue_post_two_factor_tokens(user=user, tenant=tenant)
        refreshed = refresh_access_token(
            refresh_token=signed_in.refresh,
            tenant_schema=tenant.schema_name,
            tenant_name=tenant.name,
        )

        first = self._session_claims(signed_in.access)
        assert None not in first.values()
        assert first == self._session_claims(refreshed["access"])


class TestRefreshTokenReplay:
    def test_an_old_token_sent_again_ends_its_sign_in(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            copied = _sign_in(user, tenant)
            other_device = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            current = _refresh(copied, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=10), tick=False):
            with pytest.raises(InvalidToken):
                _refresh(copied, tenant)
            # Whoever rotated first loses the session too.
            with pytest.raises(InvalidToken):
                _refresh(current, tenant)
            assert _refresh(other_device, tenant)

    def test_a_token_without_a_sign_in_id_is_only_refused(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            minted = RefreshToken(_sign_in(user, tenant))
            del minted[SESSION_ID_CLAIM]
            old_token = str(minted)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            current = _refresh(old_token, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=10), tick=False):
            with pytest.raises(InvalidToken):
                _refresh(old_token, tenant)
            assert RefreshToken(_refresh(current, tenant))[SESSION_ID_CLAIM]

    def test_a_tab_that_raced_another_ends_nothing(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            raced = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            current = _refresh(raced, tenant)

        with time_machine.travel(
            SIGNED_IN + timedelta(minutes=1, seconds=1), tick=False
        ):
            with pytest.raises(InvalidToken):
                _refresh(raced, tenant)
            assert _refresh(current, tenant)

    def test_just_past_the_grace_it_ends_the_sign_in(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            copied = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            current = _refresh(copied, tenant)

        with time_machine.travel(
            SIGNED_IN + timedelta(minutes=2, seconds=1), tick=False
        ):
            with pytest.raises(InvalidToken):
                _refresh(copied, tenant)
            with pytest.raises(InvalidToken):
                _refresh(current, tenant)

    def test_a_token_of_an_earlier_sign_in_leaves_a_later_one_alone(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            old = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            _refresh(old, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            revoke_all_sessions(user)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=3), tick=False):
            after_the_reset = _sign_in(user, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=10), tick=False):
            with pytest.raises(InvalidToken):
                _refresh(old, tenant)
            assert _refresh(after_the_reset, tenant)

    def test_an_id_stamped_at_the_first_refresh_ends_too(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            minted = RefreshToken(_sign_in(user, tenant))
            del minted[SESSION_ID_CLAIM]
            old_token = str(minted)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            stamped = _refresh(old_token, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            current = _refresh(stamped, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=10), tick=False):
            with pytest.raises(InvalidToken):
                _refresh(stamped, tenant)
            with pytest.raises(InvalidToken):
                _refresh(current, tenant)


def _payload(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def _re_signed(token: str, **changes) -> str:
    return jwt.encode(
        {**_payload(token), **changes},
        settings.SIMPLE_JWT["SIGNING_KEY"],
        algorithm="HS256",
    )


class TestReplayGuards:
    """Only a genuine refresh token of this tenant ends anyone's sessions: a
    forged or foreign token, or one sent where no tenant resolved, is just
    refused."""

    @pytest.mark.parametrize(
        ("variant", "tenant_resolved"),
        [
            pytest.param(
                lambda token: jwt.encode(
                    _payload(token),
                    "another-signing-key-of-a-sound-length-0123",
                    algorithm="HS256",
                ),
                True,
                id="signed_with_another_key",
            ),
            pytest.param(
                lambda token: _re_signed(token, tenant_id="another_tenant"),
                True,
                id="another_tenants_token",
            ),
            pytest.param(
                lambda token: _re_signed(token, token_type="access"),
                True,
                id="an_access_token",
            ),
            pytest.param(lambda token: token, False, id="no_tenant_resolved"),
        ],
    )
    def test_it_ends_nothing(self, tenant, variant, tenant_resolved):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            copied = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            current = _refresh(copied, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=10), tick=False):
            with pytest.raises(InvalidToken):
                refresh_access_token(
                    refresh_token=variant(copied),
                    tenant_schema=tenant.schema_name if tenant_resolved else None,
                )
            assert _refresh(current, tenant)


class TestLogoutAndSignInEndTheSignIn:
    """The owner's browser holds a token another party rotated away within the
    grace, so the refresh only refused it; logging out or signing in again ends
    the copy."""

    def _rotated_away(self, user, tenant):
        """The owner's token, and the newer one of the same sign-in that the
        other party holds once the owner's refresh was refused."""
        with time_machine.travel(SIGNED_IN, tick=False):
            owners = _sign_in(user, tenant)
        with time_machine.travel(SIGNED_IN + timedelta(minutes=1), tick=False):
            copy = _refresh(owners, tenant)
        with time_machine.travel(
            SIGNED_IN + timedelta(minutes=1, seconds=10), tick=False
        ):
            with pytest.raises(InvalidToken):
                _refresh(owners, tenant)
            copy = _refresh(copy, tenant)
        return owners, copy

    def test_logging_out_ends_the_copy(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            other_device = _sign_in(user, tenant)
        owners, copy = self._rotated_away(user, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            blacklist_refresh(owners, tenant_schema=tenant.schema_name)
            with pytest.raises(InvalidToken):
                _refresh(copy, tenant)
            assert _refresh(other_device, tenant)

    def test_logging_out_at_another_tenant_ends_nothing(self, tenant):
        user = JasminUserFactory()
        owners, copy = self._rotated_away(user, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            assert blacklist_refresh(owners, tenant_schema="another_tenant") is None
            assert _refresh(copy, tenant)

    def test_signing_in_over_it_ends_the_copy(self, tenant):
        user = JasminUserFactory()
        owners, copy = self._rotated_away(user, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            end_replaced_sign_in(owners, tenant_schema=tenant.schema_name)
            with pytest.raises(InvalidToken):
                _refresh(copy, tenant)

    def test_signing_in_over_a_current_token_ends_nothing(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            current = _sign_in(user, tenant)

            end_replaced_sign_in(current, tenant_schema=tenant.schema_name)

            assert _refresh(current, tenant)

    def test_the_sign_in_view_ends_the_copy(self, tenant):
        user = JasminUserFactory()
        user.set_password("Relog!Pass42xyz")
        user.save(update_fields=["password"])
        owners, copy = self._rotated_away(user, tenant)
        browser = APIClient()
        browser.cookies[TENANT_REFRESH_COOKIE] = owners

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            response = browser.post(
                "/api/auth/login/",
                {"email": user.email, "password": "Relog!Pass42xyz"},
                format="json",
            )
            assert response.status_code == 200, response.data
            with pytest.raises(InvalidToken):
                _refresh(copy, tenant)

    def test_the_two_factor_step_ends_the_copy(self, tenant):
        user = JasminUserFactory()
        user.set_password("Relog!Pass42xyz")
        user.save(update_fields=["password"])
        two_factor_service.start_enrollment(user=user, issuer="Test")
        device = TOTPDevice.objects.get(user=user, confirmed=False)
        owners, copy = self._rotated_away(user, tenant)
        browser = APIClient()
        browser.cookies[TENANT_REFRESH_COOKIE] = owners

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            two_factor_service.confirm_enrollment(user=user, code=_code(device))
            device.refresh_from_db()
            device.last_t = -1
            device.save(update_fields=["last_t"])
            challenge = browser.post(
                "/api/auth/login/",
                {"email": user.email, "password": "Relog!Pass42xyz"},
                format="json",
            ).data["challenge_token"]
            response = browser.post(
                "/api/auth/two-factor/verify/",
                {"challenge_token": challenge, "code": _code(device)},
                format="json",
            )
            assert response.status_code == 200, response.data
            with pytest.raises(InvalidToken):
                _refresh(copy, tenant)

    def test_signing_in_over_another_tenants_token_ends_nothing(self, tenant):
        user = JasminUserFactory()
        owners, copy = self._rotated_away(user, tenant)

        with time_machine.travel(SIGNED_IN + timedelta(minutes=2), tick=False):
            end_replaced_sign_in(owners, tenant_schema="another_tenant")
            assert _refresh(copy, tenant)

    def test_logging_out_while_the_cache_is_down_still_ends_the_token(self, tenant):
        user = JasminUserFactory()
        with time_machine.travel(SIGNED_IN, tick=False):
            token = _sign_in(user, tenant)
            with patch(
                "apps.accounts.services.auth_service.cache.set",
                side_effect=RedisConnectionError,
            ):
                assert blacklist_refresh(
                    token, tenant_schema=tenant.schema_name
                ) == str(user.pk)
            with pytest.raises(InvalidToken):
                _refresh(token, tenant)


def _code(device: TOTPDevice) -> str:
    return format(totp(device.bin_key, step=device.step, digits=device.digits), "06d")


class TestTwoFactorMandateOnRefresh:
    def test_a_role_that_requires_it_ends_a_password_only_session(
        self, tenant, settings
    ):
        user = JasminUserFactory(roles=["admin"])
        token = _sign_in(user, tenant)
        settings.TWO_FACTOR_REQUIRED_ROLES = ["admin"]

        with pytest.raises(InvalidToken):
            _refresh(token, tenant)

    def test_a_session_of_a_user_with_a_device_goes_on(self, tenant, settings):
        user = JasminUserFactory(roles=["admin"])
        TOTPDevice.objects.create(user=user, name="default", confirmed=True)
        token = _sign_in(user, tenant)
        settings.TWO_FACTOR_REQUIRED_ROLES = ["admin"]

        assert _refresh(token, tenant)
