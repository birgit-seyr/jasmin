"""``createsuperadmin``: creates — or, with ``--update-if-exists``, resets — a
platform super-admin login in the public schema. Django's ``createsuperuser``
can't: it targets the tenant user model. ``--bootstrap`` is the container-boot
mode: it creates the first login only while none exists.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.core.management import call_command
from django.core.management.base import CommandError
from django_tenants.utils import schema_context

from apps.shared.super_admin.models import SuperAdmin

EMAIL = "ops.admin@example.com"
SECOND_EMAIL = "second.admin@example.com"
PASSWORD = "a-long-enough-password"
NEW_PASSWORD = "another-long-password"

ALERT = "apps.shared.super_admin.management.commands.createsuperadmin.alert_operator"
# The ``super_admin`` logger does not propagate, so caplog never sees it.
LOGGER = "apps.shared.super_admin.management.commands.createsuperadmin.logger"


def _run(**options) -> str:
    out = StringIO()
    with schema_context("public"):
        call_command("createsuperadmin", stdout=out, **options)
    return out.getvalue()


def _admin() -> SuperAdmin:
    with schema_context("public"):
        return SuperAdmin.objects.get(email=EMAIL)


@pytest.mark.django_db
class TestCreateSuperAdmin:
    def test_creates_an_active_login(self, _tenant_schema):
        output = _run(
            email="  Ops.Admin@Example.com ",
            password=PASSWORD,
            first_name="Ops",
            last_name="Admin",
        )

        admin = _admin()
        assert admin.is_active
        assert admin.check_password(PASSWORD)
        assert (admin.first_name, admin.last_name) == ("Ops", "Admin")
        assert f"Created SuperAdmin {EMAIL}" in output

    def test_an_existing_email_is_refused(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)

        with pytest.raises(CommandError, match="already exists"):
            _run(email=EMAIL, password=NEW_PASSWORD)

        assert _admin().check_password(PASSWORD)

    def test_update_if_exists_resets_the_password_and_reactivates(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD, first_name="Ops", last_name="Admin")
        with schema_context("public"):
            SuperAdmin.objects.filter(email=EMAIL).update(is_active=False)

        output = _run(email=EMAIL, password=NEW_PASSWORD, update_if_exists=True)

        admin = _admin()
        assert admin.is_active
        assert admin.check_password(NEW_PASSWORD)
        # Names left out keep their stored values.
        assert (admin.first_name, admin.last_name) == ("Ops", "Admin")
        assert f"Updated existing SuperAdmin {EMAIL}" in output

    @pytest.mark.parametrize(
        "email, password, message",
        [
            ("not-an-email", PASSWORD, "Invalid email"),
            (EMAIL, "too-short", "at least 10 characters"),
            (EMAIL, "12345678901", "entirely numeric"),
        ],
    )
    def test_invalid_input_creates_nothing(
        self, _tenant_schema, email, password, message
    ):
        with pytest.raises(CommandError, match=message):
            _run(email=email, password=password)

        with schema_context("public"):
            assert not SuperAdmin.objects.filter(email=email).exists()

    def test_no_password_and_no_terminal_is_refused(self, _tenant_schema, monkeypatch):
        monkeypatch.setattr("sys.stdin", io.StringIO())

        with pytest.raises(CommandError, match="stdin is not a TTY"):
            _run(email=EMAIL)

        with schema_context("public"):
            assert not SuperAdmin.objects.filter(email=EMAIL).exists()


def _run_capturing_stderr(**options) -> tuple[str, str]:
    out, err = StringIO(), StringIO()
    with schema_context("public"):
        call_command("createsuperadmin", stdout=out, stderr=err, **options)
    return out.getvalue(), err.getvalue()


@pytest.mark.django_db
class TestBootstrap:
    """The boot path never undoes a rotation or a deactivation."""

    @pytest.fixture(autouse=True)
    def _no_super_admins(self, _tenant_schema):
        with schema_context("public"):
            SuperAdmin.objects.all().delete()

    @pytest.fixture(autouse=True)
    def _no_password_in_the_environment(self, monkeypatch):
        # The boot path reads it there; one set where the suite runs would
        # fill every case that passes none.
        monkeypatch.delenv("DJANGO_SUPERUSER_PASSWORD", raising=False)

    def test_creates_the_first_login(self):
        output = _run(email=EMAIL, password=PASSWORD, bootstrap=True)

        admin = _admin()
        assert admin.is_active
        assert admin.check_password(PASSWORD)
        assert f"Created SuperAdmin {EMAIL}" in output

    def test_takes_the_password_from_the_environment(self, monkeypatch):
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)

        _run(email=EMAIL, bootstrap=True)

        assert _admin().check_password(PASSWORD)

    def test_an_existing_login_keeps_its_password_and_deactivation(self):
        _run(email=EMAIL, password=PASSWORD, first_name="Ops")
        with schema_context("public"):
            SuperAdmin.objects.filter(email=EMAIL).update(is_active=False)

        output = _run(
            email=EMAIL, password=NEW_PASSWORD, first_name="Other", bootstrap=True
        )

        admin = _admin()
        assert not admin.is_active
        assert admin.check_password(PASSWORD)
        assert admin.first_name == "Ops"
        assert "leaving every account untouched" in output

    def test_another_super_admin_stops_the_bootstrap_email_coming_back(self):
        _run(email="someone.else@example.com", password=PASSWORD)

        _run(email=EMAIL, password=PASSWORD, bootstrap=True)

        with schema_context("public"):
            assert not SuperAdmin.objects.filter(email=EMAIL).exists()

    @pytest.mark.parametrize(
        "options",
        [{}, {"email": EMAIL}, {"password": PASSWORD}],
        ids=["nothing-set", "no-password", "no-email"],
    )
    def test_missing_settings_print_a_hint_without_failing(self, options):
        _out, err = _run_capturing_stderr(bootstrap=True, **options)

        assert "No SuperAdmin exists yet" in err
        with schema_context("public"):
            assert not SuperAdmin.objects.exists()

    def test_missing_settings_are_fine_once_a_super_admin_exists(self):
        _run(email=EMAIL, password=PASSWORD)

        _out, err = _run_capturing_stderr(bootstrap=True)

        assert err == ""
        assert _admin().check_password(PASSWORD)

    def test_a_leftover_password_that_still_signs_in_names_the_account(
        self, monkeypatch
    ):
        _run(email=EMAIL, password=PASSWORD)
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)

        _out, err = _run_capturing_stderr(bootstrap=True, email=EMAIL)

        assert "still the password of" in err
        assert EMAIL in err
        assert PASSWORD not in err
        assert _admin().check_password(PASSWORD)

    def test_a_leftover_password_that_was_changed_only_asks_to_be_emptied(
        self, monkeypatch
    ):
        _run(email=EMAIL, password=PASSWORD)
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", NEW_PASSWORD)

        _out, err = _run_capturing_stderr(bootstrap=True, email=EMAIL)

        assert "is still set" in err
        assert "still the password of" not in err
        assert EMAIL not in err
        assert NEW_PASSWORD not in err

    def test_a_deactivated_login_is_not_named(self, monkeypatch):
        _run(email=EMAIL, password=PASSWORD)
        with schema_context("public"):
            SuperAdmin.objects.filter(email=EMAIL).update(is_active=False)
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)

        _out, err = _run_capturing_stderr(bootstrap=True, email=EMAIL)

        assert "still the password of" not in err
        assert "is still set" in err

    def test_the_comparison_leaves_an_outdated_hash_as_it_is(self, monkeypatch):
        _run(email=EMAIL, password=PASSWORD)
        encoded = PBKDF2PasswordHasher().encode(
            PASSWORD, "saltsaltsalt", iterations=1000
        )
        with schema_context("public"):
            SuperAdmin.objects.filter(email=EMAIL).update(password=encoded)
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)

        _out, err = _run_capturing_stderr(bootstrap=True, email=EMAIL)

        assert "still the password of" in err
        assert _admin().password == encoded

    def test_the_first_login_is_logged_without_a_mail(self):
        with mock.patch(ALERT) as alert, mock.patch(LOGGER) as log:
            _run(email=EMAIL, password=PASSWORD, bootstrap=True)

        log.warning.assert_called_once_with(
            "superadmin.account.%s user=%s", "created", EMAIL
        )
        alert.assert_not_called()

    def test_refuses_update_if_exists(self):
        with pytest.raises(CommandError, match="never updates"):
            _run(email=EMAIL, password=PASSWORD, bootstrap=True, update_if_exists=True)

    def test_a_policy_violating_password_creates_nothing(self):
        with pytest.raises(CommandError, match="at least 10 characters"):
            _run(email=EMAIL, password="too-short", bootstrap=True)

        with schema_context("public"):
            assert not SuperAdmin.objects.exists()


@pytest.mark.django_db
class TestListAndDeactivate:
    def test_list_shows_state_and_last_sign_in(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)
        _run(email=SECOND_EMAIL, password=PASSWORD)
        with schema_context("public"):
            SuperAdmin.objects.filter(email=EMAIL).update(
                last_login=datetime(2026, 4, 3, 9, 30, tzinfo=UTC)
            )
            SuperAdmin.objects.filter(email=SECOND_EMAIL).update(is_active=False)

        output = _run(list=True)

        # Other tests may have left accounts of their own.
        lines = {
            line.split()[0]: line
            for line in output.splitlines()
            if line.startswith((EMAIL, SECOND_EMAIL))
        }
        assert f"{EMAIL}  active" in lines[EMAIL]
        assert "last sign-in 2026-04-03" in lines[EMAIL]
        assert f"{SECOND_EMAIL}  inactive" in lines[SECOND_EMAIL]
        assert "last sign-in never" in lines[SECOND_EMAIL]
        assert _admin().is_active

    def test_deactivate_closes_the_login_and_keeps_the_password(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)

        output = _run(email=EMAIL, deactivate=True)

        admin = _admin()
        assert not admin.is_active
        assert admin.check_password(PASSWORD)
        assert f"Deactivated SuperAdmin {EMAIL}" in output

    def test_deactivate_finds_an_address_stored_with_capitals(self, _tenant_schema):
        stored = "Ops.Admin@example.com"
        with schema_context("public"):
            SuperAdmin.objects.create_user(email=stored, password=PASSWORD)

        _run(email=EMAIL, deactivate=True)

        with schema_context("public"):
            assert not SuperAdmin.objects.get(email=stored).is_active

    def test_deactivate_of_an_unknown_address_is_refused(self, _tenant_schema):
        with pytest.raises(CommandError, match="No SuperAdmin"):
            _run(email="nobody.here@example.com", deactivate=True)

    def test_deactivate_needs_an_email(self, _tenant_schema):
        with pytest.raises(CommandError, match="needs --email"):
            _run(deactivate=True)

    @pytest.mark.parametrize(
        "options",
        [
            {"list": True, "deactivate": True},
            {"list": True, "bootstrap": True},
            {"deactivate": True, "update_if_exists": True, "email": EMAIL},
        ],
        ids=["both", "list-at-boot", "deactivate-and-reset"],
    )
    def test_list_and_deactivate_run_on_their_own(self, _tenant_schema, options):
        _run(email=EMAIL, password=PASSWORD)

        with pytest.raises(CommandError, match="on their own"):
            _run(**options)

        assert _admin().is_active


@pytest.mark.django_db
class TestAccountTrail:
    """Creating, resetting or deactivating an account leaves a log line that
    names it and mails the operator without naming it."""

    def test_creating_logs_the_account_and_mails_the_operator(self, _tenant_schema):
        with mock.patch(ALERT) as alert, mock.patch(LOGGER) as log:
            _run(email=EMAIL, password=PASSWORD)

        log.warning.assert_called_once_with(
            "superadmin.account.%s user=%s", "created", EMAIL
        )
        alert.assert_called_once()
        subject, message = alert.call_args.args
        assert subject == "Super-admin account created"
        assert EMAIL not in subject + message

    def test_a_reset_is_recorded(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)

        with mock.patch(ALERT) as alert, mock.patch(LOGGER) as log:
            _run(email=EMAIL, password=NEW_PASSWORD, update_if_exists=True)

        log.warning.assert_called_once_with(
            "superadmin.account.%s user=%s", "reset", EMAIL
        )
        subject, message = alert.call_args.args
        assert subject == "Super-admin account reset"
        assert EMAIL not in subject + message

    def test_a_deactivation_is_recorded(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)

        with mock.patch(ALERT) as alert, mock.patch(LOGGER) as log:
            _run(email=EMAIL, deactivate=True)

        log.warning.assert_called_once_with(
            "superadmin.account.%s user=%s", "deactivated", EMAIL
        )
        subject, message = alert.call_args.args
        assert subject == "Super-admin account deactivated"
        assert EMAIL not in subject + message

    def test_a_refused_run_and_a_listing_record_nothing(self, _tenant_schema):
        _run(email=EMAIL, password=PASSWORD)

        with mock.patch(ALERT) as alert, mock.patch(LOGGER) as log:
            with pytest.raises(CommandError, match="already exists"):
                _run(email=EMAIL, password=NEW_PASSWORD)
            _run(list=True)

        alert.assert_not_called()
        log.warning.assert_not_called()


@pytest.mark.django_db
def test_email_is_required_outside_bootstrap(_tenant_schema):
    with pytest.raises(CommandError, match="--email is required"):
        _run(password=PASSWORD)
