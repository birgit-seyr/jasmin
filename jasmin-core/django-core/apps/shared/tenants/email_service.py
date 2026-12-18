from __future__ import annotations

import logging
import smtplib
import uuid
from datetime import timedelta
from email.utils import quote
from functools import cached_property
from typing import TYPE_CHECKING, Any

from django.core.mail import EmailMultiAlternatives
from django.template import Context, Engine, TemplateDoesNotExist, TemplateSyntaxError
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.shared.host_capabilities import has_email_records
from apps.shared.html_sanitizer import sanitize_email_html

from .models import TenantEmailConfig
from .onboarding_emails import EmailCategory, suppressed_by_onboarding_mode

if TYPE_CHECKING:
    # A host may leave this app out, and its models can't be imported there:
    # at runtime only behind ``has_email_records``.
    from apps.notifications.models import EmailLog, EmailTemplate

logger = logging.getLogger(__name__)

# Mirrors EmailLog.subject / EmailTemplate.subject CharField max_length — the
# rendered subject is truncated to this before logging so the DB never silently
# cuts it.
_SUBJECT_MAX_LENGTH = 512

# The characters a display name in an address may hold only inside quotes
# (RFC 5322 "specials").
_DISPLAY_NAME_SPECIALS = frozenset('()<>[]:;@\\,."')


def _from_address(name: str, address: str) -> str:
    """``name <address>``, the name quoted where it has to be: "Hof e.V." or
    "Obst, Gemüse & mehr" is no valid sender without quotes, and Django refuses
    to send from one. A name stored with its own quotes stays as it is."""
    has_quotes = len(name) > 1 and name.startswith('"') and name.endswith('"')
    if has_quotes or _DISPLAY_NAME_SPECIALS.isdisjoint(name):
        return f"{name} <{address}>"
    return f'"{quote(name)}" <{address}>'


def _build_message_id(from_email: str) -> str:
    """Generate an RFC 5322 ``Message-ID`` header for an outgoing email.

    Format is ``<uuid4@domain>``. The ``domain`` is taken from the
    ``from_email`` so bounce processors / Postfix logs can correlate
    the ID against the sending tenant's mail domain. Falls back to
    ``jasmin.local`` if ``from_email`` has no ``@`` (mis-configured
    tenant).
    """
    domain = from_email.rsplit("@", 1)[-1].strip() if "@" in from_email else ""
    if not domain:
        domain = "jasmin.local"
    return f"<{uuid.uuid4()}@{domain}>"


def capture_tenant_email_context() -> dict:
    """Snapshot the current (real) tenant's email-relevant attributes.

    Call this in a request / synchronous context where ``connection.tenant``
    is a real :class:`Tenant`. The returned dict is JSON-safe and meant to be
    threaded through Huey ``task_kwargs`` to a worker, where
    ``connection.tenant`` is a ``FakeTenant`` exposing only ``schema_name`` /
    ``tenant_type`` — so ``name`` / ``tenant_language`` / ``domains`` are NOT
    recoverable on the worker. Bulk-send tasks therefore capture this at
    enqueue time and pass it through instead of reading ``connection.tenant``.

    Keys: ``tenant_name``, ``tenant_language`` (2-char, may be ``""``),
    ``bank_details`` (``"IBAN / BIC"``), ``frontend_base_url``.
    """
    from apps.shared.tenant_urls import frontend_base_url, tenant_name
    from core.tenant_db import connection

    tenant = connection.tenant
    language = getattr(tenant, "tenant_language", "").strip().lower()[:2]
    iban = getattr(tenant, "iban", "") or ""
    bic = getattr(tenant, "sepa_creditor_bic", "")
    bank_details = " / ".join(part for part in [iban, bic] if part)

    return {
        "tenant_name": tenant_name(),
        "tenant_language": language,
        "bank_details": bank_details,
        "frontend_base_url": frontend_base_url(),
    }


def _template_override(slug: str, language: str) -> EmailTemplate | None:
    """The tenant's own template for ``slug`` in ``language``, else in the
    default language; None where it has none or the deployment keeps none."""
    if not has_email_records():
        return None

    from django.db.models import Case, IntegerField, Q, Value, When

    from apps.notifications.models import EmailTemplate
    from apps.notifications.template_spec import DEFAULT_LANGUAGE

    # Both languages in a SINGLE query. A deterministic rank (requested=0,
    # fallback=1) picks the preferred row — not an alphabetical order_by, which
    # would only happen to work for some code pairs.
    return (
        EmailTemplate.objects.filter(
            Q(language=language) | Q(language=DEFAULT_LANGUAGE),
            slug=slug,
            is_customized=True,
        )
        .annotate(
            _lang_rank=Case(
                When(language=language, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("_lang_rank")
        .first()
    )


def _create_log_rows(to_emails: list[str], **values: Any) -> list[EmailLog]:
    """One EmailLog row per recipient, all in one INSERT; none where the
    deployment keeps no email log."""
    if not has_email_records():
        return []

    from apps.notifications.models import EmailLog

    return EmailLog.objects.bulk_create(
        [EmailLog(recipient=address, **values) for address in to_emails]
    )


def _update_log_rows(log_rows: list[EmailLog], **values: Any) -> None:
    """Set ``values`` on every row in one UPDATE."""
    if not log_rows:
        return

    from apps.notifications.models import EmailLog

    EmailLog.objects.filter(pk__in=[row.pk for row in log_rows]).update(**values)


def _resolve_template(
    slug: str,
    context: dict,
    language: str,
    *,
    language_explicit: bool = False,
) -> tuple[str, str, str, str]:
    """Return (subject_template, html, text, log_template_name).

    Lookup order for a given (slug, language):
        1. DB override for (slug, language) — safe Mustache renderer.
        2. DB override for (slug, DEFAULT_LANGUAGE) — safe Mustache.
        3. File ``<stem>.<language>.html`` — Django renderer.
        4. File ``<stem>.<DEFAULT_LANGUAGE>.html`` — Django renderer.
    Same fallback applies independently to .html and .txt.

    ``language_explicit`` marks a language the caller asked for by name
    (e.g. the recipient's ``user_language``) rather than one resolved
    from the tenant default. An explicitly requested language must win:
    steps 2 and 3 swap, so the shipped requested-language file outranks
    a DB override in the fallback language. With ``language_explicit=
    False`` the order above is unchanged.

    Where the deployment keeps no templates of its tenants
    (``has_email_records``), only steps 3 and 4 apply, with the spec's
    ``hosted_template`` as the stem if it has one. The registry and the
    renderer hold no models, so they load there too.
    """
    from apps.notifications import template_renderer
    from apps.notifications.registry import get_spec
    from apps.notifications.template_spec import DEFAULT_LANGUAGE, template_path

    spec = get_spec(slug)
    stem = spec.default_template
    if spec.hosted_template and not has_email_records():
        stem = spec.hosted_template

    # Pick the subject in the send language so it matches the (per-language)
    # body. ``default_subject`` is German; ``default_subject_en`` (when set) is the
    # English one. Mirrors the body's language fallback (→ German default).
    default_subject = (
        spec.default_subject_en
        if language == "en" and spec.default_subject_en
        else spec.default_subject
    )

    # 1 & 2: DB override (requested lang, then fallback lang).
    override = _template_override(slug, language)

    # Shipped Django template for a single (language, ext); None on miss.
    def _render_file(lang: str, ext: str) -> str | None:
        try:
            template = Engine.get_default().get_template(template_path(stem, lang, ext))
            # A text body keeps "&" as it is: no mail client decodes "&amp;" there.
            return template.render(Context(context, autoescape=ext != "txt"))
        except (
            TemplateDoesNotExist,
            TemplateSyntaxError,
            ValueError,
            TypeError,
            OSError,
        ):
            return None

    if override and override.body_html:
        # An explicitly requested language must win: when the only DB
        # override is in the fallback language, the shipped file in the
        # requested language outranks it — otherwise a tenant's German
        # override would shadow the shipped English body on an explicit
        # English send.
        if language_explicit and override.language != language:
            requested_file_html = _render_file(language, "html")
            if requested_file_html is not None:
                return (
                    default_subject,
                    requested_file_html,
                    _render_file(language, "txt") or "",
                    slug,
                )
        # Sanitised after substitution: the HTML parser would move a
        # placeholder standing in a table's body out of the table, and every
        # inserted value is escaped text or allowlisted server-built markup.
        html = sanitize_email_html(
            template_renderer.render(override.body_html, context)
        )
        text = (
            template_renderer.render(override.body_text, context, plain_text=True)
            if override.body_text
            else ""
        )
        subject_tpl = override.subject or default_subject
        return subject_tpl, html, text, slug

    # 3 & 4: shipped Django template, with fallback to default lang.
    def _render_or_fallback(ext: str) -> str:
        for lang in (language, DEFAULT_LANGUAGE):
            rendered = _render_file(lang, ext)
            if rendered is not None:
                return rendered
        return ""

    html = _render_or_fallback("html")
    text = _render_or_fallback("txt")
    return default_subject, html, text, slug


def _comparable_smtp_host(host: str | None) -> str:
    """``host`` for comparing with another host name: without surrounding
    whitespace or the trailing dot of a fully qualified name, and in lower
    case, as DNS ignores case. A non-ASCII host becomes ``""``, since
    lower-casing turns some non-ASCII letters (the Kelvin sign) into ASCII
    ones."""
    host = host or ""
    if not host.isascii():
        return ""
    return host.strip().lower().removesuffix(".")


def _is_platform_smtp_server(host: str | None, port: int | None) -> bool:
    """Whether a tenant's SMTP ``host`` and ``port`` are the platform's own
    ``EMAIL_HOST`` and ``EMAIL_PORT``. A missing port counts as ``EMAIL_PORT``,
    the port Django's backend connects to when given none. False where the
    platform has no such account: a host that configures ``MAILERS`` has none
    of the ``EMAIL_*`` settings."""
    from django.conf import settings

    platform_host = _comparable_smtp_host(getattr(settings, "EMAIL_HOST", ""))
    return (
        bool(platform_host)
        and _comparable_smtp_host(host) == platform_host
        and (port or settings.EMAIL_PORT) == settings.EMAIL_PORT
    )


class EmailService:
    """Service for sending emails in multi-tenant environment.

    Constructed with the tenant's ``schema_name`` (defaults to the active
    request's schema). Note that this is the django-tenants schema name,
    NOT ``Tenant.id`` — :class:`TenantEmailConfig` is therefore looked up
    via ``tenant__schema_name``.
    """

    def __init__(self, schema_name: str | None = None):
        if schema_name is None:
            from core.tenant_db import connection

            schema_name = connection.tenant.schema_name
        self.schema_name = schema_name
        # Whether the last ``send_email`` call was suppressed by onboarding mode
        # rather than failing, so a caller can log it as expected.
        self.last_send_suppressed = False

    @cached_property
    def config(self) -> TenantEmailConfig | None:
        """The tenant's active email config, read on first use. A send that
        onboarding mode suppresses never reads it, so a tenant that has no
        config yet logs no error for that send."""
        return self._get_config()

    def _get_config(self) -> TenantEmailConfig | None:
        """Get tenant email config from the DB.

        Not cached beyond the service instance: a shared cache creates a real
        invalidation hazard (admin updates SMTP creds → emails keep going to
        the old SMTP until it expires) for a marginal perf win (~1ms per send).
        Revisit if a future bulk-send workload makes per-send DB lookup
        hot.
        """
        # Scoped chokepoint (TenantEmailConfig is a SHARED/public-schema table
        # — never read it without a tenant scope).
        config = TenantEmailConfig.get_active_for_schema(self.schema_name)
        if config is None:
            logger.error("email.config_missing tenant=%s", self.schema_name)
        return config

    def send_email(
        self,
        to_emails: list[str],
        context: dict,
        slug: str,
        subject: str | None = None,
        from_email: str | None = None,
        from_name: str | None = None,
        reply_to: str | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        attachments: list[tuple] | None = None,
        priority: str = "normal",
        purpose: str = "",
        related_object_type: str = "",
        related_object_id: str = "",
        language: str | None = None,
        category: EmailCategory = EmailCategory.GENERAL,
    ) -> bool:
        """Send an email using tenant's configuration.

        ``slug`` is the registry key (e.g. ``"accounts.welcome_user"``); the
        tenant can override the template through the admin UI.

        ``language`` selects which (slug, language) override / file to
        render. If omitted, falls back to the tenant's
        ``tenant_language``, then to the registry's ``DEFAULT_LANGUAGE``
        ("en"). Missing per-language files fall back to the default
        language automatically.

        ``subject`` may be provided explicitly; otherwise it is derived
        from the slug's default (or the tenant override) and rendered
        with the same context.

        ``category`` says what the send is for where the slug alone doesn't
        (``onboarding_emails.EmailCategory``). While the tenant is in
        onboarding mode, an email that is not still sent in that mode is
        suppressed: nothing is rendered or sent, one ``suppressed`` EmailLog
        row is written per ``to_emails`` recipient, ``last_send_suppressed``
        is set and False is returned.
        """
        self.last_send_suppressed = suppressed_by_onboarding_mode(
            self.schema_name, slug=slug, category=category
        )
        if self.last_send_suppressed:
            self._record_suppressed_send(
                to_emails=to_emails,
                subject=subject,
                slug=slug,
                purpose=purpose,
                related_object_type=related_object_type,
                related_object_id=related_object_id,
            )
            return False

        if not self.config:
            logger.error("email.not_sent_no_config tenant=%s", self.schema_name)
            return False

        # A tenant with no SMTP host of its own has email sending disabled —
        # we do NOT fall back to the platform ``EMAIL_*`` account (reserved for
        # ops alerts). Skip before rendering/logging; nothing goes out.
        if not self.config.has_smtp_configured:
            logger.warning(
                "Email sending disabled for tenant %s: no SMTP host configured",
                self.schema_name,
            )
            return False

        if not self.config.is_verified:
            logger.warning("email.config_unverified tenant=%s", self.schema_name)

        # Use config defaults if not provided
        from_email = from_email or self.config.from_email
        from_name = from_name or self.config.from_name
        reply_to = reply_to or self.config.reply_to_email

        from_address = _from_address(from_name, from_email)

        language, language_explicit = self._resolve_send_language(language)

        rendered = self._render_body(
            slug, context, language, language_explicit=language_explicit
        )
        if rendered is None:
            return False
        subject_tpl, html_content, text_content, log_template_name = rendered

        subject = self._resolve_subject(subject, subject_tpl, context, slug)

        # RFC 5322 Message-ID — one ID per *outgoing message*, not per
        # recipient. We stamp the same header on every EmailLog row so
        # bounce / DSN handlers can map an inbound complaint back to
        # the full set of intended recipients regardless of which row
        # the bounce was attributed to.
        message_id = _build_message_id(from_email)

        return self._build_and_send(
            to_emails=to_emails,
            subject=subject,
            text_content=text_content,
            html_content=html_content,
            from_address=from_address,
            reply_to=reply_to,
            cc=cc,
            bcc=bcc,
            attachments=attachments,
            priority=priority,
            message_id=message_id,
            log_template_name=log_template_name,
            purpose=purpose,
            slug=slug,
            related_object_type=related_object_type,
            related_object_id=related_object_id,
        )

    def _record_suppressed_send(
        self,
        *,
        to_emails: list[str],
        subject: str | None,
        slug: str,
        purpose: str,
        related_object_type: str,
        related_object_id: str,
    ) -> None:
        """Write one ``suppressed`` EmailLog row per recipient and log the
        suppression at INFO.

        Nothing is rendered, so the subject is the caller's explicit one or
        blank. EmailLog exists only in tenant schemas, so the rows are written
        only while the connection is in this service's own tenant schema.
        """
        from django_tenants.utils import get_public_schema_name

        from core.tenant_db import connection

        log_rows: list[EmailLog] = []
        active_schema = connection.schema_name
        if (
            active_schema == self.schema_name
            and active_schema != get_public_schema_name()
        ):
            log_rows = _create_log_rows(
                to_emails,
                subject=(subject or "")[:_SUBJECT_MAX_LENGTH],
                template=slug,
                purpose=purpose or slug,
                related_object_type=related_object_type,
                related_object_id=related_object_id,
                status="suppressed",
                # Why the row carries no sent_at.
                error="onboarding_mode",
            )
        # No recipient addresses in the log line (see ``_build_and_send``).
        logger.info(
            "Email suppressed in onboarding mode: recipients=%d tenant=%s "
            "slug=%s log_ids=%s",
            len(to_emails),
            self.schema_name,
            slug,
            ",".join(str(row.id) for row in log_rows) or "-",
        )

    def _resolve_send_language(self, language: str | None) -> tuple[str, bool]:
        """Resolve the effective send language and whether it was explicit.

        Resolution order: explicit (normalized) > tenant default >
        ``DEFAULT_LANGUAGE``. ``normalize_language`` maps aliases ('deu',
        'de-DE', 'german', …) to a SUPPORTED code and returns None for
        anything unsupported — so an explicit but invalid ``user_language``
        (the field is an unvalidated CharField) falls through to the
        tenant/default resolution instead of silently mis-resolving the
        template.

        The returned ``language_explicit`` flag is True when the caller
        named a language that normalized to a supported code — the resolver
        lets the shipped file in that language outrank a fallback-language DB
        override. A language resolved from the tenant default keeps the plain
        order.
        """
        from apps.notifications.template_spec import (
            DEFAULT_LANGUAGE,
            normalize_language,
        )

        language = normalize_language(language)
        language_explicit = language is not None
        if language is None:
            from core.tenant_db import connection

            # Under ``schema_context`` (Huey tasks, management commands) the
            # tenant is a FakeTenant without ``tenant_language``, which falls
            # through to DEFAULT_LANGUAGE.
            tenant = connection.tenant
            language = normalize_language(getattr(tenant, "tenant_language", None))
        if language is None:
            language = DEFAULT_LANGUAGE
        return language, language_explicit

    def _render_body(
        self,
        slug: str,
        context: dict,
        language: str,
        *,
        language_explicit: bool,
    ) -> tuple[str, str, str, str] | None:
        """Render (subject_tpl, html, text, log_template_name) for the send.

        Returns None (not a tuple) when template rendering fails, so the
        caller can short-circuit with ``return False``.
        """
        try:
            return _resolve_template(
                slug, context, language, language_explicit=language_explicit
            )
        except (
            TemplateDoesNotExist,
            TemplateSyntaxError,
            ValueError,
            TypeError,
            AttributeError,
            OSError,
        ) as exc:
            # Template render failed (missing file, syntax error,
            # context-key mismatch, ...) — log and bail. Anything outside
            # this set is a real bug and should propagate.
            logger.error(
                "Failed to render email (slug=%r): %s", slug, exc, exc_info=True
            )
            return None

    @staticmethod
    def _resolve_subject(
        subject: str | None,
        subject_tpl: str,
        context: dict,
        slug: str,
    ) -> str:
        """Render (when not explicitly given) and length-cap the subject."""
        if subject is None:
            # Render the subject template through the safe renderer too,
            # so tenant-edited subjects can use {{vars}}.
            from apps.notifications import template_renderer

            subject = (
                template_renderer.render_subject(subject_tpl, context)
                if subject_tpl
                else ""
            )

        # The rendered subject must fit EmailLog.subject / EmailTemplate.subject
        # (CharField max_length=512). Truncate + warn rather than let the DB
        # silently cut it, which would corrupt the audit trail with no signal.
        if len(subject) > _SUBJECT_MAX_LENGTH:
            logger.warning(
                "Email subject truncated to %d chars (slug=%r)",
                _SUBJECT_MAX_LENGTH,
                slug,
            )
            subject = subject[:_SUBJECT_MAX_LENGTH]
        return subject

    def _build_and_send(
        self,
        *,
        to_emails: list[str],
        subject: str,
        text_content: str,
        html_content: str,
        from_address: str,
        reply_to: str | None,
        cc: list[str] | None,
        bcc: list[str] | None,
        attachments: list[tuple] | None,
        priority: str,
        message_id: str,
        log_template_name: str,
        purpose: str,
        slug: str,
        related_object_type: str,
        related_object_id: str,
    ) -> bool:
        """Assemble the message, write EmailLog rows, send, and record status.

        Returns True on a successful send, False on an SMTP / connection /
        config failure (which is logged and stamped onto any rows created).
        """
        limit = self._hourly_limit_reached(len(to_emails))
        if limit is not None:
            # The tenant's mail provider caps sends per hour, and going past
            # the cap can get the account blocked: the email is not sent, and
            # its rows say why.
            held_back = _create_log_rows(
                to_emails,
                subject=subject[:_SUBJECT_MAX_LENGTH],
                template=log_template_name,
                purpose=purpose or slug,
                related_object_type=related_object_type,
                related_object_id=related_object_id,
                status="rate_limited",
                error=f"max_emails_per_hour={limit}",
            )
            # No recipient addresses in the log line (see below).
            logger.warning(
                "email.rate_limited recipients=%d tenant=%s purpose=%s limit=%d "
                "log_ids=%s",
                len(to_emails),
                self.schema_name,
                purpose or "-",
                limit,
                ",".join(str(row.id) for row in held_back),
            )
            return False

        # Rows are created only AFTER message setup succeeds (just before send),
        # so a failure in connection / header / attachment setup can't
        # leave behind a "pending" EmailLog that never transitions to a final
        # status (the cleanup task keeps pending rows forever). The log lives in
        # the current tenant schema — schema separation enforces isolation.
        log_rows: list[EmailLog] = []
        try:
            # Create email message
            email = EmailMultiAlternatives(
                subject=subject,
                body=text_content,
                from_email=from_address,
                to=to_emails,
                cc=cc,
                bcc=bcc,
                reply_to=[reply_to] if reply_to else None,
                connection=self._get_connection(),
            )

            # Stamp the RFC 5322 Message-ID so we control the value Postfix
            # (and downstream MTAs) record in their logs. Without this,
            # Django would let Python's email lib generate one at send-time
            # — but that ID never gets stored on our EmailLog rows, so
            # correlating bounces back to the row would be impossible.
            email.extra_headers["Message-ID"] = message_id

            # Attach HTML version
            email.attach_alternative(html_content, "text/html")

            # Add attachments if provided
            if attachments:
                for filename, content, mimetype in attachments:
                    email.attach(filename, content, mimetype)

            # Set priority headers
            if priority == "high":
                email.extra_headers["X-Priority"] = "1"
                email.extra_headers["Importance"] = "high"
            elif priority == "low":
                email.extra_headers["X-Priority"] = "5"
                email.extra_headers["Importance"] = "low"

            # Setup is done — create the audit rows now (one INSERT for all
            # recipients), then stamp the breadcrumb header from their IDs.
            log_rows = _create_log_rows(
                to_emails,
                subject=subject,
                template=log_template_name,
                purpose=purpose or slug,
                related_object_type=related_object_type,
                related_object_id=related_object_id,
                provider_message_id=message_id,
                status="pending",
            )
            if log_rows:
                email.extra_headers["X-Jasmin-Log-Ids"] = ",".join(
                    str(r.id) for r in log_rows
                )

            # Send email
            email.send(fail_silently=False)

            _update_log_rows(log_rows, status="sent", sent_at=timezone.now())

            # NB: recipient addresses + the tenant-rendered subject are PII and
            # already live in the EmailLog rows (the audit store). Logging them
            # here would leak them into app.log / stdout / error-tracker
            # breadcrumbs, beyond the reach of the GDPR scrub (which cleans the
            # DB row, not log files). Log the non-PII shape + the EmailLog pks
            # so a row can still be correlated.
            logger.info(
                "Email sent: recipients=%d tenant=%s purpose=%s log_ids=%s",
                len(to_emails),
                self.schema_name,
                purpose or "-",
                ",".join(str(r.id) for r in log_rows) or "-",
            )
            return True

        except (
            smtplib.SMTPException,
            ConnectionError,
            OSError,
            TimeoutError,
            ValueError,
            TypeError,
        ) as exc:
            # SMTP / connection / config failure. Mark every row we DID create
            # as failed (none if setup failed before their INSERT — so no
            # orphaned pending rows), then return False. Real bugs propagate.
            _update_log_rows(log_rows, status="failed", error=str(exc)[:2000])
            # Same PII reasoning as the success line above — no recipient
            # addresses in the message. ``exc_info`` is kept for debugging the
            # delivery failure (the SMTP exception may itself name a recipient,
            # but that detail is operationally necessary and stays in the
            # traceback, not in a routine PII-bearing field).
            logger.error(
                "Failed to send email: recipients=%d tenant=%s purpose=%s log_ids=%s",
                len(to_emails),
                self.schema_name,
                purpose or "-",
                ",".join(str(r.id) for r in log_rows) if log_rows else "-",
                exc_info=True,
            )
            return False

    def _hourly_limit_reached(self, recipients: int) -> int | None:
        """The tenant's ``max_emails_per_hour`` when sending to ``recipients``
        more addresses would go past it, counted over the emails sent in the
        last hour; ``None`` while there is room, no limit is set, or the
        deployment keeps no email log to count."""
        if not has_email_records():
            return None

        from apps.notifications.models import EmailLog

        limit = self.config.max_emails_per_hour if self.config else None
        if not limit or limit <= 0:
            return None
        # A row is created just before its send, so its indexed ``created_at``
        # stands in for the send time.
        sent = EmailLog.objects.filter(
            status="sent", created_at__gte=timezone.now() - timedelta(hours=1)
        ).count()
        return limit if sent + recipients > limit else None

    def _get_connection(self):
        """Open a Django SMTP connection from this tenant's stored creds."""
        from django.conf import settings

        from apps.shared.smtp_host_validator import smtp_connect_address

        backend_settings = self.config.get_backend_settings()

        # No platform fallback. Django's SMTP backend, given no host, would
        # silently fall back to ``settings.EMAIL_HOST`` (the platform account,
        # reserved for ops alerts) — refuse instead. ``send_email`` already
        # guards on ``has_smtp_configured`` before reaching here; this is the
        # authoritative backstop so no internal caller can reintroduce the
        # fallback. Caught by the send paths' except blocks → logged, False.
        if not (backend_settings["EMAIL_HOST"] or "").strip():
            raise ValueError(
                "No SMTP host configured for this tenant; refusing to fall "
                "back to the platform email account."
            )

        # Authoritative SSRF guard: re-check the tenant-supplied host at
        # send time, and connect to the address checked. Write-time validation
        # trusts a DNS resolution the tenant controls, and a stored config may
        # predate that validation. The ``ValueError`` of an internal host and
        # the ``OSError`` of one that doesn't resolve are caught by the send
        # paths' except blocks, so a blocked host fails gracefully (logged,
        # send returns False) exactly like an unreachable host.
        connect_address = smtp_connect_address(backend_settings["EMAIL_HOST"])
        backend = backend_settings["EMAIL_BACKEND"]
        pinning: dict[str, str] = {}
        if connect_address is not None:
            backend = "apps.shared.smtp_host_validator.PinnedSmtpBackend"
            pinning["connect_address"] = connect_address

        # Django's backend replaces a ``None`` username or password with the
        # platform's ``EMAIL_HOST_USER`` / ``EMAIL_HOST_PASSWORD``, and the
        # tenant chooses the host it logs in to. Only the platform's own SMTP
        # server may receive them, and only as a pair, for a config that
        # stores neither: half of each would log in as the platform's user
        # with the tenant's password, and a run of such failures can lock the
        # platform account that the operator alerts go out through. Any other
        # host, or a config storing one of the two, gets an empty one, never
        # ``None``, and Django logs in only when both are non-empty, so such a
        # config sends without a login.
        username = backend_settings["EMAIL_HOST_USER"]
        password = backend_settings["EMAIL_HOST_PASSWORD"]
        if (
            username is None
            and password is None
            and _is_platform_smtp_server(
                backend_settings["EMAIL_HOST"], backend_settings["EMAIL_PORT"]
            )
        ):
            username = settings.EMAIL_HOST_USER
            password = settings.EMAIL_HOST_PASSWORD
            # The platform's login goes out only encrypted: a server that offers
            # AUTH before STARTTLS would otherwise take it in the clear. Without
            # a platform login (dev's MailHog) there is nothing to protect.
            if (
                username
                and password
                and not (
                    backend_settings["EMAIL_USE_TLS"]
                    or backend_settings["EMAIL_USE_SSL"]
                )
            ):
                raise ValueError("The platform's login is sent only over TLS or SSL.")

        # Not through ``get_connection``: a host on Django 6.1 that configures
        # ``MAILERS`` may not name a backend there. The alias tells 6.1's SMTP
        # backend to take everything from these arguments and to read none of
        # the ``EMAIL_*`` settings, which don't exist beside ``MAILERS``; 5.2
        # ignores it.
        return import_string(backend)(
            alias="tenant",
            **pinning,
            host=backend_settings["EMAIL_HOST"],
            port=backend_settings["EMAIL_PORT"],
            username=username or "",
            password=password or "",
            use_tls=backend_settings["EMAIL_USE_TLS"],
            use_ssl=backend_settings["EMAIL_USE_SSL"],
            # Cap the connect/handshake so a slow/unreachable host can't
            # hang the worker (no timeout = block forever).
            timeout=getattr(settings, "EMAIL_TIMEOUT", 10),
        )


def assert_tenant_can_send_email() -> None:
    """Refuse an office action whose whole purpose is an email — an invitation,
    a waiting-list spot offer — while the current tenant has no SMTP host of its
    own. ``EmailService`` would skip the send, and the login, invitation or
    capacity hold the action leaves behind would wait for a message that never
    arrives. Call it before the action changes anything.

    Reads the config through the same scoped chokepoint ``EmailService`` uses,
    but not through ``EmailService.config``, which logs a missing config as an
    error — here it is an expected refusal the office can fix."""
    from core.tenant_db import connection

    config = TenantEmailConfig.get_active_for_schema(connection.tenant.schema_name)
    if config is None or not config.has_smtp_configured:
        from .errors import EmailSendingNotSetUp

        raise EmailSendingNotSetUp()
