"""DRF API for tenant-editable email templates.

Endpoints (all under ``/api/notifications/email-templates/``, mounted in
``apps/notifications/urls.py``):

    GET    .../                       List every template (with default
                                      vs. customized status, variables).
    GET    .../<slug>/                Retrieve a single template (current
                                      effective subject/body).
    PATCH  .../<slug>/                Update subject/body — sets
                                      ``is_customized=True``.
    POST   .../<slug>/reset/          Drop the override; revert to the
                                      shipped default.
    POST   .../<slug>/test_send/      Send a real email to the requesting
                                      user (or a passed recipient).

Authorization: only ``IsAdmin`` (tenant admins). The endpoints work in
the active tenant schema, so each tenant's overrides stay isolated.
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.template.loader import render_to_string
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsAdmin, IsOffice, RolePermissionsMixin
from apps.shared.request_utils import auth_user, request_tenant
from core.errors import NotFoundError
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer
from core.throttling import TenantScopedRateThrottle

from .errors import (
    EmailDispatchFailed,
    EmailTemplateNotFound,
    TestSendNoRecipient,
    UnsupportedLanguage,
)
from .models import BackgroundJob, EmailLog, EmailTemplate
from .query_params import validate_query_params
from .registry import all_specs, get_spec
from .schemas import catalogue_param
from .serializers import (
    BackgroundJobSerializer,
    EmailLogPurposesSerializer,
    EmailLogSerializer,
    EmailTemplateDetailSerializer,
    EmailTemplateListItemSerializer,
    EmailTemplateTestSendResponseSerializer,
    EmailTemplateUpdateSerializer,
    TestSendSerializer,
)
from .template_spec import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    EmailTemplateSpec,
    normalize_language,
    template_path,
)

logger = logging.getLogger(__name__)


class EmailTestSendThrottle(TenantScopedRateThrottle):
    """Scope-bound throttle for the per-template ``test_send`` action.

    DRF's ``ScopedRateThrottle`` keys off ``view.throttle_scope`` for
    function views; on viewset actions we attach a custom throttle
    class via ``@action(throttle_classes=[...])`` so the action
    scope doesn't apply to the rest of the viewset's endpoints
    (which would otherwise share the rate budget). The scope name
    matches ``DEFAULT_THROTTLE_RATES["email_test_send"]``.
    """

    scope = "email_test_send"


# Shared OpenAPI parameter for the ``?language=`` query string. Declared
# here so drf-spectacular surfaces it on every endpoint and orval bakes it
# into the generated client signature.
LANGUAGE_PARAM = catalogue_param(
    "language",
    description="Two-letter language code. Defaults to 'en'.",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_language() -> str:
    """Return the current tenant's main language, or DEFAULT_LANGUAGE.

    Uses ``connection.tenant`` (django-tenants) which is set on every
    request in a tenant schema. Outside a tenant context (public schema, or
    ``schema_context`` in tasks and tests) it is a FakeTenant without
    ``tenant_language``, which falls back to DEFAULT_LANGUAGE.
    """
    from core.tenant_db import connection

    tenant = connection.tenant
    raw = getattr(tenant, "tenant_language", None)
    lang = normalize_language(raw)
    logger.info(
        "email_templates: tenant=%s tenant_language=%r resolved=%r",
        connection.schema_name,
        raw,
        lang,
    )
    if lang:
        return lang
    return DEFAULT_LANGUAGE


def _resolve_language(request: Request) -> str:
    """Pick the language from ``?language=`` or fall back to tenant default."""
    raw = validate_query_params(request, optional=["language"])["language"]
    explicit = normalize_language(raw)
    if explicit:
        return explicit
    if raw and raw.strip():
        # A value that was sent but cannot be mapped must not fall through to
        # the tenant default: these endpoints write and delete the override row
        # for the language they resolve, so a typo would edit or drop the
        # tenant's own template instead of the one the caller named.
        raise UnsupportedLanguage(
            f"Unsupported language '{raw}'.",
            field="language",
            details={"language": raw},
        )
    return _tenant_language()


def _read_default(spec: EmailTemplateSpec, language: str) -> tuple[str, str]:
    """Read the shipped default ``.<lang>.html`` / ``.<lang>.txt`` raw.

    Falls back to the default language file if the requested language
    isn't shipped.
    """
    from django.template import TemplateDoesNotExist, TemplateSyntaxError

    def _read(ext: str) -> str:
        for lang in (language, DEFAULT_LANGUAGE):
            path = template_path(spec.default_template, lang, ext)
            try:
                return render_to_string(path, {})
            except TemplateDoesNotExist:
                logger.info("email_templates: missing %s, trying fallback", path)
                continue
            except TemplateSyntaxError, ValueError, TypeError, OSError:
                # A real syntax/render error — log loudly so we don't
                # silently fall back to the wrong language.
                logger.exception(
                    "email_templates: render error for %s — falling back", path
                )
                continue
        return ""

    return _read("html"), _read("txt")


def _serialize_detail(
    spec: EmailTemplateSpec,
    override: EmailTemplate | None,
    language: str,
) -> dict[str, Any]:
    default_html, default_text = _read_default(spec, language)
    is_customized = bool(override and override.is_customized)
    # Language-aware default subject — mirror EmailService._resolve_template so
    # the editor shows the English default when ?language=en, not always German.
    default_subject = (
        spec.default_subject_en
        if language == "en" and spec.default_subject_en
        else spec.default_subject
    )
    return {
        "slug": spec.slug,
        "label": spec.label,
        "description": spec.description,
        "language": language,
        "available_languages": list(SUPPORTED_LANGUAGES),
        "subject": (
            override.subject if is_customized and override.subject else default_subject
        ),
        "body_html": (override.body_html if is_customized else default_html),
        "body_text": (override.body_text if is_customized else default_text),
        "default_subject": default_subject,
        "default_body_html": default_html,
        "default_body_text": default_text,
        "is_customized": is_customized,
        "updated_at": override.updated_at if override else None,
        "variables": [
            {
                "name": variable.name,
                "label": variable.label,
                "description": variable.description,
            }
            for variable in spec.variables
        ],
    }


# ---------------------------------------------------------------------------
# ViewSet
# ---------------------------------------------------------------------------


class EmailTemplateViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """Tenant admin CRUD for email templates."""

    read_permission = IsAdmin
    write_permission = IsAdmin
    lookup_field = "slug"
    lookup_value_regex = r"[\w.]+"

    @extend_schema(
        operation_id="notifications_email_templates_list",
        tags=["notifications"],
        responses={
            200: EmailTemplateListItemSerializer(many=True),
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    )
    def list(self, request: Request) -> Response:
        overrides = EmailTemplate.objects.all()
        # Group customized languages per slug.
        custom_by_slug: dict[str, list[str]] = {}
        latest_update: dict[str, Any] = {}
        for override in overrides:
            if override.is_customized:
                custom_by_slug.setdefault(override.slug, []).append(override.language)
            prev = latest_update.get(override.slug)
            if prev is None or override.updated_at > prev:
                latest_update[override.slug] = override.updated_at
        items = []
        for spec in all_specs():
            slug = spec.slug
            items.append(
                {
                    "slug": slug,
                    "label": spec.label,
                    "description": spec.description,
                    "category": spec.category,
                    "available_languages": list(SUPPORTED_LANGUAGES),
                    "customized_languages": sorted(custom_by_slug.get(slug, [])),
                    "updated_at": latest_update.get(slug),
                }
            )
        return Response(items)

    @extend_schema(
        operation_id="notifications_email_templates_retrieve",
        tags=["notifications"],
        parameters=[LANGUAGE_PARAM],
        responses={
            200: EmailTemplateDetailSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def retrieve(self, request: Request, slug: str) -> Response:
        try:
            spec = get_spec(slug)
        except KeyError as exc:
            raise EmailTemplateNotFound(
                f"Email template '{slug}' does not exist."
            ) from exc
        language = _resolve_language(request)
        override = EmailTemplate.objects.filter(slug=slug, language=language).first()
        return Response(_serialize_detail(spec, override, language))

    @extend_schema(
        operation_id="notifications_email_templates_partial_update",
        tags=["notifications"],
        parameters=[LANGUAGE_PARAM],
        request=EmailTemplateUpdateSerializer,
        responses={
            200: EmailTemplateDetailSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def partial_update(self, request: Request, slug: str) -> Response:
        try:
            spec = get_spec(slug)
        except KeyError as exc:
            raise EmailTemplateNotFound(
                f"Email template '{slug}' does not exist."
            ) from exc
        serializer = EmailTemplateUpdateSerializer(
            data=request.data, partial=True, context={"spec": spec}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        language = _resolve_language(request)

        override, _ = EmailTemplate.objects.get_or_create(slug=slug, language=language)
        if "subject" in data:
            override.subject = data["subject"]
        if "body_html" in data:
            override.body_html = data["body_html"]
        if "body_text" in data:
            override.body_text = data["body_text"]
        override.is_customized = True
        override.updated_by = auth_user(request)
        override.save()
        return Response(_serialize_detail(spec, override, language))

    @extend_schema(
        operation_id="notifications_email_templates_reset",
        tags=["notifications"],
        parameters=[LANGUAGE_PARAM],
        request=None,
        responses={
            200: EmailTemplateDetailSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def reset(self, request: Request, slug: str) -> Response:
        """Discard the tenant override for the requested language."""
        try:
            spec = get_spec(slug)
        except KeyError as exc:
            raise EmailTemplateNotFound(
                f"Email template '{slug}' does not exist."
            ) from exc
        language = _resolve_language(request)
        EmailTemplate.objects.filter(slug=slug, language=language).delete()
        return Response(_serialize_detail(spec, None, language))

    @extend_schema(
        operation_id="notifications_email_templates_test_send",
        tags=["notifications"],
        parameters=[LANGUAGE_PARAM],
        request=TestSendSerializer,
        responses={
            200: EmailTemplateTestSendResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
            502: ErrorResponseSerializer,
        },
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="test_send",
        throttle_classes=[EmailTestSendThrottle],
    )
    def test_send(self, request: Request, slug: str) -> Response:
        """Send a real email with the current saved template + sample context
        to the requesting user, or to the tenant's contact address when the
        body names it as ``recipient``."""
        try:
            spec = get_spec(slug)
        except KeyError as exc:
            raise EmailTemplateNotFound(
                f"Email template '{slug}' does not exist."
            ) from exc

        serializer = TestSendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = auth_user(request)
        recipient = serializer.validated_data.get("recipient") or user.email
        if not recipient:
            raise TestSendNoRecipient("No recipient available.")

        from apps.shared.tenants.email_service import (
            EmailService,
            allowed_test_recipients,
        )
        from apps.shared.tenants.errors import TestEmailRecipientNotAllowed
        from apps.shared.tenants.onboarding_emails import EmailCategory

        # The template's body is the caller's to write, so any other recipient
        # would make this a way to mail anyone from the tenant's domain.
        if recipient.strip().lower() not in allowed_test_recipients(
            user.email, request_tenant(request).email
        ):
            raise TestEmailRecipientNotAllowed(
                "Test emails can only be sent to your own account email "
                "or the tenant contact email."
            )

        # A test send goes out in onboarding mode too, whatever the slug.
        ok = EmailService().send_email(
            slug=slug,
            to_emails=[recipient],
            context=dict(spec.sample),
            purpose=f"test:{slug}",
            language=_resolve_language(request),
            category=EmailCategory.TEST_SEND,
        )
        if not ok:
            raise EmailDispatchFailed("Failed to send test email — check server logs.")
        return Response({"detail": f"Test email sent to {recipient}."})


class BackgroundJobViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """Polling endpoint for ``BackgroundJob`` rows.

    Read-only; rows are created by the views that enqueue work and
    updated by Huey workers. Office staff can poll any job in their
    tenant — finer-grained "only the job I started" filtering is
    deliberate non-MVP (the table is tenant-scoped, so cross-tenant
    leakage is impossible at the schema level).
    """

    read_permission = IsOffice
    write_permission = IsOffice
    lookup_field = "pk"

    @extend_schema(
        operation_id="notifications_jobs_retrieve",
        tags=["notifications"],
        parameters=[
            OpenApiParameter(name="id", location=OpenApiParameter.PATH, type=str)
        ],
        responses={
            200: BackgroundJobSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        try:
            job = BackgroundJob.objects.get(pk=pk)
        except (BackgroundJob.DoesNotExist, DjangoValidationError) as exc:
            # ``pk`` is a UUID column: an id that isn't a valid UUID fails in
            # the field's ``to_python`` with Django's ValidationError, which
            # the exception handler would otherwise render as a 400. Answer
            # 404 either way — the "exists vs malformed" distinction isn't
            # the client's business.
            raise NotFoundError("Job not found") from exc
        return Response(BackgroundJobSerializer(job).data)


class EmailLogViewSet(RolePermissionsMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only audit log of every outbound email in this tenant.

    Supports filter params:
      * ``recipient`` — case-insensitive partial match
      * ``purpose``   — exact purpose as logged: the template slug for most
        sends (e.g. ``commissioning.offer``), a purpose of the send's own for
        others (e.g. ``invoice:reseller``, ``test:smtp``); ``purposes/`` lists
        those the log holds
      * ``status``    — exact status choice (sent, failed, suppressed, …)
    """

    read_permission = IsOffice
    write_permission = IsOffice
    serializer_class = EmailLogSerializer
    pagination_class = OptionalLimitOffsetPagination

    @extend_schema(
        tags=["notifications"],
        parameters=[
            catalogue_param(
                "recipient",
                description="Case-insensitive partial match on the recipient address.",
            ),
            catalogue_param(
                "purpose",
                description=(
                    "Exact purpose as logged: the template slug for most sends "
                    "(e.g. commissioning.offer), a purpose of the send's own for "
                    "others (e.g. invoice:reseller, test:smtp). The purposes "
                    "endpoint lists those the log holds."
                ),
            ),
            catalogue_param(
                "status",
                description="Exact delivery status.",
            ),
        ],
        responses={200: EmailLogSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(
        operation_id="notifications_email_logs_purposes",
        tags=["notifications"],
        responses={
            200: EmailLogPurposesSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"], url_path="purposes")
    def purposes(self, request: Request) -> Response:
        """Every purpose the log holds — what the purpose filter can find."""
        purposes = (
            EmailLog.objects.exclude(purpose="")
            .order_by("purpose")
            .values_list("purpose", flat=True)
            .distinct()
        )
        return Response(EmailLogPurposesSerializer({"purposes": list(purposes)}).data)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return EmailLog.objects.none()

        queryset = EmailLog.objects.all()

        if self.action != "list":
            # The three filters below scope the LIST. The detail route addresses
            # one log row by id, so applying them there would 404 a row that
            # exists (or 400 the call) over a parameter it never reads.
            return queryset

        params = validate_query_params(
            self.request, optional=["recipient", "purpose", "status"]
        )

        if recipient := params["recipient"]:
            queryset = queryset.filter(recipient__icontains=recipient)
        if purpose := params["purpose"]:
            # ``purpose`` is a free-form CharField (no choices) — passthrough.
            queryset = queryset.filter(purpose=purpose)
        if status_value := params["status"]:
            queryset = queryset.filter(status=status_value)

        return queryset
