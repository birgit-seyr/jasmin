"""Tests for the two-factor auth (TOTP) feature.

Two layers:

  * **Service tests** — drive ``two_factor_service`` directly with a real
    TwoFactorDevice. The 6-digit code is generated locally from the device's
    own secret using ``django_otp.oath.totp`` so the tests don't depend
    on the system clock matching anything in particular.
  * **HTTP tests** — POST against the live URL routes to confirm wiring
    (login branches, /verify/, /status/, /enroll-start/, /enroll-confirm/,
    /disable/, /recovery-codes/regenerate/).

Why both: the service tests are stable across URL changes; the HTTP
tests catch the wiring breakage that pure-service tests miss (URL
typos, middleware, decorators, serializer drift).
"""

from __future__ import annotations

import datetime
import logging
from datetime import timedelta
from unittest.mock import patch

import pytest
import time_machine
from cryptography.fernet import Fernet
from django.conf import settings
from django.db import connection
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.timezone import now
from django_otp.oath import totp
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.errors import (
    InvalidToken,
    TwoFactorAlreadyEnrolled,
    TwoFactorChallengeInvalid,
    TwoFactorCodeRequired,
    TwoFactorInvalidCode,
    TwoFactorNotEnrolled,
)
from apps.accounts.models import RecoveryCode, TwoFactorDevice
from apps.accounts.services import (
    issue_post_two_factor_tokens,
    refresh_access_token,
    revoke_all_sessions,
    two_factor_service,
)
from apps.accounts.services.step_up_service import verify_and_issue_step_up_token
from apps.accounts.tasks import send_sign_in_email
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import JasminUserFactory
from apps.notifications.registry import get_spec
from apps.shared.auth_cookies import TENANT_REFRESH_COOKIE

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def queued_emails():
    """The 2FA notices are handed to the Huey worker; capture them there."""
    with patch("apps.accounts.tasks.send_sign_in_email") as queued:
        yield queued


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #


def _current_totp(device: TwoFactorDevice) -> str:
    """Generate the current valid TOTP code for the device."""
    return format(totp(device.bin_key, step=device.step, digits=device.digits), "06d")


def _enrol(user) -> TwoFactorDevice:
    """Run start + confirm; return the active TwoFactorDevice.

    Test-only: resets the device's ``last_t`` after confirm so the next
    operation in this test (typically ``verify_code``) can re-use the
    current 30-second window's token. ``confirm_enrollment`` internally
    calls ``device.verify(...)``, which persists ``last_t = t`` so the
    same token can't be replayed. In production
    that's exactly what we want; in tests we treat each call as a
    distinct user action and don't want to span clock ticks.
    """
    two_factor_service.start_enrollment(user=user, issuer="Test")
    device = TwoFactorDevice.objects.get(user=user, confirmed=False)
    code = _current_totp(device)
    two_factor_service.confirm_enrollment(user=user, code=code)
    confirmed = TwoFactorDevice.objects.get(user=user, confirmed=True)
    confirmed.last_t = -1
    confirmed.save(update_fields=["last_t"])
    return confirmed


def _set_password(user, raw):
    user.set_password(raw)
    user.save(update_fields=["password"])


# --------------------------------------------------------------------------- #
# Service: status                                                              #
# --------------------------------------------------------------------------- #


class TestStatus:
    def test_status_when_not_enrolled(self, tenant):
        user = JasminUserFactory()
        state = two_factor_service.status_for_user(user)
        assert state.enrolled is False
        assert state.recovery_codes_remaining == 0

    def test_status_when_enrolled(self, tenant):
        user = JasminUserFactory()
        _enrol(user)
        state = two_factor_service.status_for_user(user)
        assert state.enrolled is True
        assert state.recovery_codes_remaining == 10


# --------------------------------------------------------------------------- #
# Service: enrolment                                                           #
# --------------------------------------------------------------------------- #


class TestEnrolment:
    def test_start_creates_pending_device_and_returns_uri(self, tenant):
        user = JasminUserFactory(email="enrol@example.com")
        start = two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        assert start.secret
        assert start.provisioning_uri.startswith("otpauth://totp/")
        assert "secret=" in start.provisioning_uri
        assert "issuer=Jasmin" in start.provisioning_uri
        assert TwoFactorDevice.objects.filter(user=user, confirmed=False).count() == 1

    def test_start_rotates_secret_if_pending_exists(self, tenant):
        user = JasminUserFactory()
        first = two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        second = two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        # Same row, different secret — half-finished QR codes can't survive.
        assert TwoFactorDevice.objects.filter(user=user, confirmed=False).count() == 1
        assert first.secret != second.secret

    def test_start_refuses_when_already_enrolled(self, tenant):
        user = JasminUserFactory()
        _enrol(user)
        with pytest.raises(TwoFactorAlreadyEnrolled):
            two_factor_service.start_enrollment(user=user, issuer="Jasmin")

    def test_confirm_with_right_code_activates_device_and_mints_codes(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        result = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        )
        assert len(result.recovery_codes) == 10
        device.refresh_from_db()
        assert device.confirmed is True
        assert RecoveryCode.objects.filter(device=device).count() == 10

    def test_confirm_with_wrong_code_rejected(self, tenant, queued_emails):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.confirm_enrollment(user=user, code="000000")
        assert not queued_emails.called

    def test_confirm_without_enrolment_raises_not_enrolled(self, tenant, queued_emails):
        user = JasminUserFactory()
        with pytest.raises(TwoFactorNotEnrolled):
            two_factor_service.confirm_enrollment(user=user, code="123456")
        assert not queued_emails.called


class TestEnrolmentNotice:
    """Whoever enrols a device, the account's owner hears of it by email."""

    def test_confirming_queues_one_notice_to_the_owner(self, tenant, queued_emails):
        user = JasminUserFactory(
            email="notice@example.com", first_name="Maria", user_language="en"
        )
        _enrol(user)

        assert queued_emails.call_count == 1
        sent = queued_emails.call_args.kwargs
        assert sent["schema_name"] == tenant.schema_name
        assert sent["slug"] == "accounts.two_factor_enrolled"
        assert sent["to_emails"] == ["notice@example.com"]
        assert sent["language"] == "en"
        assert sent["related_object_id"] == str(user.id)
        assert sent["context"]["user"] == {"first_name": "Maria"}
        assert sent["context"]["enrolled_at"]

    def test_the_worker_hands_it_to_the_best_effort_sender(self, tenant, queued_emails):
        user = JasminUserFactory(email="worker@example.com")
        _enrol(user)

        with patch(
            "apps.shared.deferred_email.send_email_best_effort", autospec=True
        ) as send_mock:
            send_sign_in_email.call_local(**queued_emails.call_args.kwargs)

        assert send_mock.call_args.kwargs["slug"] == "accounts.two_factor_enrolled"
        assert send_mock.call_args.kwargs["log_error_event"] == (
            "2fa.enrolled_email_failed"
        )

    @pytest.mark.parametrize("language", ["de", "en"])
    def test_the_body_names_the_time_of_the_enrolment(self, tenant, language):
        context = get_spec("accounts.two_factor_enrolled").sample
        body = render_to_string(
            f"accounts/emails/two_factor_enrolled.{language}.txt", context
        )
        assert "13.12.2026, 14:05" in body
        assert "Beispiel-Solawi" in body

    def test_a_reenrolment_after_disabling_notifies_again(self, tenant, queued_emails):
        user = JasminUserFactory()
        device = _enrol(user)
        two_factor_service.disable(user=user, code=_current_totp(device))
        _enrol(user)

        slugs = [call.kwargs["slug"] for call in queued_emails.call_args_list]
        assert slugs.count("accounts.two_factor_enrolled") == 2


class TestRemovalNotice:
    """Whoever turns 2FA off, the account's owner hears of it by email."""

    def test_disabling_queues_one_notice_to_the_owner(self, tenant, queued_emails):
        user = JasminUserFactory(
            email="removed@example.com", first_name="Maria", user_language="en"
        )
        device = _enrol(user)
        queued_emails.reset_mock()

        two_factor_service.disable(user=user, code=_current_totp(device))

        assert queued_emails.call_count == 1
        sent = queued_emails.call_args.kwargs
        assert sent["slug"] == "accounts.two_factor_removed"
        assert sent["log_event"] == "2fa.removed_email"
        assert sent["to_emails"] == ["removed@example.com"]
        assert sent["language"] == "en"
        assert sent["related_object_id"] == str(user.id)
        assert sent["context"]["user"] == {"first_name": "Maria"}
        assert sent["context"]["removed_at"]

    def test_an_admin_reset_queues_one_notice_to_the_owner(self, tenant, queued_emails):
        user = JasminUserFactory(email="reset@example.com")
        _enrol(user)
        queued_emails.reset_mock()

        two_factor_service.reset_by_admin(user=user, actor=JasminUserFactory())

        assert queued_emails.call_count == 1
        assert queued_emails.call_args.kwargs["slug"] == "accounts.two_factor_removed"
        assert queued_emails.call_args.kwargs["to_emails"] == ["reset@example.com"]

    def test_a_refused_disable_sends_nothing(self, tenant, queued_emails):
        user = JasminUserFactory()
        _enrol(user)
        queued_emails.reset_mock()

        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.disable(user=user, code="000000")

        assert not queued_emails.called

    def test_erasure_and_the_seeders_send_nothing(self, tenant, queued_emails):
        user = JasminUserFactory()
        _enrol(user)
        queued_emails.reset_mock()

        two_factor_service.remove_all_devices(user=user)

        assert not queued_emails.called

    @pytest.mark.parametrize("language", ["de", "en"])
    def test_the_body_names_the_time_of_the_removal(self, tenant, language):
        context = get_spec("accounts.two_factor_removed").sample
        body = render_to_string(
            f"accounts/emails/two_factor_removed.{language}.txt", context
        )
        assert "20.12.2026, 09:15" in body
        assert "Beispiel-Solawi" in body


# --------------------------------------------------------------------------- #
# Service: verify                                                              #
# --------------------------------------------------------------------------- #


class TestVerify:
    def test_totp_code_accepted(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        assert two_factor_service.verify_code(user=user, code=_current_totp(device))

    def test_recovery_code_accepted_and_consumed(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        result = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        )
        recovery = result.recovery_codes[0]
        assert two_factor_service.verify_code(user=user, code=recovery)
        # Same recovery code cannot be reused.
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code=recovery)

    def test_wrong_code_rejected(self, tenant):
        user = JasminUserFactory()
        _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code="000000")

    def test_a_totp_code_is_accepted_once(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        code = _current_totp(device)

        assert two_factor_service.verify_code(user=user, code=code)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code=code)

    def test_verify_without_device_raises_not_enrolled(self, tenant):
        user = JasminUserFactory()
        with pytest.raises(TwoFactorNotEnrolled):
            two_factor_service.verify_code(user=user, code="123456")

    def test_a_used_recovery_code_leaves_nine(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        codes = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        ).recovery_codes

        assert two_factor_service.verify_code(user=user, code=codes[3].upper())
        assert two_factor_service.status_for_user(user).recovery_codes_remaining == 9

    @pytest.mark.parametrize("code", ["+123456", "１２３４５６", "12345٦", "abcdéfgh"])
    def test_a_malformed_code_is_refused_without_an_error(self, tenant, code):
        user = JasminUserFactory()
        _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code=code)

    def test_a_secret_no_key_decrypts_is_refused_and_logged(
        self, tenant, monkeypatch, caplog
    ):
        user = JasminUserFactory()
        device = _enrol(user)
        foreign = Fernet(Fernet.generate_key()).encrypt(device.key.encode()).decode()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE accounts_twofactordevice SET key = %s WHERE id = %s",
                [foreign, device.pk],
            )
        monkeypatch.setattr(logging.getLogger("authentication"), "propagate", True)

        with (
            caplog.at_level("ERROR", logger="authentication"),
            pytest.raises(TwoFactorInvalidCode),
        ):
            two_factor_service.verify_code(user=user, code=_current_totp(device))
        assert "2fa.secret_undecryptable" in caplog.text
        # The failed attempt mustn't encrypt the ciphertext a second time.
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT key FROM accounts_twofactordevice WHERE id = %s", [device.pk]
            )
            assert cursor.fetchone()[0] == foreign


class TestThrottle:
    """Each wrong code makes the next attempt wait longer, whichever factor
    and whichever flow it came through."""

    def test_a_wrong_code_is_counted(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code="000000")

        device.refresh_from_db()
        assert device.throttling_failure_count == 1
        assert device.throttling_failure_timestamp is not None

    def test_a_wrong_recovery_code_feeds_the_same_throttle(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code="zzzzzzzz")

        device.refresh_from_db()
        assert device.throttling_failure_count == 1

    def test_a_throttled_device_refuses_even_the_right_codes(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        pending = TwoFactorDevice.objects.get(user=user, confirmed=False)
        codes = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(pending)
        ).recovery_codes
        TwoFactorDevice.objects.filter(user=user).update(
            last_t=-1, throttling_failure_count=5, throttling_failure_timestamp=now()
        )
        device = TwoFactorDevice.objects.get(user=user)

        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code=_current_totp(device))
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.verify_code(user=user, code=codes[0])
        assert two_factor_service.status_for_user(user).recovery_codes_remaining == 10

    def test_the_right_code_clears_the_count_and_stamps_the_use(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        TwoFactorDevice.objects.filter(pk=device.pk).update(
            last_used_at=None,
            throttling_failure_count=1,
            throttling_failure_timestamp=now() - timedelta(minutes=5),
        )

        assert two_factor_service.verify_code(user=user, code=_current_totp(device))

        device.refresh_from_db()
        assert device.throttling_failure_count == 0
        assert device.last_used_at is not None
        assert two_factor_service.status_for_user(user).enrolled_at is not None

    def test_a_wrong_code_at_enrolment_is_counted(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.confirm_enrollment(user=user, code="000000")

        pending = TwoFactorDevice.objects.get(user=user, confirmed=False)
        assert pending.throttling_failure_count == 1

    def test_a_wrong_code_when_regenerating_is_counted(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.regenerate_recovery_codes(user=user, code="000000")

        device.refresh_from_db()
        assert device.throttling_failure_count == 1


class TestSecretsAtRest:
    def test_the_secret_and_the_recovery_codes_are_stored_as_ciphertext(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        codes = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        ).recovery_codes

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT key FROM accounts_twofactordevice WHERE id = %s", [device.pk]
            )
            stored = [cursor.fetchone()[0]]
            cursor.execute(
                "SELECT code FROM accounts_recoverycode WHERE device_id = %s",
                [device.pk],
            )
            stored += [row[0] for row in cursor.fetchall()]

        assert len(stored) == 11
        # A Fernet token starts with its version byte, base64-encoded.
        assert all(value.startswith("gAAAAA") for value in stored)
        assert not {device.key, *codes} & set(stored)

    def test_a_recovery_code_no_key_decrypts_is_refused_and_logged(
        self, tenant, monkeypatch, caplog
    ):
        user = JasminUserFactory()
        device = _enrol(user)
        recovery_code = RecoveryCode.objects.filter(device=device).first()
        foreign = Fernet(Fernet.generate_key()).encrypt(b"abcdefgh").decode()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE accounts_recoverycode SET code = %s WHERE id = %s",
                [foreign, recovery_code.pk],
            )
        monkeypatch.setattr(logging.getLogger("authentication"), "propagate", True)

        with (
            caplog.at_level("ERROR", logger="authentication"),
            pytest.raises(TwoFactorInvalidCode),
        ):
            two_factor_service.verify_code(user=user, code="abcdefgh")
        assert "2fa.recovery_code_undecryptable" in caplog.text
        device.refresh_from_db(fields=["throttling_failure_count"])
        assert device.throttling_failure_count == 1

    def test_status_and_an_admin_reset_never_decrypt_the_secret(
        self, tenant, monkeypatch
    ):
        """A secret and recovery codes no configured key decrypts still let the
        status be read and the admin reset remove the device."""
        user = JasminUserFactory()
        _enrol(user)

        def undecryptable(*args):
            raise RuntimeError("undecryptable")

        for model, name in ((TwoFactorDevice, "key"), (RecoveryCode, "code")):
            field = model._meta.get_field(name)
            monkeypatch.setattr(field, "from_db_value", undecryptable)

        assert two_factor_service.has_two_factor(user)
        assert two_factor_service.status_for_user(user).recovery_codes_remaining == 10
        two_factor_service.reset_by_admin(user=user, actor=JasminUserFactory())

        assert not TwoFactorDevice.objects.filter(user=user).exists()
        assert not RecoveryCode.objects.filter(device__user=user).exists()

    def test_a_restarted_enrolment_never_decrypts_the_pending_secret(
        self, tenant, monkeypatch
    ):
        """A pending secret no configured key decrypts is overwritten, not read."""
        user = JasminUserFactory()
        first = two_factor_service.start_enrollment(user=user, issuer="Jasmin")

        def undecryptable(*args):
            raise RuntimeError("undecryptable")

        field = TwoFactorDevice._meta.get_field("key")
        monkeypatch.setattr(field, "from_db_value", undecryptable)
        second = two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        monkeypatch.undo()

        assert second.secret != first.secret
        assert TwoFactorDevice.objects.filter(user=user, confirmed=False).count() == 1


# --------------------------------------------------------------------------- #
# Service: disable + regenerate                                                #
# --------------------------------------------------------------------------- #


class TestDisable:
    def test_disable_removes_devices_with_valid_code(self, tenant):
        user = JasminUserFactory()
        device = _enrol(user)
        two_factor_service.disable(user=user, code=_current_totp(device))
        assert not TwoFactorDevice.objects.filter(user=user).exists()
        assert not RecoveryCode.objects.filter(device=device).exists()

    def test_disable_rejects_wrong_code(self, tenant):
        user = JasminUserFactory()
        _enrol(user)
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.disable(user=user, code="000000")


class TestRegenerateRecoveryCodes:
    def test_regenerate_returns_fresh_batch_with_valid_totp(self, tenant):
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        first = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        )
        device.refresh_from_db()
        # ``confirm_enrollment`` burned this window's token (the device
        # persists ``last_t``); reset it so ``regenerate`` can verify in
        # the same window. Same rationale as ``_enrol``.
        device.last_t = -1
        device.save(update_fields=["last_t"])
        second = two_factor_service.regenerate_recovery_codes(
            user=user, code=_current_totp(device)
        )
        assert len(second) == 10
        assert set(first.recovery_codes).isdisjoint(set(second))

    def test_regenerate_rejects_recovery_code(self, tenant):
        """Recovery codes intentionally can't regenerate — that path
        would let a thief lock out the real owner."""
        user = JasminUserFactory()
        two_factor_service.start_enrollment(user=user, issuer="Jasmin")
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        result = two_factor_service.confirm_enrollment(
            user=user, code=_current_totp(device)
        )
        recovery = result.recovery_codes[0]
        with pytest.raises(TwoFactorInvalidCode):
            two_factor_service.regenerate_recovery_codes(user=user, code=recovery)


# --------------------------------------------------------------------------- #
# Service: challenge tokens                                                    #
# --------------------------------------------------------------------------- #


class TestChallengeToken:
    def test_issue_and_consume_happy_path(self, tenant):
        user = JasminUserFactory()
        token = two_factor_service.issue_challenge_token(
            user=user, tenant_schema=tenant.schema_name
        )
        resolved = two_factor_service.consume_challenge_token(
            challenge=token, tenant_schema=tenant.schema_name
        )
        assert resolved.pk == user.pk

    def test_wrong_tenant_rejected(self, tenant):
        user = JasminUserFactory()
        token = two_factor_service.issue_challenge_token(
            user=user, tenant_schema=tenant.schema_name
        )
        with pytest.raises(TwoFactorChallengeInvalid):
            two_factor_service.consume_challenge_token(
                challenge=token, tenant_schema="some_other_tenant"
            )

    def test_garbage_token_rejected(self, tenant):
        with pytest.raises(TwoFactorChallengeInvalid):
            two_factor_service.consume_challenge_token(
                challenge="not-a-jwt", tenant_schema=tenant.schema_name
            )

    def test_a_token_expires_after_its_lifetime(self, tenant, settings):
        settings.TWO_FACTOR_CHALLENGE_LIFETIME = timedelta(minutes=5)
        user = JasminUserFactory()
        start = datetime.datetime(2026, 9, 7, 12, 0, tzinfo=datetime.UTC)
        with time_machine.travel(start, tick=False) as traveller:
            token = two_factor_service.issue_challenge_token(
                user=user, tenant_schema=tenant.schema_name
            )

            traveller.move_to(start + timedelta(minutes=4, seconds=59))
            two_factor_service.consume_challenge_token(
                challenge=token, tenant_schema=tenant.schema_name
            )
            traveller.move_to(start + timedelta(minutes=5, seconds=1))
            with pytest.raises(TwoFactorChallengeInvalid):
                two_factor_service.consume_challenge_token(
                    challenge=token, tenant_schema=tenant.schema_name
                )

    def test_a_user_deactivated_during_the_challenge_is_rejected(self, tenant):
        user = JasminUserFactory()
        token = two_factor_service.issue_challenge_token(
            user=user, tenant_schema=tenant.schema_name
        )
        user.account_status = "inactive"
        user.save()

        with pytest.raises(TwoFactorChallengeInvalid):
            two_factor_service.consume_challenge_token(
                challenge=token, tenant_schema=tenant.schema_name
            )


class TestTokenLifetimes:
    @pytest.mark.parametrize(
        ("issue", "token_class", "setting"),
        [
            (
                two_factor_service.issue_challenge_token,
                two_factor_service._ChallengeToken,
                "TWO_FACTOR_CHALLENGE_LIFETIME",
            ),
            (
                two_factor_service.issue_enrolment_token,
                two_factor_service._EnrolmentToken,
                "TWO_FACTOR_ENROLMENT_LIFETIME",
            ),
        ],
    )
    def test_a_token_lives_as_long_as_its_setting_says(
        self, tenant, settings, issue, token_class, setting
    ):
        setattr(settings, setting, timedelta(minutes=7))
        encoded = issue(user=JasminUserFactory(), tenant_schema=tenant.schema_name)

        token = token_class(encoded)
        assert token["exp"] - token["iat"] == 7 * 60


# --------------------------------------------------------------------------- #
# Service: role-required enrolment gate                                        #
# --------------------------------------------------------------------------- #


class TestRoleRequiresEnrolment:
    def test_empty_config_means_opt_in_for_everyone(self, tenant):
        user = JasminUserFactory(roles=["admin"])
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", []):
            assert two_factor_service.role_requires_enrolment(user) is False

    def test_user_role_in_required_list_triggers_gate(self, tenant):
        user = JasminUserFactory(roles=["admin"])
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", ["admin"]):
            assert two_factor_service.role_requires_enrolment(user) is True

    def test_user_role_not_in_required_list_passes(self, tenant):
        user = JasminUserFactory(roles=["member"])
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", ["admin"]):
            assert two_factor_service.role_requires_enrolment(user) is False


# --------------------------------------------------------------------------- #
# HTTP integration                                                             #
# --------------------------------------------------------------------------- #


class TestLoginBranchesOn2FA:
    """The ``/login/`` view returns ONE of two shapes depending on
    whether the user has an active TOTP device."""

    def test_user_without_2fa_gets_full_login_payload(self, tenant):
        u = JasminUserFactory(email="no2fa@example.com")
        _set_password(u, "Z3rgRushIsScary!42")
        resp = APIClient().post(
            "/api/auth/login/",
            data={"email": "no2fa@example.com", "password": "Z3rgRushIsScary!42"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["access"]
        assert "requires_2fa" not in resp.data

    def test_user_with_2fa_gets_challenge_response(self, tenant):
        u = JasminUserFactory(email="has2fa@example.com")
        _set_password(u, "Z3rgRushIsScary!42")
        _enrol(u)
        resp = APIClient().post(
            "/api/auth/login/",
            data={"email": "has2fa@example.com", "password": "Z3rgRushIsScary!42"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == {
            "requires_2fa": True,
            "challenge_token": resp.data["challenge_token"],
        }
        assert resp.data["challenge_token"]
        # No JWT issued yet.
        assert "access" not in resp.data


class TestVerifyEndpoint:
    def test_verify_with_valid_code_returns_full_payload(self, tenant):
        u = JasminUserFactory(email="verify@example.com")
        _set_password(u, "Z3rgRushIsScary!42")
        device = _enrol(u)
        login = APIClient().post(
            "/api/auth/login/",
            data={"email": "verify@example.com", "password": "Z3rgRushIsScary!42"},
            format="json",
        )
        challenge = login.data["challenge_token"]
        resp = APIClient().post(
            "/api/auth/two-factor/verify/",
            data={"challenge_token": challenge, "code": _current_totp(device)},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data["access"]
        assert resp.data["user"]["email"] == "verify@example.com"

    def test_verify_with_bad_code_returns_400(self, tenant):
        u = JasminUserFactory(email="badcode@example.com")
        _set_password(u, "Z3rgRushIsScary!42")
        _enrol(u)
        login = APIClient().post(
            "/api/auth/login/",
            data={"email": "badcode@example.com", "password": "Z3rgRushIsScary!42"},
            format="json",
        )
        resp = APIClient().post(
            "/api/auth/two-factor/verify/",
            data={
                "challenge_token": login.data["challenge_token"],
                "code": "000000",
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_verify_with_missing_challenge_returns_400(self, tenant):
        resp = APIClient().post(
            "/api/auth/two-factor/verify/",
            data={"code": "123456"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


# --------------------------------------------------------------------------- #
# Role-mandated enrolment is not a login deadlock                             #
# --------------------------------------------------------------------------- #


class TestEnrolmentDeadlockFix:
    """A role-mandated-2FA user with no device gets no session from login, but
    enroll-start/confirm need one — so login hands back a short-lived enrolment
    token those endpoints accept."""

    def test_enrolment_token_round_trip(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-rt@example.com")
        token = two_factor_service.issue_enrolment_token(
            user=user, tenant_schema=tenant.schema_name
        )
        resolved = two_factor_service.consume_enrolment_token(
            enrolment=token, tenant_schema=tenant.schema_name
        )
        assert resolved.id == user.id

    def test_enrolment_token_rejects_wrong_tenant(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-wt@example.com")
        token = two_factor_service.issue_enrolment_token(
            user=user, tenant_schema=tenant.schema_name
        )
        with pytest.raises(TwoFactorChallengeInvalid):
            two_factor_service.consume_enrolment_token(
                enrolment=token, tenant_schema="some_other_schema"
            )

    def test_gated_login_returns_token_and_enrolment_succeeds(self, tenant):
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", ["admin"]):
            u = JasminUserFactory(roles=["admin"], email="gated@example.com")
            _set_password(u, "Z3rgRushIsScary!42")
            client = APIClient()

            login = client.post(
                "/api/auth/login/",
                data={"email": "gated@example.com", "password": "Z3rgRushIsScary!42"},
                format="json",
            )
            # Gated: NO JWT — but an enrolment token to break the deadlock.
            assert login.status_code == status.HTTP_403_FORBIDDEN
            assert login.data["code"] == "auth.two_factor.enrolment_required"
            assert "access" not in login.data
            token = login.data["details"]["enrolment_token"]
            assert token

            # enroll-start with ONLY the token (no session).
            start = APIClient().post(
                "/api/auth/two-factor/enroll-start/",
                data={"enrolment_token": token},
                format="json",
            )
            assert start.status_code == status.HTTP_200_OK
            assert start.data["provisioning_uri"]

            # enroll-confirm with the token + the new device's current code.
            device = TwoFactorDevice.objects.get(user=u, confirmed=False)
            confirm = APIClient().post(
                "/api/auth/two-factor/enroll-confirm/",
                data={"enrolment_token": token, "code": _current_totp(device)},
                format="json",
            )
            assert confirm.status_code == status.HTTP_200_OK
            assert confirm.data["recovery_codes"]
            assert TwoFactorDevice.objects.filter(user=u, confirmed=True).exists()

    def test_a_wrong_password_gets_no_enrolment_token(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-wrong@example.com")
        _set_password(user, "Z3rgRushIsScary!42")
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", ["admin"]):
            login = APIClient().post(
                "/api/auth/login/",
                data={"email": "gated-wrong@example.com", "password": "not-this-one"},
                format="json",
            )

        assert login.status_code == status.HTTP_400_BAD_REQUEST
        assert login.data["code"] == "auth.invalid_credentials"
        assert "enrolment_token" not in str(login.data)

    def test_the_next_sign_in_after_enrolling_asks_for_the_code(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-next@example.com")
        _set_password(user, "Z3rgRushIsScary!42")
        credentials = {
            "email": "gated-next@example.com",
            "password": "Z3rgRushIsScary!42",
        }
        client = APIClient()
        with patch.object(settings, "TWO_FACTOR_REQUIRED_ROLES", ["admin"]):
            refused = client.post("/api/auth/login/", data=credentials, format="json")
            token = refused.data["details"]["enrolment_token"]
            client.post(
                "/api/auth/two-factor/enroll-start/",
                data={"enrolment_token": token},
                format="json",
            )
            device = TwoFactorDevice.objects.get(user=user, confirmed=False)
            client.post(
                "/api/auth/two-factor/enroll-confirm/",
                data={"enrolment_token": token, "code": _current_totp(device)},
                format="json",
            )
            # The code that confirmed the device is spent; let this window's
            # code count again instead of waiting for the next one.
            TwoFactorDevice.objects.filter(user=user).update(last_t=-1)

            login = client.post("/api/auth/login/", data=credentials, format="json")
            assert login.status_code == status.HTTP_200_OK, login.data
            verify = client.post(
                "/api/auth/two-factor/verify/",
                data={
                    "challenge_token": login.data["challenge_token"],
                    "code": _current_totp(device),
                },
                format="json",
            )

        assert verify.status_code == status.HTTP_200_OK, verify.data
        assert verify.data["access"]

    def test_the_enrolment_token_opens_nothing_but_the_enrolment(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-only@example.com")
        # With an active device, only the token itself can be what is refused.
        device = _enrol(user)
        token = two_factor_service.issue_enrolment_token(
            user=user, tenant_schema=tenant.schema_name
        )
        session = issue_post_two_factor_tokens(user=user, tenant=tenant)

        with_session, with_token = APIClient(), APIClient()
        with_session.credentials(HTTP_AUTHORIZATION=f"Bearer {session.access}")
        with_token.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        allowed = with_session.get("/api/auth/two-factor/status/")
        refused = with_token.get("/api/auth/two-factor/status/")
        assert allowed.status_code == status.HTTP_200_OK
        assert refused.status_code == status.HTTP_401_UNAUTHORIZED

        refreshing = APIClient()
        refreshing.cookies[TENANT_REFRESH_COOKIE] = token
        refreshed = refreshing.post("/api/auth/refresh/", data={}, format="json")
        assert refreshed.status_code == status.HTTP_401_UNAUTHORIZED

        verified = APIClient().post(
            "/api/auth/two-factor/verify/",
            data={"challenge_token": token, "code": _current_totp(device)},
            format="json",
        )
        assert verified.status_code == status.HTTP_400_BAD_REQUEST
        assert verified.data["code"] == "auth.two_factor.challenge_invalid"

    def test_the_enrolment_token_cannot_replace_an_active_device(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-again@example.com")
        device = _enrol(user)
        token = two_factor_service.issue_enrolment_token(
            user=user, tenant_schema=tenant.schema_name
        )

        resp = APIClient().post(
            "/api/auth/two-factor/enroll-start/",
            data={"enrolment_token": token},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "auth.two_factor.already_enrolled"
        assert list(TwoFactorDevice.objects.filter(user=user)) == [device]

    def test_an_enrolment_token_that_expired_mid_way_confirms_nothing(
        self, tenant, settings
    ):
        settings.TWO_FACTOR_ENROLMENT_LIFETIME = timedelta(minutes=15)
        user = JasminUserFactory(roles=["admin"], email="gated-late@example.com")
        start = datetime.datetime(2026, 4, 6, 12, 0, tzinfo=datetime.UTC)
        with time_machine.travel(start, tick=False) as traveller:
            token = two_factor_service.issue_enrolment_token(
                user=user, tenant_schema=tenant.schema_name
            )
            started = APIClient().post(
                "/api/auth/two-factor/enroll-start/",
                data={"enrolment_token": token},
                format="json",
            )
            assert started.status_code == status.HTTP_200_OK
            device = TwoFactorDevice.objects.get(user=user, confirmed=False)

            traveller.move_to(start + timedelta(minutes=15, seconds=1))
            confirm = APIClient().post(
                "/api/auth/two-factor/enroll-confirm/",
                data={"enrolment_token": token, "code": _current_totp(device)},
                format="json",
            )

        assert confirm.status_code == status.HTTP_400_BAD_REQUEST
        assert confirm.data["code"] == "auth.two_factor.challenge_invalid"
        assert not two_factor_service.has_two_factor(user)

    def test_a_pass_from_before_a_password_reset_enrols_nothing(self, tenant):
        user = JasminUserFactory(roles=["admin"], email="gated-reset@example.com")
        start = datetime.datetime(2026, 4, 6, 12, 0, tzinfo=datetime.UTC)
        with time_machine.travel(start, tick=False) as traveller:
            before = two_factor_service.issue_enrolment_token(
                user=user, tenant_schema=tenant.schema_name
            )
            traveller.move_to(start + timedelta(minutes=2))
            revoke_all_sessions(user)
            after = two_factor_service.issue_enrolment_token(
                user=user, tenant_schema=tenant.schema_name
            )

            refused, started = (
                APIClient().post(
                    "/api/auth/two-factor/enroll-start/",
                    data={"enrolment_token": token},
                    format="json",
                )
                for token in (before, after)
            )

        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        assert refused.data["code"] == "auth.two_factor.challenge_invalid"
        assert started.status_code == status.HTTP_200_OK, started.data

    def test_enroll_start_without_token_or_session_is_rejected(self, tenant):
        resp = APIClient().post(
            "/api/auth/two-factor/enroll-start/", data={}, format="json"
        )
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    @pytest.mark.parametrize(
        "path",
        [
            "/api/auth/two-factor/enroll-start/",
            "/api/auth/two-factor/enroll-confirm/",
        ],
    )
    @pytest.mark.parametrize(
        "bad_token", [{"nested": "object"}, ["a", "list"], 42, True], ids=repr
    )
    def test_non_string_enrolment_token_is_a_400(self, tenant, path, bad_token):
        """An anonymous endpoint reading the token straight off the body: a
        non-string is refused as invalid rather than raising on ``.strip()``."""
        resp = APIClient().post(
            path,
            data={"enrolment_token": bad_token, "code": "123456"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "auth.two_factor.challenge_invalid"

    def test_the_enrolment_token_path_ends_the_password_only_sessions(
        self, tenant, queued_emails
    ):
        user = JasminUserFactory(roles=["admin"], email="gated-ends@example.com")
        earlier = issue_post_two_factor_tokens(user=user, tenant=tenant).refresh
        token = two_factor_service.issue_enrolment_token(
            user=user, tenant_schema=tenant.schema_name
        )
        APIClient().post(
            "/api/auth/two-factor/enroll-start/",
            data={"enrolment_token": token},
            format="json",
        )
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)

        confirm = APIClient().post(
            "/api/auth/two-factor/enroll-confirm/",
            data={"enrolment_token": token, "code": _current_totp(device)},
            format="json",
        )

        assert confirm.status_code == status.HTTP_200_OK
        # Only the enrolment notice: the sign-in follows with the code.
        assert queued_emails.call_count == 1
        assert queued_emails.call_args.kwargs["slug"] == "accounts.two_factor_enrolled"
        assert queued_emails.call_args.kwargs["to_emails"] == ["gated-ends@example.com"]
        assert TENANT_REFRESH_COOKIE not in confirm.cookies
        with pytest.raises(InvalidToken):
            refresh_access_token(
                refresh_token=earlier, tenant_schema=tenant.schema_name
            )


class TestEnrolmentFromASession:
    """Enrolling from the profile page takes the password again, and the
    sessions signed in with the password alone end once it is confirmed."""

    def test_starting_without_step_up_is_refused(self, tenant):
        user = JasminUserFactory(email="voluntary-plain@example.com")
        client = APIClient()
        client.force_authenticate(user=user)

        resp = client.post("/api/auth/two-factor/enroll-start/", data={}, format="json")

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        assert not TwoFactorDevice.objects.filter(user=user).exists()

    def test_confirming_keeps_this_browser_and_ends_the_other_sessions(
        self, tenant, queued_emails
    ):
        user = JasminUserFactory(email="voluntary@example.com")
        other_device = issue_post_two_factor_tokens(user=user, tenant=tenant).refresh
        client = APIClient()
        client.force_authenticate(user=user, token=make_step_up_token(user))

        start = client.post(
            "/api/auth/two-factor/enroll-start/", data={}, format="json"
        )
        assert start.status_code == status.HTTP_200_OK
        assert start.data["provisioning_uri"]
        device = TwoFactorDevice.objects.get(user=user, confirmed=False)
        confirm = client.post(
            "/api/auth/two-factor/enroll-confirm/",
            data={"code": _current_totp(device)},
            format="json",
        )

        assert confirm.status_code == status.HTTP_200_OK
        assert confirm.data["recovery_codes"]
        assert queued_emails.call_args.kwargs["to_emails"] == ["voluntary@example.com"]
        with pytest.raises(InvalidToken):
            refresh_access_token(
                refresh_token=other_device, tenant_schema=tenant.schema_name
            )
        this_browser = confirm.cookies[TENANT_REFRESH_COOKIE].value
        refreshed = refresh_access_token(
            refresh_token=this_browser, tenant_schema=tenant.schema_name
        )
        assert refreshed["user"].pk == user.pk


class TestTwoFactorCodeEndpointValidation:
    """Serializer-level 400s on the wired 2FA endpoints (blank/missing code) —
    distinct from the service-layer wrong-code 400. Assert the canonical body,
    not the (German-translated) DRF message."""

    def test_verify_blank_code_returns_400(self, tenant):
        resp = APIClient().post(
            "/api/auth/two-factor/verify/",
            data={"challenge_token": "anything", "code": ""},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "validation_error"
        assert "code" in resp.data["details"]

    def test_disable_blank_code_returns_400(self, tenant):
        u = JasminUserFactory()
        client = APIClient()
        client.force_authenticate(user=u)
        resp = client.post(
            "/api/auth/two-factor/disable/", data={"code": ""}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "validation_error"
        assert "code" in resp.data["details"]

    def test_regenerate_missing_code_returns_400(self, tenant):
        u = JasminUserFactory()
        client = APIClient()
        client.force_authenticate(user=u)
        resp = client.post(
            "/api/auth/two-factor/recovery-codes/regenerate/",
            data={},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "validation_error"
        assert "code" in resp.data["details"]

    def test_enroll_confirm_blank_code_returns_400(self, tenant):
        # Authenticate so ``_resolve_enrolling_user`` returns the session user
        # and is_valid is reached (an anon request without a token 401s first).
        u = JasminUserFactory()
        client = APIClient()
        client.force_authenticate(user=u)
        resp = client.post(
            "/api/auth/two-factor/enroll-confirm/", data={"code": ""}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "validation_error"
        assert "code" in resp.data["details"]


# --------------------------------------------------------------------------- #
# Step-up with STEP_UP_REQUIRES_TOTP                                           #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestStepUpWithTotp:
    PASSWORD = "Step!Up42xyz"

    @pytest.fixture(autouse=True)
    def _requires_totp(self, settings):
        settings.STEP_UP_REQUIRES_TOTP = True

    def _user(self):
        user = JasminUserFactory()
        _set_password(user, self.PASSWORD)
        return user

    def _step_up(self, user, totp_code):
        return verify_and_issue_step_up_token(
            user=user,
            password=self.PASSWORD,
            totp_code=totp_code,
            current_access_payload=None,
            ip_address="203.0.113.7",
        )

    def test_a_valid_code_issues_the_token(self, tenant):
        user = self._user()
        device = _enrol(user)

        assert self._step_up(user, _current_totp(device))

    def test_a_missing_code_is_asked_for_not_counted_as_a_failure(self, tenant):
        user = self._user()
        _enrol(user)

        with (
            patch("apps.accounts.services.step_up_service.logger") as logger,
            pytest.raises(TwoFactorCodeRequired),
        ):
            self._step_up(user, None)

        logger.warning.assert_not_called()

    def test_a_wrong_code_is_logged_and_refused(self, tenant):
        user = self._user()
        device = _enrol(user)
        # Every digit shifted: not this window's code.
        code = "".join(str((int(d) + 5) % 10) for d in _current_totp(device))

        with (
            patch("apps.accounts.services.step_up_service.logger") as logger,
            pytest.raises(TwoFactorInvalidCode),
        ):
            self._step_up(user, code)

        logger.warning.assert_called_once_with(
            "step_up.verify_failed user=%s tenant=%s ip=%s reason=totp",
            user.email,
            tenant.schema_name,
            "203.0.113.7",
        )

    def test_the_endpoint_checks_the_password_before_it_asks_for_the_code(
        self, api_client, user
    ):
        _set_password(user, self.PASSWORD)
        _enrol(user)
        url = reverse("step_up")

        wrong = api_client.post(url, {"password": "not-the-password"}, format="json")
        asked = api_client.post(url, {"password": self.PASSWORD}, format="json")

        assert wrong.status_code == status.HTTP_400_BAD_REQUEST
        assert wrong.data["code"] == "auth.invalid_credentials"
        assert asked.status_code == status.HTTP_400_BAD_REQUEST
        assert asked.data["code"] == "auth.two_factor.code_required"

    def test_without_an_active_device_the_password_is_enough(self, tenant):
        assert self._step_up(self._user(), None)
