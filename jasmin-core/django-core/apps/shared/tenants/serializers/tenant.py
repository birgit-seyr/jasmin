import re
from io import BytesIO
from urllib.parse import urlsplit

from django.conf import settings
from django.core.files.base import ContentFile
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers

from apps.shared.host_capabilities import (
    host_capabilities,
    navigation_in_effect,
    share_demand_is_imported,
    terms_in_effect,
)
from apps.shared.html_sanitizer import sanitize_rich_text
from apps.shared.iban_validator import normalized_iban
from apps.shared.image_upload import normalize_uploaded_picture, strict_image_decoding
from apps.shared.languages import LanguageChoices
from apps.shared.outbound_hosts import address_origin, resolves_to_internal_address
from apps.shared.packing_mode_hooks import packing_mode_in_effect

from ..errors import (
    HrSystemAddressesApart,
    HrSystemAddressInvalid,
    HrSystemTokenInvalid,
    SmtpEncryptionRequired,
    SmtpHostNotAllowed,
    SmtpPortInvalid,
    SmtpTlsSslConflict,
    TenantAppIconInvalid,
    TenantFeatureFlagsInvalid,
    TenantLogoInvalid,
)
from ..models import PackingMode, Tenant, TenantEmailConfig, TenantSettings

# ---- Web-app launcher icon (``Tenant.app_icon``) constraints ---------------
# The stored icon is normalized to exactly one rendition, so the manifest can
# hardcode ``sizes: "512x512"`` instead of opening the file per request.
# 512 is the largest size any launcher asks for; Chrome's own installability
# floor is 144px, so this is comfortably above every consumer.
_APP_ICON_MAX_BYTES = 2 * 1024 * 1024
_APP_ICON_MIN_PX = 512
# 4096x4096 is ~16.8 MP, i.e. ~67 MB decoded as RGBA — survivable in a worker.
# Anything a launcher could want is far below this; see the decompression-bomb
# note at the check itself for why an upper bound is mandatory, not optional.
_APP_ICON_MAX_PX = 4096
_APP_ICON_RENDER_PX = 512
# Formats Pillow can decode AND that a browser can render. Deliberately not
# SVG (Pillow can't decode it, and it is an active-content format) and not
# GIF/BMP/TIFF (no benefit here, and animation has no meaning on a launcher).
_APP_ICON_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
# What Pillow raises for bytes it cannot read as an image. Its PNG plugin
# reports a corrupt chunk (bad CRC) as ``SyntaxError``; a corrupt or truncated
# compressed pixel stream surfaces as ``OSError``, and only once it is decoded.
_UNREADABLE_IMAGE_ERRORS = (UnidentifiedImageError, OSError, ValueError, SyntaxError)
# What a bearer token in a request header may hold: visible ASCII, no spaces.
_HR_SYSTEM_TOKEN = re.compile(r"[\x21-\x7e]+")
_HR_SYSTEM_ADDRESSES = ("hr_system_employees_url", "hr_system_absences_url")


def current_settings_dict(obj: Tenant) -> dict:
    """Return the merged current-version overlay from TenantSettings,
    or an empty dict if the tenant has no settings row yet."""
    instance = TenantSettings.get_current_settings(obj)
    return instance.to_dict() if instance else {}


def _merged_settings_dict(obj: Tenant, current_overlay: dict) -> dict:
    """Flat dict consumed by the frontend ``useTenant().getSetting(key)``.

    Combines tenant-level scalars + the already-resolved ``TenantSettings``
    overlay (passed in so the current-settings query isn't run twice per
    serialized tenant — once for ``settings`` and again for
    ``current_settings``).
    """
    merged: dict = {
        "currency": obj.currency,
        "timezone": obj.timezone,
        "tenant_language": obj.tenant_language,
        "date_format": obj.date_format,
        "time_format": obj.time_format,
        "csv_format": obj.csv_format,
        "number_locale": obj.number_locale,
        # The modules in effect, which a host can fix whatever the row stores.
        "navigation": navigation_in_effect(obj.navigation or {}),
        "ai": obj.ai or {},
        "allow_upload_for_data_lists": obj.allow_upload_for_data_lists,
        "uses_hr_system": obj.uses_hr_system,
        # Tenant identity scalar — surfaced here so ``getSetting`` can gate the
        # ListSellers organic-certificate columns on whether the tenant is itself
        # organic-certified (also exposed top-level for the public Impressum).
        "organic_control_number": obj.organic_control_number,
    }
    merged.update(current_overlay)
    # The mode in effect, which a host can fix whatever the row stores.
    merged["uploads_weekly_share_amount"] = share_demand_is_imported(
        bool(current_overlay.get("uploads_weekly_share_amount", False))
    )
    # The packing mode the share sizes are packed in; the row's own stands in
    # only while there are none.
    merged["packing_mode"] = packing_mode_in_effect(
        obj, current_overlay.get("packing_mode", PackingMode.BOXES)
    )
    merged.update(
        terms_in_effect(
            current_overlay.get("station_term"), current_overlay.get("share_term")
        )
    )
    return merged


class HostCapabilitiesSerializer(serializers.Serializer):
    """What this deployment offers (``apps.shared.host_capabilities``)."""

    support_tickets = serializers.BooleanField(read_only=True)
    gdpr = serializers.BooleanField(read_only=True)
    user_accounts = serializers.BooleanField(read_only=True)
    operating_mode_choice = serializers.BooleanField(read_only=True)
    legal_notice = serializers.BooleanField(read_only=True)
    web_app = serializers.BooleanField(read_only=True)
    manual_share_import = serializers.BooleanField(read_only=True)
    delivery_stations = serializers.BooleanField(read_only=True)
    about = serializers.BooleanField(read_only=True)
    module_choice = serializers.BooleanField(read_only=True)
    share_types = serializers.BooleanField(read_only=True)
    commissioning_data_group = serializers.BooleanField(read_only=True)
    general_configuration = serializers.BooleanField(read_only=True)
    email_templates = serializers.BooleanField(read_only=True)


class HostCapabilitiesMixin:
    """The ``capabilities`` getter every tenant payload shares. They are a fact
    about the deployment, not the tenant, and reveal nothing about it, so the
    anonymous payload carries them too: the frontend needs them before login."""

    @extend_schema_field(HostCapabilitiesSerializer)
    def get_capabilities(self, obj: Tenant) -> dict[str, bool]:
        return host_capabilities()


class _TenantSettingsOverlayMixin:
    """Shared ``current_settings`` / ``settings`` getters that resolve the
    TenantSettings overlay ONCE per object instead of once per field. Cached
    per object pk on the serializer instance so list responses don't re-query
    per row."""

    def _settings_overlay(self, obj: Tenant) -> dict:
        cache = self.__dict__.setdefault("_settings_overlay_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = current_settings_dict(obj)
        return cache[obj.pk]

    def get_current_settings(self, obj: Tenant) -> dict:
        return self._settings_overlay(obj)

    def get_settings(self, obj: Tenant) -> dict:
        return _merged_settings_dict(obj, self._settings_overlay(obj))


class TenantSerializer(
    HostCapabilitiesMixin, _TenantSettingsOverlayMixin, serializers.ModelSerializer
):
    """Full tenant payload — office tier only on read, admin-only on write.

    Read by:
      * Office UI (``ConfigurationGeneral``, ``ConfigurationEmail``,
        reseller PDF generation) — these pages need ``iban`` /
        ``sepa_*`` / ``uid`` / ``organic_control_number`` /
        ``email_for_orders`` to render.
      * Admin UI when PATCHing the same fields.

    NOT read by staff / gardener / member / customer pages.
    ``TenantViewSet.get_serializer_class`` routes callers outside the office
    tier to ``TenantNonStaffReadSerializer`` so those fields aren't shipped
    to roles whose UI doesn't consume them — even though the JWT is still
    tenant-scoped (no cross-tenant leak), the operational-internal fields
    shouldn't ride along on every ``useTenant()`` fetch they make.

    The ``settings`` / ``current_settings`` overlays live here, not on
    ``CurrentTenantSerializer``, so anonymous callers don't receive tenant
    operational config.
    """

    current_settings = serializers.SerializerMethodField()
    settings = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()
    # A model PROPERTY, so ``fields = "__all__"`` would not pick it up on its
    # own. It has to ride along here too: this is the payload
    # ``refreshTenantFull()`` swaps in after login, and without the field the
    # frontend would lose the icon stamp the moment a session authenticates.
    app_icon_version = serializers.CharField(read_only=True)
    # Constrained to the languages the platform actually renders UI strings and
    # email templates for — the same ``LanguageChoices`` source
    # ``accounts.user_language`` and the super-admin create serializer use. The
    # column is a plain 8-character ``CharField``, so under ``fields =
    # "__all__"`` an admin PATCH could store any string, and every later locale
    # lookup would silently fall back instead of rejecting the value on write.
    #
    # No ``default``: an omitted key must stay OUT of ``validated_data`` so a
    # partial update leaves the stored language alone. Blank stays accepted —
    # ``apps.shared.invitations`` and ``tenants.email_service`` read ``""`` as
    # "no tenant preference" and fall back to their own default.
    tenant_language = serializers.ChoiceField(
        choices=LanguageChoices.choices, required=False, allow_blank=True
    )
    # Write-only, as the SMTP password: the browser only learns whether one is
    # stored. A blank value leaves the stored token alone (see ``validate``),
    # ``null`` removes it.
    hr_system_api_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=500,
    )
    has_hr_system_api_token = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = "__all__"
        # System-owned / routing-critical columns an admin PATCH must never
        # rewrite via this tenant-facing serializer:
        #   * ``schema_name`` is the django-tenants routing key — changing it
        #     desyncs the resolver from the real Postgres schema and breaks
        #     every subsequent request for the tenant.
        #   * ``is_active`` (de)activation is a super-admin-only operation
        #     (``TenantManagementViewSet`` / ``UpdateTenantRequestSerializer``);
        #     a tenant admin flipping it here would self-lock the org out.
        #   * ``id`` is the primary key; ``created_at`` / ``updated_at`` are
        #     auto-managed timestamps.
        #   * ``action_rate_limit_overrides`` is the platform-owned ceiling for
        #     the abuse rate-limits. It lives on the public Tenant row precisely
        #     so the office/admin tier CANNOT raise its own caps; a tenant PATCH
        #     must never write it (only the super-admin platform may). The model
        #     field is also ``editable=False`` as a belt-and-braces backstop.
        read_only_fields = (
            "id",
            "schema_name",
            "is_active",
            "created_at",
            "updated_at",
            "action_rate_limit_overrides",
        )

    def get_has_hr_system_api_token(self, obj: Tenant) -> bool:
        return bool(obj.hr_system_api_token)

    def validate_iban(self, value):
        return normalized_iban(value) if value else value

    # The two texts the public privacy and legal-notice pages show as HTML.
    def validate_privacy_policy_html(self, value):
        return sanitize_rich_text(value)

    def validate_legal_notice_extra_html(self, value):
        return sanitize_rich_text(value)

    def validate_hr_system_api_token(self, value):
        if value and not _HR_SYSTEM_TOKEN.fullmatch(value):
            raise HrSystemTokenInvalid(
                "The token may hold visible ASCII characters only, no spaces.",
                field="hr_system_api_token",
            )
        return value

    def validate_hr_system_employees_url(self, value):
        return self._hr_system_address(value, "hr_system_employees_url")

    def validate_hr_system_absences_url(self, value):
        return self._hr_system_address(value, "hr_system_absences_url")

    def _hr_system_address(self, value: str, field: str) -> str:
        """An HR-system address: blank, or ``https`` on a public host. A stored
        one sent back unchanged isn't looked up again; the sync checks the host
        each time it calls anyway, as DNS can change in between."""
        if not value or (self.instance and value == getattr(self.instance, field)):
            return value
        address = urlsplit(value)
        if address.scheme != "https" or resolves_to_internal_address(address.hostname):
            raise HrSystemAddressInvalid(
                "An HR-system address must be an https address of a public server.",
                field=field,
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get("hr_system_api_token") == "":
            del attrs["hr_system_api_token"]
        self._keep_hr_system_token_with_its_server(attrs)
        return attrs

    def _keep_hr_system_token_with_its_server(self, attrs: dict) -> None:
        """The token travels to the HR system's server with every sync, so it
        stays with that one server: the one the stored addresses lead to. Both
        addresses must lead to the same server. An address changed to lead
        anywhere else, or cleared, drops a stored token the same request
        doesn't replace, and so does the first address given to a token stored
        before any: whoever may change the addresses can't have the stored
        token sent to a server of their own. Filling in the second address on
        the first one's server keeps it."""
        stored = {
            field: getattr(self.instance, field, "") if self.instance else ""
            for field in _HR_SYSTEM_ADDRESSES
        }
        final = {field: attrs.get(field, stored[field]) for field in stored}
        if len({address_origin(a) for a in final.values() if a}) > 1:
            changed = [field for field in _HR_SYSTEM_ADDRESSES if field in attrs]
            raise HrSystemAddressesApart(
                "Both HR-system addresses must lead to the same server.",
                field=(changed or ["hr_system_absences_url"])[0],
            )
        token_server = next(
            (address_origin(address) for address in stored.values() if address),
            None,
        )
        moved = any(
            final[field] != stored[field]
            and (token_server is None or address_origin(final[field]) != token_server)
            for field in _HR_SYSTEM_ADDRESSES
            if field in attrs
        )
        if (
            moved
            and "hr_system_api_token" not in attrs
            and self.instance is not None
            and self.instance.hr_system_api_token
        ):
            attrs["hr_system_api_token"] = None

    def validate_logo(self, value):
        """Accept only a raster picture, and store a re-encode of it.

        The stored file is served from the tenant's own origin with a
        Content-Type derived from its extension, so a picture kept under a
        caller-chosen name (a real PNG uploaded as ``x.html``) would be handed
        back as that type. The helper re-encodes to the detected format under
        a generated name, so neither the uploader's bytes nor their file name
        reach storage.
        """
        return normalize_uploaded_picture(
            value, error_cls=TenantLogoInvalid, field="logo"
        )

    def validate_bio_logo(self, value):
        """Same picture normalization as ``logo`` — see ``validate_logo``."""
        return normalize_uploaded_picture(
            value, error_cls=TenantLogoInvalid, field="bio_logo"
        )

    def validate_navigation(self, value):
        return self._validate_feature_flags(value, "navigation")

    def validate_ai(self, value):
        return self._validate_feature_flags(value, "ai")

    def _validate_feature_flags(self, value, field):
        """A flag group is an object mapping a flag name to an on/off value.

        The group is free JSON, so a string, list or number would persist here
        and only fail much later in the client that reads the flags (a string
        has a ``length``, so it survives every "is anything configured?" test
        on the way).

        Unknown flag names stay allowed — the group grows with the UI. And the
        configuration page echoes the whole tenant row back on every save, so a
        group that arrives unchanged is accepted as-is and only a value the
        request actually changes has to satisfy the rule; otherwise one stored
        oddity would block every later edit of an unrelated field.
        """
        stored = getattr(self.instance, field, None) if self.instance else None
        if value == stored:
            return value

        if not isinstance(value, dict):
            raise TenantFeatureFlagsInvalid(
                "Expected an object mapping flag names to true/false.",
                field=field,
            )

        stored_flags = stored if isinstance(stored, dict) else {}
        for flag, flag_value in value.items():
            if flag in stored_flags and flag_value == stored_flags[flag]:
                continue
            if not isinstance(flag_value, bool):
                raise TenantFeatureFlagsInvalid(
                    f"The flag '{flag}' must be true or false.",
                    field=field,
                )
        return value

    def validate_app_icon(self, value):
        """Enforce square / minimum-size / format, then normalize.

        DRF's auto-mapped ``ImageField`` already runs Pillow's ``verify()``
        via ``django.forms.ImageField``, but that only proves "decodes as an
        image" — it says nothing about dimensions, aspect ratio or byte size.

        On success the ORIGINAL upload is discarded and a re-encoded
        512x512 PNG is stored in its place. Normalizing on write is what keeps
        ``TenantManifestView`` free of any per-request image work.
        """
        # ``None`` is the clear-the-field path (``PATCH {"app_icon": null}``
        # from ``usePictureUpload``); ``""`` is DRF's empty-multipart form of
        # the same thing. Neither is an upload to validate.
        if not value:
            return value

        if value.size > _APP_ICON_MAX_BYTES:
            raise TenantAppIconInvalid(
                f"The app icon exceeds the "
                f"{_APP_ICON_MAX_BYTES // (1024 * 1024)} MB limit."
            )

        # ``verify()`` is the cheap structural check, but it leaves the image
        # object unusable — every real read needs a second ``open()``.
        try:
            value.seek(0)
            probe = Image.open(value)
            probe.verify()
        except _UNREADABLE_IMAGE_ERRORS:
            raise TenantAppIconInvalid(
                "The app icon could not be read as an image."
            ) from None

        image_format = (probe.format or "").upper()
        if image_format not in _APP_ICON_FORMATS:
            raise TenantAppIconInvalid(
                "The app icon must be a PNG, JPEG or WEBP image."
            )

        value.seek(0)
        image = Image.open(value)
        width, height = image.size
        if width != height:
            raise TenantAppIconInvalid(
                f"The app icon must be square — this one is {width}x{height}."
            )
        if width < _APP_ICON_MIN_PX:
            raise TenantAppIconInvalid(
                f"The app icon must be at least {_APP_ICON_MIN_PX}x"
                f"{_APP_ICON_MIN_PX} pixels — this one is {width}x{height}."
            )
        # Upper bound, and it is a DoS guard rather than a UX nicety: the byte
        # cap above does NOT bound pixels, because flat-colour PNG compresses
        # roughly 3500:1. A 12000x12000 single-colour PNG is ~40 KB on the wire
        # — square, over the minimum, under 2 MB, structurally valid — and the
        # decode below would allocate ~1 GB in a gunicorn worker shared by
        # every tenant. Pillow does not stop it either: 144 MP sits in the
        # warning-only band between MAX_IMAGE_PIXELS and the 2x threshold that
        # raises DecompressionBombError. Django's own forms.ImageField
        # deliberately stops at verify() for exactly this reason, so anything
        # that goes on to decode must impose its own ceiling.
        #
        # ``image.size`` is read from the header, so rejecting here costs
        # nothing — this MUST stay above the convert()/resize() below.
        if width > _APP_ICON_MAX_PX:
            raise TenantAppIconInvalid(
                f"The app icon must be at most {_APP_ICON_MAX_PX}x"
                f"{_APP_ICON_MAX_PX} pixels — this one is {width}x{height}."
            )

        # RGBA so a transparent source keeps its transparency; LANCZOS because
        # a launcher icon is downscaled far enough for the filter to matter.
        #
        # ``convert()`` is the first real decode. ``verify()`` above checks
        # chunk checksums but never decompresses, so a file with intact
        # checksums and corrupt or truncated pixel data only fails here.
        try:
            with strict_image_decoding():
                rendered = image.convert("RGBA").resize(
                    (_APP_ICON_RENDER_PX, _APP_ICON_RENDER_PX),
                    Image.Resampling.LANCZOS,
                )
        except _UNREADABLE_IMAGE_ERRORS:
            raise TenantAppIconInvalid(
                "The app icon could not be read as an image."
            ) from None
        buffer = BytesIO()
        rendered.save(buffer, format="PNG", optimize=True)
        # Rewind the original too: on any later failure the upload handler
        # still expects a readable file object.
        value.seek(0)
        return ContentFile(buffer.getvalue(), name="app_icon.png")


class TenantNonStaffReadSerializer(
    HostCapabilitiesMixin, _TenantSettingsOverlayMixin, serializers.ModelSerializer
):
    """Narrowed tenant payload for reads outside the office tier (member,
    customer, staff, gardener).

    Carries everything those UIs actually consume:

      * Identity + branding: ``id``, ``schema_name``, ``name``,
        ``description``, ``logo``, ``bio_logo``, ``is_active``,
        ``created_at``
      * Locale / formatting: ``tenant_language``, ``currency``,
        ``timezone``, ``date_format``, ``time_format``, ``csv_format``,
        ``number_locale``
      * UX bootstrap, inside ``settings``: ``navigation``, ``ai``,
        ``allow_upload_for_data_lists``, ``uses_hr_system``
      * GDPR impressum (rendered by the default privacy-policy template):
        ``address``, ``zip_code``, ``city``, ``country``, ``email``,
        ``phone_number``, ``website``, ``privacy_policy_html``
      * Public legal-notice ("Impressum") identity block — § 5 DDG /
        § 18 MStV. Legally-public facts the public ``PublicLegalNotice``
        page renders for signed-in roles too: ``organic_control_number``,
        ``uid`` (VAT id), ``register_type`` / ``register_number`` /
        ``register_court``, ``legal_representatives``, ``supervisory_board``,
        ``content_responsible``, ``participates_in_dispute_resolution``,
        ``auditing_association``, ``professional_association``,
        ``legal_notice_extra_html``
      * Settings overlay: ``settings`` / ``current_settings`` (so
        ``useTenant().getSetting(...)`` works the same as for the office)

    Deliberately omitted (office/admin-only; no member, customer, staff or
    gardener page reads them off the tenant), among them:

      * Banking: ``iban``, ``sepa_creditor_id``, ``sepa_creditor_name``,
        ``sepa_creditor_bic``
      * Operational-internal: ``email_for_orders``,
        ``fiscal_year_start_month``, the HR system addresses,
        ``updated_at``

    If a future feature outside the office tier needs one of those, surface it
    via a dedicated endpoint (e.g. an explicit "SEPA mandate context"
    response) rather than widening this serializer.
    """

    current_settings = serializers.SerializerMethodField()
    settings = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()
    # Members and customers see the installed app icon too — this serializer is
    # what their session gets after login, so dropping the field here would
    # leave every non-staff install on the platform fallback.
    app_icon_version = serializers.CharField(read_only=True)

    class Meta:
        model = Tenant
        fields = [
            # Identity + branding
            "id",
            "schema_name",
            "name",
            "description",
            "logo",
            "bio_logo",
            "app_icon_version",
            "is_active",
            # The first year the week and year selectors offer
            "created_at",
            # Locale / formatting
            "tenant_language",
            "currency",
            "timezone",
            "date_format",
            "time_format",
            "csv_format",
            "number_locale",
            # GDPR impressum (rendered by the public privacy-policy template)
            "address",
            "zip_code",
            "city",
            "country",
            "email",
            "phone_number",
            "website",
            "privacy_policy_html",
            # Public legal-notice ("Impressum") block — § 5 DDG / § 18 MStV.
            # These are legally-public identity facts (register, VAT id, organic
            # control number, representatives), rendered by the public
            # ``PublicLegalNotice`` page for any signed-in role too.
            "legal_form",
            "organic_control_number",
            "uid",
            "register_type",
            "register_number",
            "register_court",
            "legal_representatives",
            "supervisory_board",
            "content_responsible",
            "participates_in_dispute_resolution",
            "auditing_association",
            "professional_association",
            "legal_notice_extra_html",
            # Settings overlay
            "settings",
            "current_settings",
            "capabilities",
        ]


class TenantSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantSettings
        fields = "__all__"


class TenantSettingsToDictSerializer(serializers.ModelSerializer):
    """Response shape of ``TenantSettings.to_dict()``.

    This mirrors ``to_dict()`` exactly — it is NOT the same as
    ``TenantSettingsSerializer`` (``__all__``):

      * the five system fields (``id``, ``tenant``, ``valid_from``,
        ``valid_until``, ``created_at``) are excluded — ``to_dict``
        drops them, so this payload must not declare them;
      * the percentage / tax-rate decimals are NOT money → ``to_dict``
        ships them as JSON floats, so they are re-declared as
        ``FloatField`` here. (``value_one_coop_share`` is a whole-unit
        ``PositiveIntegerField`` and ships as an int — no override.)

    Used to type the ``update_current_settings`` PUT response (which
    returns ``new_settings.to_dict()``).
    """

    # ``to_dict`` ships these non-money DecimalFields as floats, not the
    # 2dp strings a plain ModelSerializer would emit.
    default_tax_rate_articles = serializers.FloatField()
    default_tax_rate_crates = serializers.FloatField()
    default_tax_rate_shares = serializers.FloatField()

    class Meta:
        model = TenantSettings
        exclude = ["id", "tenant", "valid_from", "valid_until", "created_at"]


# ``many=False``: the list action returns the farm's one config, but
# drf-spectacular array-wraps list-action responses by default.
@extend_schema_serializer(many=False)
class TenantEmailConfigSerializer(serializers.ModelSerializer):
    """SMTP-only email config. ``smtp_password`` is write-only."""

    smtp_password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, allow_null=True
    )
    has_smtp_password = serializers.SerializerMethodField()

    class Meta:
        model = TenantEmailConfig
        fields = [
            "id",
            "tenant",
            "smtp_host",
            "smtp_port",
            "smtp_username",
            "smtp_password",
            "has_smtp_password",
            "smtp_use_tls",
            "smtp_use_ssl",
            "from_email",
            "from_name",
            "reply_to_email",
            "accounting_email",
            "max_emails_per_hour",
            "is_active",
            "is_verified",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "tenant", "is_verified", "created_at", "updated_at"]

    def get_has_smtp_password(self, obj: TenantEmailConfig) -> bool:
        return bool(obj.smtp_password)

    def validate_smtp_host(self, value):
        """Reject SMTP hosts that resolve to internal addresses (SSRF).

        No-ops in dev/test (``SMTP_ALLOW_PRIVATE_HOSTS``); see
        ``apps.shared.smtp_host_validator``. Blank/None pass through.
        """
        from apps.shared.smtp_host_validator import smtp_host_is_blocked

        if smtp_host_is_blocked(value):
            raise SmtpHostNotAllowed(
                "Enter a public SMTP host. Private, loopback, link-local and "
                "reserved addresses are not allowed.",
                field="smtp_host",
            )
        return value

    def validate_smtp_port(self, value):
        """SMTP port must be a valid TCP port (1–65535)."""
        if value is not None and not (1 <= value <= 65535):
            raise SmtpPortInvalid(
                "Enter a valid port number between 1 and 65535.",
                field="smtp_port",
            )
        return value

    def validate(self, attrs):
        # STARTTLS (``smtp_use_tls``) and implicit SSL (``smtp_use_ssl``) are
        # mutually exclusive — Django's SMTP backend raises if both are set.
        # Resolve the effective values across a partial update (fall back to the
        # instance) so a PATCH that touches only one is checked against the other.
        use_tls = attrs.get(
            "smtp_use_tls", getattr(self.instance, "smtp_use_tls", False)
        )
        use_ssl = attrs.get(
            "smtp_use_ssl", getattr(self.instance, "smtp_use_ssl", False)
        )
        if use_tls and use_ssl:
            raise SmtpTlsSslConflict(
                "Choose either STARTTLS or SSL, not both.",
                field="smtp_use_ssl",
            )
        # Without either, the password and every email reach the mail server in
        # clear text. A deployment that allows private mail hosts (dev's
        # MailHog, a relay on the internal network) may run without, and a
        # configuration stored without either stays saveable as it is: the
        # settings page sends the stored pair back with every other change.
        stored = self.instance
        stays_plain = stored is not None and not (
            stored.smtp_use_tls or stored.smtp_use_ssl
        )
        allows_plain = getattr(settings, "SMTP_ALLOW_PRIVATE_HOSTS", False)
        if not (use_tls or use_ssl or allows_plain or stays_plain):
            raise SmtpEncryptionRequired(
                "Choose STARTTLS or SSL: without encryption the password and "
                "every email reach the mail server in clear text.",
                field="smtp_use_tls",
            )
        return attrs

    # A test send vouches only for the connection it went through, so a new
    # password or a change to any of these drops the verified mark until the
    # next test send succeeds. Resending a stored value is no change: the
    # settings page autosaves the whole form on every edit.
    _CONNECTION_FIELDS = (
        "smtp_host",
        "smtp_port",
        "smtp_username",
        "smtp_use_tls",
        "smtp_use_ssl",
    )

    def update(self, instance, validated_data):
        smtp_password = validated_data.pop("smtp_password", None)
        connection_changed = any(
            field in validated_data
            and validated_data[field] != getattr(instance, field)
            for field in self._CONNECTION_FIELDS
        )

        if smtp_password:
            instance.smtp_password = smtp_password
        if smtp_password or connection_changed:
            instance.is_verified = False

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()
        return instance
