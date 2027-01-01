from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.shared.host_capabilities import terms_in_effect

from ..models import ShareTerm, StationTerm, Tenant, TenantSettings
from .tenant import HostCapabilitiesMixin, current_settings_dict


class CurrentTenantSerializer(HostCapabilitiesMixin, serializers.ModelSerializer):
    """Pre-login bootstrap payload — **anonymous endpoint**.

    Served at ``GET /api/tenants/current/`` with no authentication. The
    frontend ``TenantContext`` fetches this on app mount, before any user
    has logged in, to render the login / register / forgot-password pages
    with the correct branding (logo, name) and locale.

    Fields here are strictly the minimum the login / register / public
    legal pages need — anonymous callers MUST NOT receive IBAN, BIC,
    SEPA credentials, the internal ``email_for_orders``, or the full
    merged ``TenantSettings`` overlay. (The VAT id ``uid`` and the
    organic-control number ARE exposed here: § 27a UStG / § 5 DDG make
    them legally-public identity facts the public ``/impressum`` page
    must render without authentication.)

      * Identity: ``id``, ``name``, ``description`` (NOT ``schema_name``
        — anonymous callers must not be able to enumerate internal
        schema identifiers; the auth-gated ``TenantSerializer`` keeps it)
      * Branding: ``logo``, ``bio_logo``
      * i18n / locale bootstrap: ``tenant_language``, ``date_format``,
        ``number_locale``
      * Tenant-disabled UX: ``is_active``
      * Public legal-notice / GDPR contact block: ``address``,
        ``zip_code``, ``city``, ``country``, ``email``, ``phone_number``,
        ``website``, ``privacy_policy_html``, plus the § 5 DDG identity
        fields (``organic_control_number``, ``uid``, ``register_*``,
        ``legal_representatives``, ``supervisory_board``,
        ``content_responsible``, ``participates_in_dispute_resolution``,
        ``auditing_association``, ``professional_association``,
        ``legal_notice_extra_html``). GDPR Art. 13/14 and § 5 DDG REQUIRE
        the operator's identity + contact details to be reachable WITHOUT
        authentication (the public ``/privacy-policy`` and ``/impressum``
        pages render them). These are the tenant's PUBLIC identity/contact
        details — distinct from the internal ``email_for_orders``, which
        stays office-only.
      * Register-page UX — single scalars lifted out of the otherwise-withheld
        settings overlay (the rest stays office-gated) so the public
        registration wizard can compute its coop-share bounds, subscription
        term and pricing pre-login:
          - coop shares: ``allows_trial_subscriptions``,
            ``min_number_coop_shares``, ``max_number_coop_shares``,
            ``value_one_coop_share``, ``requires_paper_signature_for_membership``,
            ``info_sentence_about_coop_shares``
          - end-of-term rules: ``allowed_trial_subscription_duration``,
            ``subscriptions_end_at_end_of_season``,
            ``subscriptions_end_after_one_year``, ``season_start_week``,
            ``min_weeks_from_creation_to_start_delivery``
          - pricing: ``allows_solidarity_pricing``
          - the login page's register buttons: ``allows_self_registration``
          - the farm's words in the wizard's texts: ``station_term``,
            ``share_term``

    Everything else (IBAN/BIC for invoice PDFs, the full ``settings`` /
    ``current_settings`` overlays for ``getSetting(...)``, etc.) lives on
    the full ``TenantSerializer`` served by the auth-gated
    ``TenantViewSet`` — the React ``TenantContext`` re-fetches that after
    login completes.
    """

    # File fields → absolute URL strings (rest of the serializer is
    # straight model-field passthrough).
    logo = serializers.SerializerMethodField()
    bio_logo = serializers.SerializerMethodField()
    # The public Impressum names a control body only while the farm keeps its
    # organic documentation (``uses_organic_documentation``); the office edits
    # the stored number through the full ``TenantSerializer``.
    organic_control_number = serializers.SerializerMethodField()

    # Deliberately a VERSION STAMP, not the file URL. The launcher icon is
    # served by its own unsigned route (``TenantAppIconView``) at a stable
    # path, so the frontend needs two things: whether an icon exists at all
    # (empty string = no), and a token to bust the route's day-long cache when
    # one is replaced. ``Tenant.app_icon_version`` is both. Emitting
    # ``app_icon.url`` here would hand out a signed URL that expires in 24h
    # and is useless for either purpose.
    app_icon_version = serializers.CharField(read_only=True)

    # Friendly Captcha public sitekey — platform-wide, identical for
    # every tenant. Empty string when the feature flag is off, so the
    # frontend can branch on truthiness to decide whether to mount the
    # widget. Never carries the FC secret.
    friendly_captcha_sitekey = serializers.SerializerMethodField()

    # Register-page config lifted out of the (otherwise withheld)
    # TenantSettings overlay. Each is a single scalar the anonymous
    # registration wizard needs pre-login; the rest of the overlay stays
    # office-gated. Resolved once via ``_overlay`` (one query per tenant).
    allows_trial_subscriptions = serializers.SerializerMethodField()
    allows_trial_subscriptions_for_trial_members = serializers.SerializerMethodField()
    min_number_coop_shares = serializers.SerializerMethodField()
    max_number_coop_shares = serializers.SerializerMethodField()
    value_one_coop_share = serializers.SerializerMethodField()
    requires_paper_signature_for_membership = serializers.SerializerMethodField()
    info_sentence_about_coop_shares = serializers.SerializerMethodField()
    # End-of-term rules — the registration wizard computes a subscription's
    # ``valid_until`` (trial end / season / one-year) client-side, so it needs
    # these pre-login.
    allowed_trial_subscription_duration = serializers.SerializerMethodField()
    subscriptions_end_at_end_of_season = serializers.SerializerMethodField()
    subscriptions_end_after_one_year = serializers.SerializerMethodField()
    season_start_week = serializers.SerializerMethodField()
    min_weeks_from_creation_to_start_delivery = serializers.SerializerMethodField()
    allows_solidarity_pricing = serializers.SerializerMethodField()
    allows_waiting_list_for_subscriptions = serializers.SerializerMethodField()
    allows_self_registration = serializers.SerializerMethodField()
    # The farm's words for its delivery stations and share types, which the
    # registration wizard's texts use.
    station_term = serializers.SerializerMethodField()
    share_term = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = [
            "id",
            "name",
            "description",
            "logo",
            "bio_logo",
            "app_icon_version",
            "tenant_language",
            "date_format",
            # The registration wizard shows and reads numbers in the farm's
            # format; the anonymous payload carries no settings overlay.
            "number_locale",
            "currency",
            "is_active",
            # Public legal-notice ("Impressum") + privacy-policy controller
            # block — GDPR Art. 13/14 / § 5 TMG require these to be reachable
            # without authentication. Public contact details only.
            "address",
            "zip_code",
            "city",
            "country",
            "email",
            "phone_number",
            "website",
            # Privacy policy is public-by-design (GDPR Art. 13/14 information
            # duties — the document must be accessible without authentication).
            # Empty string when no per-tenant override; frontend then falls
            # back to the static template in ``PrivacyPolicyPage.tsx``.
            "privacy_policy_html",
            # Public legal-notice ("Impressum") identity block — § 5 DDG /
            # § 18 MStV require the provider's identity to be reachable WITHOUT
            # authentication (the public ``/impressum`` route renders these).
            # All legally-public facts: register, VAT id (§ 27a UStG), organic
            # control number, representatives, association memberships.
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
            "friendly_captcha_sitekey",
            "allows_trial_subscriptions",
            # The public trial card must not offer a trial when the tenant
            # allows trial subscriptions only for full members (a trial
            # registrant becomes a trial member). The full derived predicate is
            # ``allows_trial_subscriptions AND allows_trial_subscriptions_for_trial_members``.
            "allows_trial_subscriptions_for_trial_members",
            "min_number_coop_shares",
            "max_number_coop_shares",
            "value_one_coop_share",
            "requires_paper_signature_for_membership",
            "info_sentence_about_coop_shares",
            "allowed_trial_subscription_duration",
            "subscriptions_end_at_end_of_season",
            "subscriptions_end_after_one_year",
            "season_start_week",
            "min_weeks_from_creation_to_start_delivery",
            "allows_solidarity_pricing",
            # Public registration must know whether a full share type is
            # waiting-list-able or simply unavailable (the anon payload has no
            # settings overlay, so the modal can't read it from getSetting).
            "allows_waiting_list_for_subscriptions",
            # The login page's register buttons.
            "allows_self_registration",
            "station_term",
            "share_term",
            # What this deployment offers; the frontend hides the rest.
            "capabilities",
        ]

    def _overlay(self, obj: Tenant) -> dict:
        # Resolve the TenantSettings overlay once per object (this endpoint
        # serializes a single tenant, but cache anyway to keep every
        # overlay-backed getter off a repeat query). A tenant with no settings
        # row yet gets the model's defaults.
        cache = self.__dict__.setdefault("_overlay_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = (
                current_settings_dict(obj) or TenantSettings(tenant=obj).to_dict()
            )
        return cache[obj.pk]

    def _file_url(self, file_field) -> str | None:
        return file_field.url if file_field else None

    def get_logo(self, obj: Tenant) -> str | None:
        return self._file_url(obj.logo)

    def get_bio_logo(self, obj: Tenant) -> str | None:
        return self._file_url(obj.bio_logo)

    def get_organic_control_number(self, obj: Tenant) -> str | None:
        if not self._overlay(obj)["uses_organic_documentation"]:
            return None
        return obj.organic_control_number

    def get_friendly_captcha_sitekey(self, obj: Tenant) -> str:
        from django.conf import settings

        if not getattr(settings, "FRIENDLY_CAPTCHA_ENABLED", False):
            return ""
        return settings.FRIENDLY_CAPTCHA_SITEKEY or ""

    def get_allows_trial_subscriptions(self, obj: Tenant) -> bool:
        return self._overlay(obj)["allows_trial_subscriptions"]

    def get_allows_trial_subscriptions_for_trial_members(self, obj: Tenant) -> bool:
        # Combined with ``allows_trial_subscriptions`` on the client, this gates
        # the public trial card (a trial registrant is created as a trial member).
        return self._overlay(obj)["allows_trial_subscriptions_for_trial_members"]

    def get_min_number_coop_shares(self, obj: Tenant) -> int:
        return self._overlay(obj)["min_number_coop_shares"]

    def get_max_number_coop_shares(self, obj: Tenant) -> int:
        return self._overlay(obj)["max_number_coop_shares"]

    def get_value_one_coop_share(self, obj: Tenant) -> int:
        return self._overlay(obj)["value_one_coop_share"]

    def get_info_sentence_about_coop_shares(self, obj: Tenant) -> str:
        return self._overlay(obj)["info_sentence_about_coop_shares"] or ""

    def get_requires_paper_signature_for_membership(self, obj: Tenant) -> bool:
        return self._overlay(obj)["requires_paper_signature_for_membership"]

    def get_allowed_trial_subscription_duration(self, obj: Tenant) -> int:
        return self._overlay(obj)["allowed_trial_subscription_duration"]

    def get_subscriptions_end_at_end_of_season(self, obj: Tenant) -> bool:
        return self._overlay(obj)["subscriptions_end_at_end_of_season"]

    def get_subscriptions_end_after_one_year(self, obj: Tenant) -> bool:
        return self._overlay(obj)["subscriptions_end_after_one_year"]

    def get_season_start_week(self, obj: Tenant) -> int | None:
        return self._overlay(obj)["season_start_week"]

    def get_min_weeks_from_creation_to_start_delivery(self, obj: Tenant) -> int:
        return self._overlay(obj)["min_weeks_from_creation_to_start_delivery"]

    def get_allows_solidarity_pricing(self, obj: Tenant) -> bool:
        return self._overlay(obj)["allows_solidarity_pricing"]

    def get_allows_waiting_list_for_subscriptions(self, obj: Tenant) -> bool:
        return self._overlay(obj)["allows_waiting_list_for_subscriptions"]

    def get_allows_self_registration(self, obj: Tenant) -> bool:
        return self._overlay(obj)["allows_self_registration"]

    def _terms(self, obj: Tenant) -> dict[str, str]:
        overlay = self._overlay(obj)
        return terms_in_effect(overlay["station_term"], overlay["share_term"])

    @extend_schema_field(serializers.ChoiceField(choices=StationTerm.choices))
    def get_station_term(self, obj: Tenant) -> str:
        return self._terms(obj)["station_term"]

    @extend_schema_field(serializers.ChoiceField(choices=ShareTerm.choices))
    def get_share_term(self, obj: Tenant) -> str:
        return self._terms(obj)["share_term"]
