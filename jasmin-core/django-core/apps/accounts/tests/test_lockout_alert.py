"""A django-axes lockout emails the operator, at most once an hour."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from axes.signals import user_locked_out
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.django_db
def test_a_lockout_alerts_the_operator_once_an_hour(
    tenant, rf, mailoutbox, django_capture_on_commit_callbacks
):
    """The mail names the tenant only; the log line it points to names the
    login and the address too."""
    request = rf.post("/api/auth/login/")

    with (
        patch("apps.accounts.signals.logger") as logger,
        django_capture_on_commit_callbacks(execute=True),
    ):
        for _ in range(2):
            user_locked_out.send(
                sender=None,
                request=request,
                username="eve@example.com",
                ip_address="203.0.113.9",
            )

    [mail] = mailoutbox
    assert f"tenant '{tenant.schema_name}'" in mail.body
    assert "account.locked" in mail.body
    assert "eve@example.com" not in mail.body
    assert "203.0.113.9" not in mail.body
    logger.warning.assert_called_with(
        "account.locked tenant=%s user=%s ip=%s",
        tenant.schema_name,
        "eve@example.com",
        "203.0.113.9",
    )
