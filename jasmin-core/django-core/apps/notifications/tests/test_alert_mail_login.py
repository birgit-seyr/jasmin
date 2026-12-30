"""Tests for ``apps.notifications.tasks.check_alert_mail_login``.

The task logs in to the platform's SMTP server and pushes "up" to the Uptime
Kuma push URL in ``KUMA_PUSH_SMTP_URL``. The push must follow a successful
login only, as the monitor alerts on the missing one.
"""

from __future__ import annotations

import smtplib
from unittest import mock

import pytest
from django.core.exceptions import ImproperlyConfigured

from apps.notifications import tasks as notification_tasks

PUSH_URL = "http://uptime-kuma:3001/api/push/smtp-token"
HUEY_PUSH_URL = "http://uptime-kuma:3001/api/push/huey-token"


@pytest.fixture(autouse=True)
def _credentials(settings):
    settings.EMAIL_HOST_USER = "alerts@example.com"
    settings.EMAIL_HOST_PASSWORD = "secret"


@pytest.fixture
def get_connection():
    with mock.patch.object(notification_tasks, "get_connection") as patched:
        yield patched


@pytest.fixture
def urlopen():
    with mock.patch("urllib.request.urlopen") as patched:
        yield patched


def test_nothing_happens_when_url_unset(get_connection, urlopen, monkeypatch):
    monkeypatch.delenv("KUMA_PUSH_SMTP_URL", raising=False)
    # The worker's own monitor must not be told "up" by this task.
    monkeypatch.setenv("KUMA_PUSH_HUEY_URL", HUEY_PUSH_URL)
    notification_tasks.check_alert_mail_login.call_local()
    get_connection.assert_not_called()
    urlopen.assert_not_called()


def test_nothing_happens_when_url_blank(get_connection, urlopen, monkeypatch):
    monkeypatch.setenv("KUMA_PUSH_SMTP_URL", "  ")
    notification_tasks.check_alert_mail_login.call_local()
    get_connection.assert_not_called()
    urlopen.assert_not_called()


def test_login_pushes_up_and_sends_no_mail(get_connection, urlopen, monkeypatch):
    monkeypatch.setenv("KUMA_PUSH_SMTP_URL", PUSH_URL)
    monkeypatch.setenv("KUMA_PUSH_HUEY_URL", HUEY_PUSH_URL)
    notification_tasks.check_alert_mail_login.call_local()

    connection = get_connection.return_value
    connection.__enter__.assert_called_once()
    connection.__exit__.assert_called_once()
    connection.send_messages.assert_not_called()
    connection.__enter__.return_value.send_messages.assert_not_called()
    urlopen.assert_called_once()
    (url,), _ = urlopen.call_args
    assert url == PUSH_URL + "?status=up&msg=OK"


def test_failed_login_raises_and_pushes_nothing(get_connection, urlopen, monkeypatch):
    monkeypatch.setenv("KUMA_PUSH_SMTP_URL", PUSH_URL)
    connection = get_connection.return_value
    connection.__enter__.side_effect = smtplib.SMTPAuthenticationError(535, b"no")
    with pytest.raises(smtplib.SMTPAuthenticationError):
        notification_tasks.check_alert_mail_login.call_local()
    urlopen.assert_not_called()


def test_the_smtp_backend_logs_in_with_the_configured_account(
    urlopen, monkeypatch, settings
):
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    monkeypatch.setenv("KUMA_PUSH_SMTP_URL", PUSH_URL)
    with mock.patch("smtplib.SMTP") as smtp, mock.patch("smtplib.SMTP_SSL", smtp):
        notification_tasks.check_alert_mail_login.call_local()
    smtp.return_value.login.assert_called_once_with("alerts@example.com", "secret")
    urlopen.assert_called_once()


@pytest.mark.parametrize("name", ["EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD"])
def test_an_empty_credential_raises_and_pushes_nothing(
    name, get_connection, urlopen, monkeypatch, settings
):
    monkeypatch.setenv("KUMA_PUSH_SMTP_URL", PUSH_URL)
    setattr(settings, name, "")
    with pytest.raises(ImproperlyConfigured):
        notification_tasks.check_alert_mail_login.call_local()
    get_connection.assert_not_called()
    urlopen.assert_not_called()
