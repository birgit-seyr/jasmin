"""End-to-end test for `EmailService.send_email`.

Captures via Django's `mail.outbox` (locmem backend) and asserts:
    - Outbox grows by exactly one message.
    - Subject and body are rendered from the registered slug template.
    - Plaintext + HTML alternative are both attached.
    - From / To / Reply-To match the tenant config.
    - An `EmailLog` row is created with status=sent.

We patch `EmailService._get_connection` to use the locmem backend so the
test does not depend on a real ESP. Everything else (registry lookup,
template rendering, EmailLog creation) is exercised for real.
"""

from __future__ import annotations

import smtplib
from unittest.mock import Mock, patch

import pytest
from django.core import mail
from django.core.mail import get_connection
from django.template import Engine, TemplateDoesNotExist, TemplateSyntaxError
from django_tenants.utils import schema_context

from apps.notifications.models import EmailLog, EmailTemplate
from apps.shared.tenants.email_service import EmailService
from apps.shared.tenants.models import Tenant, TenantEmailConfig


@pytest.fixture
def email_config(tenant):
    """Minimal SMTP TenantEmailConfig wired to the locmem backend."""
    cfg = TenantEmailConfig.objects.create(
        tenant=tenant,
        smtp_host="localhost",
        smtp_port=25,
        smtp_username="",
        smtp_password="",
        smtp_use_tls=False,
        from_email="noreply@example.org",
        from_name="Test Tenant",
        reply_to_email="hello@example.org",
        is_active=True,
        is_verified=True,
    )
    return cfg


@pytest.fixture(autouse=True)
def _use_locmem_backend():
    """Force EmailService to use the in-memory backend for the test.

    Also clears the per-tenant config cache so each test starts fresh.
    """
    from django.core.cache import cache

    cache.clear()
    locmem = get_connection(backend="django.core.mail.backends.locmem.EmailBackend")
    with patch.object(EmailService, "_get_connection", return_value=locmem):
        yield
    cache.clear()


@pytest.mark.django_db
class TestEmailDispatch:
    def test_send_email_via_slug_lands_in_outbox(self, tenant, email_config):
        mail.outbox.clear()
        ok = EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org"],
            context={
                "tenant_name": "Test Tenant",
                "user": {"first_name": "Maria"},
                "reset_url": "https://app.example.org/reset/abc",
                "expires_minutes": "60",
            },
            language="en",
        )
        assert ok is True
        assert len(mail.outbox) == 1

        msg = mail.outbox[0]
        assert msg.to == ["maria@example.org"]
        # From address combines from_name + from_email.
        assert "noreply@example.org" in msg.from_email
        assert "Test Tenant" in msg.from_email
        assert msg.reply_to == ["hello@example.org"]

        # Subject is rendered from the registry default through the safe
        # renderer — it should contain the tenant_name we passed.
        assert "Test Tenant" in msg.subject

        # An HTML alternative must be attached alongside the text body.
        alt_types = [mt for _body, mt in msg.alternatives]
        assert "text/html" in alt_types

        # The reset URL must appear somewhere in the rendered body.
        full_body = msg.body + " ".join(b for b, _ in msg.alternatives)
        assert "https://app.example.org/reset/abc" in full_body

    @pytest.mark.parametrize("has_own_template", [False, True])
    def test_only_the_html_body_is_escaped(
        self, tenant, email_config, has_own_template
    ):
        mail.outbox.clear()
        if has_own_template:
            EmailTemplate.objects.update_or_create(
                slug="accounts.password_reset",
                language="en",
                defaults={
                    "subject": "Password at {{ tenant_name }}",
                    "body_html": "<p>{{ user.first_name }}: {{ reset_url }}</p>",
                    "body_text": "{{ user.first_name }}: {{ reset_url }}",
                    "is_customized": True,
                },
            )

        EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org"],
            context={
                "tenant_name": "Hof & Söhne",
                "user": {"first_name": "Anna & Tom"},
                "reset_url": "https://app.example.org/reset?a=1&b=2",
                "expires_minutes": "60",
            },
            language="en",
        )

        message = mail.outbox[0]
        html = message.alternatives[0][0]
        assert "Hof & Söhne" in message.subject
        assert "Anna & Tom" in message.body
        assert "https://app.example.org/reset?a=1&b=2" in message.body
        assert "Anna &amp; Tom" in html
        assert "Anna & Tom" not in html

    def test_an_own_template_is_sanitised_with_its_placeholders_filled(
        self, tenant, email_config
    ):
        """The server-built table rows stay inside the template's table, a
        value stays escaped text, and the template's own script, handler and
        ``javascript:`` link are dropped."""
        mail.outbox.clear()
        EmailTemplate.objects.update_or_create(
            slug="accounts.password_reset",
            language="en",
            defaults={
                "subject": "Password",
                "body_html": (
                    '<p onclick="steal()">Hi {{ user.first_name }}</p>'
                    "<script>alert(1)</script>"
                    '<table style="width: 100%;"><tbody>{{ invoices_table }}'
                    "</tbody></table>"
                    '<a href="javascript:alert(2)">Reset</a>'
                    '<a href="{{ reset_url }}">Link</a>'
                ),
                "body_text": "",
                "is_customized": True,
            },
        )

        EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org"],
            context={
                "user": {"first_name": "<b>Anna</b>"},
                "invoices_table": '<tr><td style="padding: 8px;">R-1</td></tr>',
                "reset_url": "https://app.example.org/reset?a=1&b=2",
            },
            language="en",
        )

        html = mail.outbox[0].alternatives[0][0]
        assert (
            '<table style="width: 100%;"><tbody>'
            '<tr><td style="padding: 8px;">R-1</td></tr></tbody></table>'
        ) in html
        assert "<p>Hi &lt;b&gt;Anna&lt;/b&gt;</p>" in html
        assert (
            '<a href="https://app.example.org/reset?a=1&amp;b=2" '
            'rel="noopener noreferrer">Link</a>'
        ) in html
        for dropped in ("onclick", "<script", "alert(", "javascript:"):
            assert dropped not in html

    @pytest.mark.parametrize(
        ("from_name", "sender"),
        [
            ("Test Tenant", "Test Tenant <noreply@example.org>"),
            ("Hof Grünwald", "Hof Grünwald <noreply@example.org>"),
            ("Hof e.V.", '"Hof e.V." <noreply@example.org>'),
            ("Obst, Gemüse & mehr", '"Obst, Gemüse & mehr" <noreply@example.org>'),
            ('"Hof e.V."', '"Hof e.V." <noreply@example.org>'),
            ('Hof "Sonne"', r'"Hof \"Sonne\"" <noreply@example.org>'),
        ],
    )
    def test_the_senders_name_is_quoted_where_it_has_to_be(
        self, tenant, email_config, from_name, sender
    ):
        mail.outbox.clear()
        TenantEmailConfig.objects.filter(pk=email_config.pk).update(from_name=from_name)

        sent = EmailService(schema_name=tenant.schema_name).send_email(
            slug="tenants.smtp_test",
            to_emails=["maria@example.org"],
            context={"tenant_name": "Test Tenant"},
        )

        assert sent is True
        assert mail.outbox[0].from_email == sender

    def test_send_email_creates_email_log_with_sent_status(self, tenant, email_config):
        mail.outbox.clear()
        before = EmailLog.objects.count()

        EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org", "tom@example.org"],
            context={
                "tenant_name": "Test Tenant",
                "user": {"first_name": "Maria"},
                "reset_url": "https://app.example.org/reset/abc",
                "expires_minutes": "60",
            },
            language="en",
        )

        # One EmailLog row per recipient.
        new_logs = EmailLog.objects.order_by("-id")[: EmailLog.objects.count() - before]
        assert new_logs.count() == 2
        for row in new_logs:
            assert row.status == "sent"
            assert row.sent_at is not None
            assert row.recipient in {"maria@example.org", "tom@example.org"}

    def test_unsupported_explicit_language_is_normalized(self, tenant, email_config):
        """An explicit ``language`` (e.g. an unvalidated user_language CharField)
        is normalized before template resolution — ``'deu'`` resolves as
        ``'de'`` instead of bypassing normalization and mis-resolving."""
        mail.outbox.clear()
        import apps.shared.tenants.email_service as es

        original = es._resolve_template
        seen: dict[str, str] = {}

        def spy(slug, context, language, **kwargs):
            seen["language"] = language
            return original(slug, context, language, **kwargs)

        with patch.object(es, "_resolve_template", spy):
            ok = EmailService(schema_name=tenant.schema_name).send_email(
                slug="accounts.password_reset",
                to_emails=["maria@example.org"],
                context={
                    "tenant_name": "Test Tenant",
                    "user": {"first_name": "Maria"},
                    "reset_url": "https://app.example.org/reset/abc",
                    "expires_minutes": "60",
                },
                language="deu",  # unsupported alias for German
            )

        assert ok is True
        assert seen["language"] == "de", (
            f"explicit 'deu' should normalize to 'de', got {seen['language']!r}"
        )

    def test_a_background_job_writes_in_the_farms_language(self, tenant, email_config):
        """Under ``schema_context`` the connection holds only the schema name."""
        mail.outbox.clear()
        Tenant.objects.filter(pk=tenant.pk).update(tenant_language="de")

        with schema_context(tenant.schema_name):
            sent = EmailService().send_email(
                slug="accounts.password_reset",
                to_emails=["maria@example.org"],
                context={
                    "tenant_name": "Test Tenant",
                    "user": {"first_name": "Maria"},
                    "reset_url": "https://app.example.org/reset/abc",
                    "expires_minutes": "60",
                },
            )

        assert sent is True
        assert "Hallo Maria" in mail.outbox[0].body

    @pytest.mark.usefixtures("email_config")
    @pytest.mark.parametrize("language_from_the_farm", [False, True])
    @pytest.mark.parametrize(
        ("own_language", "send_language", "expected"),
        [
            ("en", "de", "Hallo Maria"),
            ("en", "en", "Our own words, Maria"),
            ("de", "en", "Hi Maria"),
            ("de", "de", "Our own words, Maria"),
        ],
    )
    def test_an_own_template_counts_only_for_its_language(
        self, tenant, own_language, send_language, expected, language_from_the_farm
    ):
        mail.outbox.clear()
        Tenant.objects.filter(pk=tenant.pk).update(
            tenant_language=send_language if language_from_the_farm else own_language
        )
        EmailTemplate.objects.create(
            slug="accounts.password_reset",
            language=own_language,
            subject="Our own subject",
            body_html="<p>Our own words, {{ user.first_name }}</p>",
            body_text="Our own words, {{ user.first_name }}",
            is_customized=True,
        )

        with schema_context(tenant.schema_name):
            EmailService().send_email(
                slug="accounts.password_reset",
                to_emails=["maria@example.org"],
                context={
                    "tenant_name": "Test Tenant",
                    "user": {"first_name": "Maria"},
                    "reset_url": "https://app.example.org/reset/abc",
                    "expires_minutes": "60",
                },
                language=None if language_from_the_farm else send_language,
            )

        message = mail.outbox[0]
        assert expected in message.body
        assert expected in message.alternatives[0][0]
        assert (message.subject == "Our own subject") is (own_language == send_language)

    @pytest.mark.usefixtures("email_config")
    def test_an_own_template_without_a_body_sends_the_shipped_text(self, tenant):
        mail.outbox.clear()
        EmailTemplate.objects.create(
            slug="accounts.password_reset",
            language="de",
            subject="Our own subject",
            body_html="",
            body_text="",
            is_customized=True,
        )

        EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org"],
            context={
                "tenant_name": "Test Tenant",
                "user": {"first_name": "Maria"},
                "reset_url": "https://app.example.org/reset/abc",
                "expires_minutes": "60",
            },
            language="de",
        )

        assert "Hallo Maria" in mail.outbox[0].body

    @pytest.mark.parametrize(
        ("connection", "error"),
        [
            pytest.param(
                {
                    "return_value": Mock(
                        send_messages=Mock(
                            side_effect=smtplib.SMTPAuthenticationError(535, b"refused")
                        )
                    )
                },
                "SMTPAuthenticationError: ",
                id="login refused",
            ),
            pytest.param(
                {"side_effect": OSError("host not found")},
                "OSError: host not found",
                id="no connection",
            ),
        ],
    )
    def test_an_email_that_cannot_be_sent_is_logged_as_failed(
        self, tenant, email_config, connection, error
    ):
        before_ids = set(EmailLog.objects.values_list("id", flat=True))

        with patch.object(EmailService, "_get_connection", **connection):
            sent = EmailService(schema_name=tenant.schema_name).send_email(
                slug="tenants.smtp_test",
                to_emails=["maria@example.org", "tom@example.org"],
                context={"tenant_name": "Test Tenant"},
            )

        assert sent is False
        rows = EmailLog.objects.exclude(id__in=before_ids)
        assert [row.status for row in rows] == ["failed", "failed"]
        assert all(row.error.startswith(error) for row in rows)

    @pytest.mark.parametrize(
        "get_template",
        [
            pytest.param({"side_effect": TemplateSyntaxError("broken")}, id="syntax"),
            pytest.param({"side_effect": TemplateDoesNotExist("gone")}, id="missing"),
            pytest.param(
                {"return_value": Mock(render=Mock(side_effect=TypeError("broken")))},
                id="render",
            ),
        ],
    )
    def test_an_email_whose_template_cannot_be_rendered_is_not_sent(
        self, tenant, email_config, get_template
    ):
        mail.outbox.clear()
        before = EmailLog.objects.count()

        with patch.object(Engine, "get_template", **get_template):
            sent = EmailService(schema_name=tenant.schema_name).send_email(
                slug="tenants.smtp_test",
                to_emails=["maria@example.org"],
                context={"tenant_name": "Test Tenant"},
                language="en",
            )

        assert sent is False
        assert mail.outbox == []
        assert EmailLog.objects.count() == before

    def test_a_missing_german_template_falls_back_to_the_english_one(
        self, tenant, email_config
    ):
        mail.outbox.clear()
        load_template = Engine.get_template

        def without_german(engine, template_name):
            if ".de." in template_name:
                raise TemplateDoesNotExist(template_name)
            return load_template(engine, template_name)

        with patch.object(Engine, "get_template", without_german):
            sent = EmailService(schema_name=tenant.schema_name).send_email(
                slug="accounts.password_reset",
                to_emails=["maria@example.org"],
                context={
                    "tenant_name": "Test Tenant",
                    "user": {"first_name": "Maria"},
                    "reset_url": "https://app.example.org/reset/abc",
                    "expires_minutes": "60",
                },
                language="de",
            )

        assert sent is True
        assert "Hi Maria" in mail.outbox[0].body
        assert "Hi Maria" in mail.outbox[0].alternatives[0][0]

    def test_no_config_returns_false(self, tenant):
        # No TenantEmailConfig at all → service should bail out, not crash.
        ok = EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["maria@example.org"],
            context={
                "tenant_name": "Test Tenant",
                "user": {"first_name": "Maria"},
                "reset_url": "https://app.example.org/reset/abc",
                "expires_minutes": "60",
            },
        )
        assert ok is False

    def test_send_email_stamps_rfc5322_message_id(self, tenant, email_config):
        """Every outgoing message must carry a stable Message-ID
        that's mirrored on every EmailLog row, so a future bounce
        webhook can resolve `provider_message_id` back to the rows.
        """
        mail.outbox.clear()
        before_ids = set(EmailLog.objects.values_list("id", flat=True))

        EmailService(schema_name=tenant.schema_name).send_email(
            slug="accounts.password_reset",
            to_emails=["alice@example.org", "bob@example.org"],
            context={
                "tenant_name": "Test Tenant",
                "user": {"first_name": "Alice"},
                "reset_url": "https://app.example.org/reset/xyz",
                "expires_minutes": "60",
            },
            language="en",
        )

        # Header stamped on the outgoing EmailMultiAlternatives.
        assert len(mail.outbox) == 1
        message_id = mail.outbox[0].extra_headers["Message-ID"]
        assert message_id.startswith("<") and message_id.endswith(">")
        # Domain half pulls from from_email.
        assert "@example.org>" in message_id

        # Every freshly-created EmailLog row carries the same ID.
        new_logs = EmailLog.objects.exclude(id__in=before_ids)
        assert new_logs.count() == 2
        message_ids = set(new_logs.values_list("provider_message_id", flat=True))
        assert message_ids == {message_id}

    def test_message_id_is_unique_per_send(self, tenant, email_config):
        """Two separate sends must NOT collide on Message-ID."""
        mail.outbox.clear()
        service = EmailService(schema_name=tenant.schema_name)
        for _ in range(2):
            service.send_email(
                slug="accounts.password_reset",
                to_emails=["maria@example.org"],
                context={
                    "tenant_name": "Test Tenant",
                    "user": {"first_name": "Maria"},
                    "reset_url": "https://app.example.org/reset/abc",
                    "expires_minutes": "60",
                },
                language="en",
            )

        first_id = mail.outbox[0].extra_headers["Message-ID"]
        second_id = mail.outbox[1].extra_headers["Message-ID"]
        assert first_id != second_id
