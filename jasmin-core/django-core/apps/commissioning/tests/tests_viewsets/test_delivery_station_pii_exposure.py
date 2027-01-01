"""What a member may read off a delivery station.

``DeliveryStationViewSet`` is ``IsStaffOrMember`` and, without a ``?member=``
scope, its queryset is the whole tenant catalogue — so every field the
serializer emits is readable by every member-role login, for every station.

A member therefore gets a short list of fields: where a station is and how
collecting there works. The contact row a linked reseller shares (e-mail
addresses, phone numbers, VAT ID) and the fees the farm pays the station are the
office's. ``ContactEntity.iban`` is an ``EncryptedCharField``; it reaches the row
at all only because ``get_contact_annotations`` flattens every scalar contact
column onto the queryset, and no reader gets it decrypted. The
station-operational block (door code, host's direct line) is what a member needs
for the stop they actually collect from, and nobody else's.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.urls import reverse
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import (
    ContactEntityFactory,
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    MemberFactory,
    SharesDeliveryDayFactory,
    SubscriptionFactory,
)

IBAN = "DE89370400440532013000"
ACCESS_CODE = "gate-4711"
OPERATIONAL_FIELDS = (
    "access_code",
    "contact_name",
    "contact_phone",
    "messenger_group_link",
)
CATALOGUE_FIELDS = {
    "id",
    "is_active",
    "short_name",
    "company_name",
    "address",
    "zip_code",
    "city",
    "country",
    "coords_lat",
    "coords_lon",
    "info",
    "picture",
    "photo_link",
    "self_service",
}
HOST_EMAIL = "host@example.test"
HOST_PHONE = "+41 79 111 22 33"
HOST_VAT_ID = "CHE-123.456.789"

# A Monday inside ``SubscriptionFactory``'s default 2026-01-05 → 2027-01-03
# window. ``get_queryset`` decides "is this subscription still current" against
# the wall clock, so an unfrozen run would start failing once real time passes
# the factory's ``valid_until``.
FROZEN_NOW = datetime.datetime(2026, 6, 1, 12, 0)


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(FROZEN_NOW, tick=False):
        yield


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _station_with_bank_details(**kwargs):
    contact = ContactEntityFactory(
        iban=IBAN,
        address="Hauptstrasse 1",
        zip_code="4051",
        city="Basel",
        email=HOST_EMAIL,
        order_email=HOST_EMAIL,
        phone=HOST_PHONE,
        uid=HOST_VAT_ID,
    )
    return DeliveryStationFactory(
        contact=contact,
        fee_per_box_net="1.25",
        access_code=ACCESS_CODE,
        contact_name="Station Host",
        contact_phone="+41 61 000 00 00",
        messenger_group_link="https://example.test/group",
        **kwargs,
    )


def _rows(response):
    body = response.json()
    return body["results"] if isinstance(body, dict) and "results" in body else body


@pytest.mark.django_db
class TestDeliveryStationMemberExposure:
    URL = reverse("delivery_station-list")

    def test_member_never_receives_a_station_iban(self, tenant, member_user):
        _station_with_bank_details()

        response = _client(member_user).get(self.URL)

        assert response.status_code == 200
        rows = _rows(response)
        assert rows, (
            "fixture produced no stations — the assertions below would be vacuous"
        )
        for row in rows:
            # Both the raw key and the value: a masked or absent field is fine,
            # the decrypted account number is not.
            assert row.get("iban") in (None, ""), "the decrypted IBAN is on the wire"
            assert IBAN not in str(row)

    def test_staff_never_receive_a_station_iban_either(self, tenant, api_client):
        _station_with_bank_details()

        response = api_client.get(self.URL)

        assert response.status_code == 200
        for row in _rows(response):
            assert IBAN not in str(row)

    def test_member_gets_only_the_catalogue_fields_of_a_foreign_station(
        self, tenant, member_user
    ):
        station = _station_with_bank_details()

        response = _client(member_user).get(self.URL)

        assert response.status_code == 200
        row = next(row for row in _rows(response) if row["id"] == station.id)
        assert set(row) == CATALOGUE_FIELDS
        assert row["address"] == "Hauptstrasse 1"
        for private in (HOST_EMAIL, HOST_PHONE, HOST_VAT_ID, "1.25"):
            assert private not in str(row)

    def test_member_gets_the_same_fields_of_a_single_station(self, tenant, member_user):
        station = _station_with_bank_details()

        response = _client(member_user).get(
            reverse("delivery_station-detail", kwargs={"pk": station.pk})
        )

        assert response.status_code == 200
        assert set(response.json()) == CATALOGUE_FIELDS

    def test_staff_read_the_host_contact_and_the_fees(self, tenant, api_client):
        station = _station_with_bank_details()

        response = api_client.get(self.URL)

        row = next(row for row in _rows(response) if row["id"] == station.id)
        assert row["email"] == HOST_EMAIL
        assert row["phone"] == HOST_PHONE
        assert row["uid"] == HOST_VAT_ID
        assert row["fee_per_box_net"] == "1.25"

    def test_member_cannot_read_the_door_code_of_a_foreign_station(
        self, tenant, member_user
    ):
        _station_with_bank_details()

        response = _client(member_user).get(self.URL)

        assert response.status_code == 200
        for row in _rows(response):
            for field in OPERATIONAL_FIELDS:
                assert not row.get(field), (
                    f"{field} of a station this member does not collect from "
                    f"is readable"
                )

    def test_member_still_reads_the_door_code_of_their_own_station(
        self, tenant, member_user
    ):
        """The pickup modal depends on this: hiding other stations' block must
        not hide the member's own."""
        own = _station_with_bank_details()
        member = MemberFactory(user=member_user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            default_delivery_station_day=DeliveryStationDayFactory(
                delivery_station=own
            ),
        )

        response = _client(member_user).get(self.URL)

        assert response.status_code == 200
        mine = [row for row in _rows(response) if row["id"] == own.id]
        assert mine, "the member's own station is missing from the catalogue"
        assert mine[0]["access_code"] == ACCESS_CODE
        assert set(mine[0]) == CATALOGUE_FIELDS | set(OPERATIONAL_FIELDS)
        # …and still no bank details, even on their own station.
        assert IBAN not in str(mine[0])

    @pytest.mark.parametrize(
        ("term", "effective_at", "still_collects"),
        [
            ({}, datetime.date(2026, 6, 28), True),
            ({}, datetime.date(2026, 6, 1), True),
            ({}, datetime.date(2026, 5, 31), False),
            # A term cancelled to a day before it starts never delivers.
            (
                {
                    "valid_from": datetime.date(2026, 7, 6),
                    "valid_until": datetime.date(2027, 7, 4),
                },
                datetime.date(2026, 6, 28),
                False,
            ),
        ],
    )
    def test_a_cancelled_subscription_keeps_its_station_until_it_ends(
        self, tenant, member_user, term, effective_at, still_collects
    ):
        own = _station_with_bank_details()
        station_day = DeliveryStationDayFactory(delivery_station=own)
        member = MemberFactory(user=member_user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            default_delivery_station_day=station_day,
            cancelled_at=datetime.datetime(2026, 5, 20, 12, 0, tzinfo=datetime.UTC),
            cancelled_effective_at=effective_at,
            **term,
        )
        client = _client(member_user)

        station = next(
            row for row in _rows(client.get(self.URL)) if row["id"] == own.id
        )
        station_days = _rows(
            client.get(reverse("delivery_station_day-list"), {"member": member.id})
        )

        assert bool(station.get("access_code")) is still_collects
        assert [row["id"] for row in station_days] == (
            [station_day.id] if still_collects else []
        )


@pytest.mark.django_db
class TestStationDayName:
    """A station without a company name is named by its short name, as the
    contact's first and last name are the host's. Staff read that name."""

    URL = reverse("delivery_station_day-list")

    @staticmethod
    def _station_day(company_name):
        contact = ContactEntityFactory(
            company_name=company_name,
            first_name="Greta",
            last_name="Gastgeber",
            email=HOST_EMAIL,
        )
        return DeliveryStationDayFactory(
            delivery_station=DeliveryStationFactory(contact=contact, short_name="GG")
        )

    def _name_read_by(self, client, station_day) -> str:
        response = client.get(self.URL)
        assert response.status_code == 200
        row = next(row for row in _rows(response) if row["id"] == station_day.id)
        return row["delivery_station_name"]

    @pytest.mark.parametrize("company_name", ["", None])
    def test_visitors_and_members_read_the_short_name(
        self, tenant, anon_client, member_user, company_name
    ):
        station_day = self._station_day(company_name)

        for client in (anon_client, _client(member_user)):
            assert self._name_read_by(client, station_day) == "GG"
            assert "Gastgeber" not in str(client.get(self.URL).json())

    def test_visitors_and_members_read_the_company(
        self, tenant, anon_client, member_user
    ):
        station_day = self._station_day("Hofladen")

        for client in (anon_client, _client(member_user)):
            assert self._name_read_by(client, station_day) == "Hofladen"

    def test_staff_read_the_host_s_name(self, tenant, api_client):
        station_day = self._station_day("")

        assert "Gastgeber" in self._name_read_by(api_client, station_day)


@pytest.mark.django_db
class TestStationDaysForVisitors:
    """A visitor picks a station for a subscription, which can start weeks from
    now: every day that runs now or later at an active station."""

    URL = reverse("delivery_station_day-list")

    @pytest.fixture()
    def station_days(self, tenant):
        day = SharesDeliveryDayFactory()

        def station_day(station=None, **fields):
            return DeliveryStationDayFactory(
                delivery_day=day,
                delivery_station=station or DeliveryStationFactory(),
                **fields,
            )

        succeeded = DeliveryStationFactory()
        return {
            "open": station_day(),
            "ends_today": station_day(valid_until=datetime.date(2026, 6, 7)),
            "succeeded": station_day(succeeded, valid_until=datetime.date(2026, 6, 28)),
            "successor": station_day(succeeded, valid_from=datetime.date(2026, 6, 29)),
            "ended": station_day(valid_until=datetime.date(2026, 5, 31)),
            "inactive": station_day(DeliveryStationFactory(is_active=False)),
        }

    def _seen(self, client, station_days, **params) -> set[str]:
        response = client.get(self.URL, params)
        assert response.status_code == 200
        ids = {row["id"] for row in _rows(response)}
        return {name for name, row in station_days.items() if row.id in ids}

    def test_a_visitor_gets_the_days_running_now_or_later(
        self, station_days, anon_client
    ):
        with time_machine.travel(datetime.datetime(2026, 6, 7, 12, 0), tick=False):
            assert self._seen(anon_client, station_days) == {
                "open",
                "ends_today",
                "succeeded",
                "successor",
            }

    def test_a_visitor_gets_the_days_of_a_later_start(self, station_days, anon_client):
        assert self._seen(anon_client, station_days, active_at_date="2026-07-06") == {
            "open",
            "successor",
        }

    def test_members_and_staff_get_every_day(
        self, station_days, member_user, api_client
    ):
        for client in (_client(member_user), api_client):
            assert self._seen(client, station_days) == set(station_days)
