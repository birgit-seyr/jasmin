"""``report_member_record_bank_details``: lists the member records whose own
IBAN is not the one of the member's billing profile, and changes nothing."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.commissioning.tests.factories import MemberFactory
from apps.payments.constants import PaymentMethodOptions
from apps.payments.management.commands import report_member_record_bank_details
from apps.payments.models import BillingProfile

GERMAN = "DE89370400440532013000"
SWISS = "CH9300762011623852957"


def _profile(member, iban: str = SWISS) -> BillingProfile:
    return BillingProfile.objects.create(
        member=member,
        payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
        iban=iban,
        account_holder="Ada Lovelace",
        sepa_mandate_signed_at="2020-01-01",
    )


def _run(**options) -> str:
    out = StringIO()
    call_command("report_member_record_bank_details", stdout=out, **options)
    return out.getvalue()


@pytest.mark.django_db
class TestReportMemberRecordBankDetails:
    def test_another_account_is_listed_with_both_ibans_masked(self, tenant):
        member = MemberFactory(member_number=7001, iban="de89 3704 0044 0532 0130 00")
        profile = _profile(member)

        output = _run(tenant=tenant.schema_name)

        assert "1 with another account than the billing profile" in output
        assert "member 7001" in output
        assert "DE •••• 3000" in output
        assert "CH •••• 2957" in output
        assert GERMAN not in output
        assert SWISS not in output
        member.refresh_from_db()
        profile.refresh_from_db()
        assert member.iban == "de89 3704 0044 0532 0130 00"
        assert profile.iban == SWISS

    def test_the_same_account_typed_differently_is_not_listed(self, tenant):
        member = MemberFactory(member_number=7002, iban="de89 3704 0044 0532 0130 00")
        _profile(member, iban=GERMAN)

        output = _run(tenant=tenant.schema_name)

        assert "0 with another account" in output
        assert "7002" not in output

    def test_a_member_without_a_profile_is_listed_and_gets_none(self, tenant):
        member = MemberFactory(member_number=7003, iban=GERMAN)

        output = _run(tenant=tenant.schema_name)

        assert "1 without a billing profile" in output
        assert "no billing profile: member 7003" in output
        assert GERMAN not in output
        assert not BillingProfile.objects.filter(member=member).exists()

    def test_a_profile_without_an_iban_is_listed_and_not_filled(self, tenant):
        member = MemberFactory(member_number=7004, iban=GERMAN)
        profile = _profile(member)
        BillingProfile.objects.filter(pk=profile.pk).update(iban="")

        output = _run(tenant=tenant.schema_name)

        assert "1 with a billing profile that has no IBAN" in output
        assert "billing profile without an IBAN: member 7004" in output
        profile.refresh_from_db()
        assert not profile.iban

    def test_a_record_without_an_iban_is_not_listed(self, tenant):
        without = MemberFactory(member_number=7005, account_owner="Ada Lovelace")
        _profile(without)
        blank = MemberFactory(member_number=7006, iban="")
        _profile(blank, iban=GERMAN)

        output = _run(tenant=tenant.schema_name)

        assert "7005" not in output
        assert "7006" not in output

    def test_every_active_tenant_by_default(self, tenant):
        MemberFactory(member_number=7007, iban=GERMAN)

        output = _run()

        assert f"Tenant {tenant.schema_name}" in output
        assert "member 7007" in output

    def test_a_tenant_that_cannot_be_read_ends_in_an_error(self, tenant, monkeypatch):
        def _unreadable():
            raise ValueError("DE89370400440532013000 does not decrypt")

        monkeypatch.setattr(
            report_member_record_bank_details, "_report_tenant", _unreadable
        )

        with pytest.raises(CommandError) as raised:
            _run(tenant=tenant.schema_name)

        assert tenant.schema_name in str(raised.value)
        assert "ValueError" in str(raised.value)
        assert GERMAN not in str(raised.value)
