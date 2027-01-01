"""``TenantViewSet.get_serializer_class`` routes by role.

Contract:

  * The office tier (office / management / admin) gets
    ``TenantSerializer`` — the full payload with banking (``iban``,
    ``sepa_*``) and internal email (``email_for_orders``). Their UI
    consumes those fields (ConfigurationGeneral, reseller PDF
    generation).
  * Everyone else (member / customer / staff / gardener) gets
    ``TenantNonStaffReadSerializer`` — branding + locale + GDPR
    impressum + public legal-notice identity + settings overlay only.
    The omitted fields (banking, ``email_for_orders``) aren't consumed
    by any of their pages, so shipping them to those roles is
    over-exposure with no UI behind it. A caller who also holds an
    office-tier role gets the full payload.
  * Both payloads carry the settings overlay (``settings`` /
    ``current_settings``), the GDPR impressum fields (the public
    privacy-policy template depends on those), and the public
    legal-notice identity block — including the VAT id (``uid``,
    § 27a UStG) and the organic-control number, which are legally
    PUBLIC facts the ``/impressum`` page must render for every role.

These assertions are field-key-presence checks; the values themselves
(empty strings on a fresh fixture tenant) are not the point. We
deliberately verify presence on the office path too so a future
``__all__`` removal on ``TenantSerializer`` can't silently degrade
the office UI without tripping this test.
"""

from __future__ import annotations

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import JasminUserFactory

OFFICE_ONLY_FIELDS = (
    "iban",
    "sepa_creditor_id",
    "sepa_creditor_name",
    "sepa_creditor_bic",
    "email_for_orders",
)

SHARED_FIELDS = (
    # Identity + branding
    "id",
    "schema_name",
    "name",
    "logo",
    "bio_logo",
    "is_active",
    # The first year the week and year selectors offer, on every role's pages.
    "created_at",
    # Locale / formatting
    "tenant_language",
    "currency",
    "timezone",
    "date_format",
    # GDPR impressum (rendered by the public privacy-policy template
    # for non-staff and staff alike)
    "address",
    "email",
    "phone_number",
    # Public legal-notice identity block — legally-public facts the
    # ``/impressum`` page renders for every role (§ 5 DDG / § 27a UStG).
    "uid",
    "organic_control_number",
    "register_type",
    "legal_representatives",
    "participates_in_dispute_resolution",
    # Settings overlay
    "settings",
    "current_settings",
    # What the deployment offers; every role's UI hides the rest.
    "capabilities",
)


def _detail_url(tenant) -> str:
    return f"/api/tenants/tenants/{tenant.id}/"


def _as_client(user, host: str) -> APIClient:
    client = APIClient(HTTP_HOST=host)
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestTenantSerializerRoleRouting:
    def test_member_does_not_receive_office_only_fields(self, tenant, tenant_host):
        member = JasminUserFactory(roles=["member"])
        client = _as_client(member, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field not in body, (
                f"Member-role caller received office-only field {field!r}: "
                f"TenantViewSet.get_serializer_class is not routing to "
                f"TenantNonStaffReadSerializer for non-staff."
            )

    def test_customer_does_not_receive_office_only_fields(self, tenant, tenant_host):
        """Customer is the other non-staff role — same expectation."""
        customer = JasminUserFactory(roles=["customer"])
        client = _as_client(customer, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field not in body, (
                f"Customer-role caller received office-only field {field!r}."
            )

    def test_gardener_does_not_receive_office_only_fields(self, tenant, tenant_host):
        """The gardener is in IsStaff, but no gardener page reads the farm's
        bank details."""
        gardener = JasminUserFactory(roles=["gardener"])
        client = _as_client(gardener, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field not in body, (
                f"Gardener-role caller received office-only field {field!r}."
            )

    def test_gardener_with_staff_role_does_not_receive_office_only_fields(
        self, tenant, tenant_host
    ):
        caller = JasminUserFactory(roles=["gardener", "staff"])
        client = _as_client(caller, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field not in body, (
                f"Gardener-and-staff caller received office-only field {field!r}."
            )

    @pytest.mark.parametrize("roles", [["staff", "office"], ["management"]])
    def test_office_tier_receives_office_only_fields(self, tenant, tenant_host, roles):
        caller = JasminUserFactory(roles=roles)
        client = _as_client(caller, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field in body, (
                f"{roles} caller did NOT receive office field {field!r}."
            )

    def test_office_receives_office_only_fields(self, tenant, tenant_host):
        office = JasminUserFactory(roles=["office"])
        client = _as_client(office, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field in body, (
                f"Office-role caller did NOT receive office field {field!r}: "
                f"the office UI (ConfigurationGeneral, reseller PDFs) needs "
                f"it. TenantViewSet.get_serializer_class regression."
            )

    def test_staff_does_not_receive_office_only_fields(self, tenant, tenant_host):
        """The staff role packs and harvests; the reseller PDFs that print the
        bank details are on office pages."""
        staff = JasminUserFactory(roles=["staff"])
        client = _as_client(staff, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field not in body, (
                f"Staff-role caller received office-only field {field!r}."
            )

    def test_admin_receives_office_only_fields(self, tenant, tenant_host):
        """Admin is the role gated by ``write_permission`` — they patch
        these fields via ConfigurationGeneral and must also be able to
        read them back to populate the form."""
        admin = JasminUserFactory(roles=["admin"])
        client = _as_client(admin, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in OFFICE_ONLY_FIELDS:
            assert field in body, (
                f"Admin-role caller did NOT receive office field {field!r}."
            )

    @pytest.mark.parametrize(
        "roles", [["member"], ["customer"], ["gardener"], ["staff"], ["office"]]
    )
    def test_shared_fields_present_for_every_role(self, tenant, tenant_host, roles):
        """Settings overlay + branding + GDPR impressum must come back
        for staff and non-staff alike — the post-login
        ``useTenant().getSetting(...)`` flow on members and the
        ConfigurationGeneral form on admins both depend on it."""
        caller = JasminUserFactory(roles=roles)
        client = _as_client(caller, tenant_host)

        response = client.get(_detail_url(tenant))

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        for field in SHARED_FIELDS:
            assert field in body, (
                f"{roles} caller missing shared field {field!r}: "
                f"both serializers should expose it."
            )
