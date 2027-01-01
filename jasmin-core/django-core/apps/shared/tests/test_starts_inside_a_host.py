"""Jasmin inside a host application that installs only part of it.

Tapir installs the commissioning and tenant apps and brings its own user model,
so importing the models of an app it leaves out raises. This suite's own process
has every app installed and couldn't notice, so the check runs in a subprocess
that configures Django with Tapir's apps and settings. The same subprocess
reports the third-party distributions those modules load, which Tapir has to
install.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

# Resolve the django-core project root, which the subprocess imports from.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# The apps, the settings and the imports are the ones Tapir has. A setting or an
# app it lacks doesn't belong here: it would hide what breaks there.
SCRIPT = """
import sys

# What the interpreter loads on its own, from site-packages' .pth files among
# them, isn't something the host installs for jasmin.
modules_at_startup = set(sys.modules)

from datetime import timedelta
from types import SimpleNamespace

import django
from cryptography.fernet import Fernet
from django.conf import settings

settings.configure(
    SECRET_KEY="only-for-this-process-" * 3,
    INSTALLED_APPS=[
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
        "django.contrib.postgres",
        "rest_framework",
        "apps.commissioning",
        "apps.shared.tenants",
        "auditlog",
        "django_otp",
        "django_otp.plugins.otp_totp",
        "django_otp.plugins.otp_static",
    ],
    # Stands in for the host's own user model.
    AUTH_USER_MODEL="auth.User",
    DATABASES={
        "default": {"ENGINE": "django.db.backends.postgresql", "NAME": "unused"}
    },
    USE_TZ=True,
    JASMIN_HOST="tapir",
    TENANT_MODEL="tenants.Tenant",
    TENANT_DOMAIN_MODEL="tenants.Domain",
    TWO_FACTOR_CHALLENGE_LIFETIME=timedelta(minutes=5),
    TWO_FACTOR_ENROLMENT_LIFETIME=timedelta(minutes=15),
    FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    INVOICE_HASH_KEY="only-for-this-process",
    INVOICE_HASH_KEY_FALLBACKS=[],
    SIMPLE_JWT={"REFRESH_TOKEN_LIFETIME": timedelta(days=7)},
    SESSION_MAX_AGE=timedelta(days=30),
    STEP_UP_TTL_SECONDS=300,
    REST_FRAMEWORK={
        "EXCEPTION_HANDLER": "core.exception_handler.jasmin_exception_handler"
    },
    TEMPLATES=[
        {
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": True,
        }
    ],
    # Django 6.1 drops every ``EMAIL_*`` setting for it; 5.2 doesn't read it.
    MAILERS={"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend"}},
    # Keeps the check of the mail server's address off the network.
    SMTP_ALLOW_PRIVATE_HOSTS=True,
)

# The host's user model imports this while the apps are still loading.
from apps.accounts.choices import ThemeChoices

django.setup()

from apps.accounts.errors import InvalidCredentials, InvalidToken
from apps.accounts.serializers import LoginRequestSerializer, LoginResponseSerializer
from apps.accounts.services.auth_service import LoginResult, _issue_login_tokens
from apps.accounts.views.auth_views import _login_payload
from apps.commissioning.errors import ShareImportFileAlreadyUsed
from apps.commissioning.models.choices import (
    DeliveryCycleOptions,
    ShareTypeVariationSizeOptions,
)
from apps.commissioning.models.managers import active_on_date_q
from apps.commissioning.services import ShareImportService
from apps.commissioning.viewsets.choices_models_viewsets import SharesDeliveryDayViewSet
from apps.commissioning.viewsets.delivery_viewsets import (
    DeliveryStationDayViewSet,
    DeliveryStationViewSet,
)
from apps.commissioning.viewsets.imports_viewsets import ExternalCodeMappingViewSet
from apps.commissioning.viewsets.shares_viewsets import (
    ShareTypeVariationViewSet,
    ShareTypeViewSet,
)
from apps.commissioning.viewsets.variation_prices_and_weights_viewsets import (
    ShareTypeVariationGrossPriceViewSet,
)
from apps.shared.auth_cookies import TENANT_REFRESH_COOKIE, set_tenant_refresh_cookie
from apps.shared.tenants.models import Tenant
from apps.shared.tenants.viewsets import TenantViewSet
from core.errors import InvalidQueryParam, JasminError
from core.exception_handler import jasmin_exception_handler

# The APIs the host routes, the modules its e-mails to resellers go through, and
# the middleware that names the person behind a change.
import apps.commissioning.services.bulk_email_direct
import apps.commissioning.services.document_email
import apps.commissioning.services.invoice_reminder
import apps.commissioning.services.offer_email_list
import apps.commissioning.tasks
import apps.commissioning.urls
import apps.commissioning.views.bulk_email_views
import apps.commissioning.views.reseller_views
import apps.shared.audit_log_middleware
import apps.shared.smtp_host_validator
import apps.shared.tenants.urls

# The change log masks in full without ``AUDITLOG_MASK_CALLABLE``.
from auditlog.diff import get_mask_function
from auditlog.registry import auditlog

from apps.shared.pii_masking import mask_for_audit_log

masked_models = [
    model
    for model in auditlog.get_models()
    if auditlog.get_model_fields(model)["mask_fields"]
]
assert masked_models
for model in masked_models:
    mask = get_mask_function(auditlog.get_model_fields(model)["mask_callable"])
    assert mask is mask_for_audit_log, model

# Raises when a migration depends on an app that isn't installed.
from django.db.migrations.loader import MigrationLoader

MigrationLoader(None)

# The host keeps the logins: no password to confirm, the role decides.
from apps.accounts.permissions import RequiresStepUp


def passes_step_up(*, signed_in):
    request = SimpleNamespace(
        user=SimpleNamespace(email="office@example.com", is_authenticated=signed_in),
        auth=None,
        path="/test/",
    )
    return RequiresStepUp().has_permission(request, view=None)


assert passes_step_up(signed_in=True) is True
assert passes_step_up(signed_in=False) is False

# An email to a reseller goes out from the shipped templates, unlogged.
import smtplib
import sys
from unittest import mock

from apps.shared.tenants.email_service import EmailService
from apps.shared.tenants.models import TenantEmailConfig

service = EmailService(schema_name="farm")
service.config = TenantEmailConfig(
    smtp_host="smtp.example.org",
    smtp_port=587,
    smtp_username="farm",
    smtp_password="secret",
    smtp_use_tls=True,
    from_email="office@example.org",
    from_name="Hof e.V.",
    max_emails_per_hour=1,
)
with mock.patch.object(smtplib, "SMTP") as smtp_server:
    sent = [
        service.send_email(
            slug=slug,
            to_emails=["shop@example.org"],
            context={"tenant_name": "Hof e.V.", "reseller": {"name": "Laden"}},
            language=language,
        )
        for slug in (
            "commissioning.offer",
            "commissioning.invoice",
            "commissioning.invoice_cancellation",
            "commissioning.delivery_note",
            "commissioning.invoice_reminder",
        )
        for language in ("de", "en")
    ]

assert sent == [True] * 10, sent
assert smtp_server.call_args.args[:2] == ("smtp.example.org", 587)
assert smtp_server.return_value.login.call_args.args == ("farm", "secret")
assert smtp_server.return_value.sendmail.call_count == 10

# The app's specs and renderer load without it; its models and what enqueues
# background jobs don't.
assert "apps.notifications.models" not in sys.modules
assert "apps.notifications.jobs" not in sys.modules

# The installed distributions the loaded modules come from.
import json
from importlib.metadata import distribution, packages_distributions
from pathlib import Path

distributions_by_top_level = packages_distributions()
modules_by_top_level = {}
for name in set(sys.modules) - modules_at_startup:
    top_level = name.partition(".")[0]
    if top_level not in sys.stdlib_module_names | {"apps", "config", "core"}:
        modules_by_top_level.setdefault(top_level, []).append(sys.modules[name])


def files_of(modules):
    return {
        Path(module.__file__).resolve()
        for module in modules
        if getattr(module, "__file__", None)
    }


loaded = set()
for top_level, modules in modules_by_top_level.items():
    candidates = distributions_by_top_level.get(top_level, [])
    if len(candidates) > 1:
        # A namespace package that several distributions fill: the ones
        # holding a module that got loaded.
        loaded_files = files_of(modules)
        candidates = [
            candidate
            for candidate in candidates
            if any(
                Path(file.locate()).resolve() in loaded_files
                for file in distribution(candidate).files or ()
            )
        ]
    loaded.update(candidates)

print("LOADED_DISTRIBUTIONS", json.dumps(sorted(loaded)))
"""

# The dependencies in pyproject.toml, the security floors on transitive ones
# among them, that the modules in SCRIPT load: what a host has to install, at
# jasmin's versions. A library's optional import that loads only because
# something else installed it isn't one of them. It is the record, so it stays
# exact.
HOST_DEPENDENCIES = [
    "brotli",
    "certifi",
    "cryptography",
    "defusedxml",
    "django",
    "django-auditlog",
    "django-encrypted-model-fields",
    "django-otp",
    "django-tenants",
    "djangorestframework",
    "djangorestframework-simplejwt",
    "drf-spectacular",
    "huey",
    "isoweek",
    "nanoid",
    "nh3",
    "openpyxl",
    "pillow",
    "psycopg",
    "python-dateutil",
    "python-stdnum",
    "redis",
    "requests",
    "sqlparse",
    "urllib3",
]


def _normalized(distribution_name: str) -> str:
    return re.sub(r"[-_.]+", "-", distribution_name).lower()


def _declared_dependencies() -> set[str]:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
        dependencies = tomllib.load(file)["tool"]["poetry"]["dependencies"]
    return {_normalized(name) for name in dependencies} - {"python"}


@pytest.fixture(scope="module")
def host_process() -> subprocess.CompletedProcess[str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"DJANGO_SETTINGS_MODULE", "JASMIN_HOST"}
    }
    return subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _output(proc: subprocess.CompletedProcess[str]) -> str:
    return f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


class TestStartsInsideAHost:
    def test_the_modules_a_host_imports_load_with_only_the_apps_it_installs(
        self, host_process
    ):
        """They load without ``apps.accounts`` and the other apps Tapir leaves
        out, the change log masks in full, the step-up check lets a signed-in
        user through there, and an email to a reseller goes out without the
        notifications app."""
        if host_process.returncode != 0:
            pytest.fail(
                "jasmin doesn't start with only the apps Tapir installs.\n"
                + _output(host_process)
            )

    def test_they_need_the_dependencies_the_host_was_told_about(self, host_process):
        """The distributions they load are exactly ``HOST_DEPENDENCIES``."""
        if host_process.returncode != 0:
            pytest.fail("The host's modules don't load.\n" + _output(host_process))
        line = next(
            line
            for line in host_process.stdout.splitlines()
            if line.startswith("LOADED_DISTRIBUTIONS ")
        )
        loaded = {
            _normalized(name)
            for name in json.loads(line.removeprefix("LOADED_DISTRIBUTIONS "))
        } & _declared_dependencies()

        new = sorted(loaded - set(HOST_DEPENDENCIES))
        gone = sorted(set(HOST_DEPENDENCIES) - loaded)
        assert not new, (
            f"The modules the host imports now load {new}. Add them to "
            "HOST_DEPENDENCIES, and to HOST-CHANGES.md under '## Unreleased' as "
            "a dependency the host has to install, with the version jasmin needs."
        )
        assert not gone, (
            f"The modules the host imports no longer load {gone}: delete them "
            "from HOST_DEPENDENCIES."
        )
        assert sorted(HOST_DEPENDENCIES) == HOST_DEPENDENCIES, (
            "Keep HOST_DEPENDENCIES sorted."
        )
