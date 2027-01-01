"""Tenant-app domain errors.

All subclasses of :class:`core.errors.JasminError`, so the global
exception handler renders them as the canonical
``{code, message, field?, details?}`` body with the right HTTP status —
views raise, they don't build ``Response`` objects by hand.
"""

from __future__ import annotations

from core.errors import BadRequestError, ConflictError, RateLimitError

# --------------------------------------------------------------------------- #
# Provisioning input validation                                               #
# These guards must hold for EVERY caller of provision_tenant (HTTP serializer, #
# the dev seeder), so they live in the shared tenants layer rather than only in #
# the super-admin serializer.                                                   #
# --------------------------------------------------------------------------- #


class InvalidSchemaName(BadRequestError):
    """schema_name is malformed, or targets a reserved/platform schema
    (``public``, ``information_schema``, ``pg_*``, the configured
    ``PUBLIC_SCHEMA_NAME``)."""

    code = "tenant.invalid_schema_name"


class SchemaAlreadyExists(BadRequestError):
    """A Postgres schema with this name already exists (with or without an
    owning Tenant row). Refused up front so provisioning never migrates into —
    nor, on a later failure, ``DROP SCHEMA CASCADE``s — a schema this call did
    not create."""

    code = "tenant.schema_already_exists"


class InvalidDomain(BadRequestError):
    code = "tenant.invalid_domain"


class ReservedDomain(BadRequestError):
    """The domain's first label is the platform/super-admin subdomain, which
    would shadow platform routing."""

    code = "tenant.reserved_domain"


class WeakPassword(BadRequestError):
    """The admin password fails ``AUTH_PASSWORD_VALIDATORS``. Privileged
    (admin-capable) accounts must meet the same policy as member registration
    and password reset."""

    code = "tenant.weak_password"


class NoTenantContext(BadRequestError):
    """Request arrived without a tenant context (public schema or no
    ``request.tenant``) — tenant-scoped endpoints cannot serve it."""

    code = "tenant.no_context"


class TenantAppIconInvalid(BadRequestError):
    """The uploaded web-app launcher icon is not usable as one: over 2 MB,
    not a decodable PNG/JPEG/WEBP, not square, or outside 512-4096px.

    Square is a hard requirement rather than a crop-on-upload convenience —
    the icon is rendered by the OS launcher at an aspect ratio we do not
    control, so a non-square source would be stretched or letterboxed on the
    user's home screen with no way for us to detect it afterwards."""

    code = "tenant.app_icon_invalid"


class TenantLogoInvalid(BadRequestError):
    """An uploaded tenant logo is not a usable picture: too large, too many
    pixels, or not a decodable PNG/JPEG/WEBP/GIF.

    The file is re-encoded and renamed on the way in, because it is served from
    the tenant's own origin — a picture kept under a caller-chosen name and
    extension would be handed back with that extension's content type."""

    code = "tenant.logo_invalid"


class TenantRateLimitsInvalid(BadRequestError):
    """A tenant's rate-limit overrides must map known actions to whole-number
    ``weekly`` / ``per_minute`` caps within the allowed range."""

    code = "tenant.rate_limits_invalid"


class TenantFeatureFlagsInvalid(BadRequestError):
    """``navigation`` / ``ai`` must be an object mapping flag names to booleans.

    They are stored as free JSON, so a string, list or number would persist and
    only fail much later in the client that reads the flags."""

    code = "tenant.feature_flags_invalid"


class HrSystemTokenInvalid(BadRequestError):
    """The HR-system API token holds a character a request header can't carry
    — a space, a line break, a typographic quote, an invisible character."""

    code = "tenant.hr_system_token_invalid"


class HrSystemAddressInvalid(BadRequestError):
    """An HR-system address isn't an ``https`` address of a public server: the
    token travels with every call, and the backend never calls an internal
    address on a tenant's behalf."""

    code = "tenant.hr_system_address_invalid"


class HrSystemAddressesApart(BadRequestError):
    """The two HR-system addresses lead to different servers. The token
    travels to both, so both must lead to the one server it belongs to."""

    code = "tenant.hr_system_addresses_apart"


class YearNumberingLocked(BadRequestError):
    """A year-based numbering setting cannot be changed anymore because
    documents of the corresponding type already exist."""

    code = "tenant_settings.year_numbering_locked"


class EmptyNumberingPrefix(BadRequestError):
    """A document-numbering prefix was blanked. These are legal-document
    labels (``RE-`` on invoices, the correction prefix on stornos) — a blank
    prefix yields unlabeled, ambiguous number sequences (e.g. stornos
    rendering as bare 1, 2, 3 while invoices keep ``RE-``), so empty is
    refused. ``update_current_settings`` bypasses the serializer's
    ``allow_blank=False``, so this is enforced explicitly there."""

    code = "tenant_settings.empty_numbering_prefix"


class NumberingPrefixTooLong(BadRequestError):
    """A document prefix leaves no room for the year: with yearly numbering the
    documents' ten characters hold the prefix and "-2026"."""

    code = "tenant_settings.numbering_prefix_too_long"


class NumberingPrefixesEqual(BadRequestError):
    """Invoices and cancellations count separately, so one prefix for both gives
    two documents the same number."""

    code = "tenant_settings.numbering_prefixes_equal"


class CoopSharesBoundsInverted(BadRequestError):
    """The configured coop-share window is inverted (min > max). No member
    total can satisfy it, so every non-trial coop-share save and admin
    confirmation would be blocked for the tenant — refuse the save."""

    code = "tenant_settings.coop_shares_bounds_inverted"


class InvalidSettingsPayload(BadRequestError):
    """The ``settings`` member of the request body is not an object.

    ``update_current_settings`` reads the payload raw (no input serializer) and
    walks it as a mapping, so a string / list / number there would raise before
    a single setting name is looked at."""

    code = "tenant_settings.invalid_payload"


class InvalidSettingsValue(BadRequestError):
    """A settings value fails the model field validators (e.g.
    ``billing_due_day_of_month`` / ``sepa_collection_day_of_month`` outside
    1-28, ``season_start_week`` outside 1-53). ``update_current_settings``
    setattr's raw values and is the ONLY write path, so it must run
    ``full_clean`` explicitly — an out-of-range day would otherwise persist and
    later crash charge-schedule generation."""

    code = "tenant_settings.invalid_value"


class TestEmailRecipientMissing(BadRequestError):
    code = "email_config.test_recipient_missing"


class EmailConfigNotSetUp(BadRequestError):
    code = "email_config.not_set_up"


class EmailSendingNotSetUp(ConflictError):
    """An office action whose whole purpose is an email (an invitation, a
    waiting-list spot offer) while the tenant has no SMTP host of its own.
    Nothing would go out, so the action is refused before it creates a login
    or invitation, or holds capacity."""

    code = "email_config.sending_not_set_up"

    def __init__(self) -> None:
        super().__init__(
            "This action sends an email, and this organization has no SMTP "
            "server of its own set up yet. Set one up under Configuration → "
            "Email first."
        )


class TestEmailRecipientNotAllowed(BadRequestError):
    """Test sends are restricted to the requesting user's own email and
    the (admin-controlled) tenant contact email — a compromised office
    account must not be able to use the tenant's SMTP as a spam relay.
    The office-writable sender / reply-to addresses are deliberately
    not allowed."""

    code = "email_config.test_recipient_not_allowed"


class TestEmailSendFailed(BadRequestError):
    code = "email_config.test_send_failed"


class SmtpHostNotAllowed(BadRequestError):
    """The configured SMTP host is not a public address. Private, loopback,
    link-local and reserved targets are refused so tenant email settings cannot
    be pointed at the platform's own network."""

    code = "email_config.smtp_host_not_allowed"


class SmtpPortInvalid(BadRequestError):
    """The configured SMTP port is outside 1-65535."""

    code = "email_config.smtp_port_invalid"


class SmtpTlsSslConflict(BadRequestError):
    """STARTTLS and implicit SSL were both enabled. They are alternative
    transports, and enabling both yields a connection that never completes."""

    code = "email_config.tls_ssl_conflict"


class SmtpEncryptionRequired(BadRequestError):
    """Neither STARTTLS nor implicit SSL was enabled: the SMTP password and
    every email would reach the mail server in clear text."""

    code = "email_config.encryption_required"


# --------------------------------------------------------------------------- #
# Action rate limiting                                                         #
# Volume caps on consequential verbs (invoice/delivery-note finalization, SEPA #
# charge runs, member/user creation, subscription confirmation) that protect   #
# against a compromised office account generating legally-relevant nonsense en #
# masse. See ``apps.shared.tenants.rate_limits``.                              #
# --------------------------------------------------------------------------- #


class ActionRateLimitExceeded(RateLimitError):
    """A tenant exceeded the platform-owned volume cap for a consequential
    action. ``details`` carries the ``action``, the ``scope`` that tripped
    (``"weekly"`` / ``"per_minute"``), and the ``limit`` — enough for the client
    to show a precise message without leaking the current count."""

    code = "ratelimit.action_exceeded"

    def __init__(
        self,
        *,
        action: str,
        scope: str,
        limit: int,
        message: str = "",
    ) -> None:
        super().__init__(
            message
            or (
                f"Rate limit reached for '{action}': the {scope} cap of {limit} "
                "has been hit. This is a safety limit — if it is blocking "
                "legitimate work, a platform administrator can raise it."
            ),
            details={"action": str(action), "scope": scope, "limit": limit},
        )


__all__ = [
    "InvalidSchemaName",
    "SchemaAlreadyExists",
    "InvalidDomain",
    "ReservedDomain",
    "WeakPassword",
    "NoTenantContext",
    "TenantAppIconInvalid",
    "TenantLogoInvalid",
    "TenantRateLimitsInvalid",
    "TenantFeatureFlagsInvalid",
    "HrSystemTokenInvalid",
    "HrSystemAddressInvalid",
    "HrSystemAddressesApart",
    "YearNumberingLocked",
    "EmptyNumberingPrefix",
    "NumberingPrefixTooLong",
    "NumberingPrefixesEqual",
    "CoopSharesBoundsInverted",
    "InvalidSettingsPayload",
    "InvalidSettingsValue",
    "TestEmailRecipientMissing",
    "EmailConfigNotSetUp",
    "EmailSendingNotSetUp",
    "TestEmailRecipientNotAllowed",
    "TestEmailSendFailed",
    "SmtpHostNotAllowed",
    "SmtpPortInvalid",
    "SmtpTlsSslConflict",
    "SmtpEncryptionRequired",
    "ActionRateLimitExceeded",
]
