"""The email that confirms a SEPA mandate to the member."""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
import time_machine
from django.test import TestCase
from rest_framework.test import APIClient

from apps.commissioning.models import ConsentDocument, ConsentKind, Member
from apps.commissioning.tests.conftest import make_step_up_token
from apps.payments.constants import PaymentMethodOptions
from apps.payments.services import BillingProfileService, SepaMandateSignature

PROFILES_URL = "/api/payments/billing_profiles/"
IBAN = "DE89370400440532013000"
OTHER_IBAN = "CH9300762011623852957"

_SEND = "apps.shared.tenants.email_service.EmailService.send_email"


@pytest.fixture(autouse=True)
def _frozen_today():
    with time_machine.travel(datetime.datetime(2026, 3, 2, 12, 0), tick=False):
        yield


@pytest.fixture()
def step_up_client(user) -> APIClient:
    """The office, with the fresh step-up claim an IBAN write needs."""
    client = APIClient()
    client.force_authenticate(user=user, token=make_step_up_token(user))
    return client


def _emails_of(action) -> list[dict]:
    """The contexts of the mandate emails ``action`` sends."""
    with (
        patch(_SEND, return_value=True) as send,
        TestCase.captureOnCommitCallbacks(execute=True),
    ):
        action()
    return [
        call.kwargs["context"]
        for call in send.call_args_list
        if call.kwargs["slug"] == "payments.sepa_mandate_confirmed"
    ]


def _patch_profile(client, profile, **fields):
    response = client.patch(f"{PROFILES_URL}{profile.pk}/", fields, format="json")
    assert response.status_code == 200, response.data


@pytest.mark.django_db
class TestSepaMandateEmail:
    def test_a_mandate_the_member_signs(self, member):
        document = ConsentDocument.objects.create(
            kind=ConsentKind.SEPA,
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="SEPA-Lastschriftmandat …",
        )

        [context] = _emails_of(
            lambda: BillingProfileService.sign_member_mandate(
                member,
                SepaMandateSignature(
                    iban=IBAN,
                    account_holder="Mara Beispiel",
                    consent_document_id=document.pk,
                ),
            )
        )

        assert context["mandate_reference"].startswith("MND-")
        assert context["iban_masked"].endswith("3000")
        assert IBAN not in str(context)

    def test_a_mandate_the_office_replaces(self, billing_profile):
        old_reference = billing_profile.sepa_mandate_reference

        [context] = _emails_of(
            lambda: BillingProfileService.replace_mandate(
                billing_profile, iban=OTHER_IBAN
            )
        )

        assert context["mandate_reference"] != old_reference

    def test_a_mandate_the_office_sets_up(self, step_up_client, member):
        def create():
            response = step_up_client.post(
                PROFILES_URL,
                {
                    "member": member.pk,
                    "payment_method": PaymentMethodOptions.SEPA_DIRECT_DEBIT,
                    "iban": IBAN,
                    "account_holder": "Mara Beispiel",
                    "sepa_mandate_signed_at": "2026-02-02",
                    "is_active": True,
                },
                format="json",
            )
            assert response.status_code == 201, response.data

        assert len(_emails_of(create)) == 1

    def test_a_new_account_on_an_unused_mandate(self, step_up_client, billing_profile):
        assert (
            len(
                _emails_of(
                    lambda: _patch_profile(
                        step_up_client, billing_profile, iban=OTHER_IBAN
                    )
                )
            )
            == 1
        )

    def test_other_billing_details_send_nothing(self, step_up_client, billing_profile):
        assert (
            _emails_of(
                lambda: _patch_profile(
                    step_up_client, billing_profile, notes="paid in cash once"
                )
            )
            == []
        )

    def test_a_deactivated_mandate_sends_nothing(self, step_up_client, billing_profile):
        assert (
            _emails_of(
                lambda: _patch_profile(step_up_client, billing_profile, is_active=False)
            )
            == []
        )

    def test_a_member_without_an_address_gets_nothing(self, billing_profile):
        Member.objects.filter(pk=billing_profile.member_id).update(email=None)

        assert (
            _emails_of(
                lambda: BillingProfileService.replace_mandate(
                    billing_profile, iban=OTHER_IBAN
                )
            )
            == []
        )
