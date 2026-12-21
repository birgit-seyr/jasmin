"""The retention sweep erases a reseller ten years after the end of the
calendar year of its last order, delivery note or invoice.

The clock stands on 2026-06-03, so the last activity has to lie in 2015 or
before.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine

from apps.authz.roles import Role
from apps.commissioning.models import InvoiceReseller
from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    JasminUserFactory,
    MemberFactory,
    OrderFactory,
    PurchaseFactory,
    ResellerFactory,
)
from apps.gdpr.models import DeletionLog
from apps.gdpr.services.subjects import ANONYMIZED_EMAIL_SUFFIX
from apps.gdpr.tasks import (
    _reseller_retention_cutoff,
    _run_resellers_for_current_schema,
)

CUTOFF = datetime.date(2015, 12, 31)


@pytest.fixture(autouse=True)
def _june_2026():
    with time_machine.travel(datetime.datetime(2026, 6, 3, 12, 0), tick=False):
        yield


def _sweep() -> tuple[int, int]:
    return _run_resellers_for_current_schema(_reseller_retention_cutoff())


def _reseller_last_active_in(year: int, **reseller_fields):
    reseller = ResellerFactory(**reseller_fields)
    order = OrderFactory(reseller=reseller, year=year, delivery_week=10)
    DeliveryNoteResellerFactory(order=order, date=datetime.date(year, 3, 10))
    InvoiceResellerFactory(
        reseller=reseller, date=datetime.date(year, 3, 31), has_been_paid=True
    )
    return reseller


def _is_erased(reseller) -> bool:
    reseller.refresh_from_db()
    return DeletionLog.objects.filter(reseller_pk=reseller.pk).exists()


@pytest.mark.django_db
class TestResellerRetentionSweep:
    def test_the_cutoff_is_the_end_of_the_year_eleven_years_back(self):
        assert _reseller_retention_cutoff() == CUTOFF

    def test_a_reseller_last_active_in_2015_is_erased(self, tenant):
        reseller = _reseller_last_active_in(2015, linked_user=None)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)
        assert reseller.invoice_email in (None, "")

    def test_an_invoice_in_2016_keeps_the_reseller(self, tenant):
        reseller = _reseller_last_active_in(2015, linked_user=None)
        InvoiceResellerFactory(reseller=reseller, date=datetime.date(2016, 1, 4))

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_an_order_for_a_week_of_2016_keeps_the_reseller(self, tenant):
        reseller = _reseller_last_active_in(2015, linked_user=None)
        OrderFactory(reseller=reseller, year=2016, delivery_week=1)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_reseller_with_no_order_or_document_stays(self, tenant):
        reseller = ResellerFactory(linked_user=None, is_supplier=True)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    @pytest.mark.parametrize(
        "role", [{"is_seller": True}, {"is_supplier": True}], ids=["seller", "supplier"]
    )
    def test_a_reseller_still_supplying_the_farm_stays(self, tenant, role):
        reseller = _reseller_last_active_in(2015, linked_user=None, **role)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_purchase_from_the_reseller_in_2016_keeps_it(self, tenant):
        reseller = _reseller_last_active_in(
            2015, linked_user=None, is_seller=True, is_active_seller=False
        )
        PurchaseFactory(seller=reseller, year=2016, delivery_week=3)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_seller_no_longer_active_and_not_bought_from_is_erased(self, tenant):
        reseller = _reseller_last_active_in(
            2015, linked_user=None, is_seller=True, is_active_seller=False
        )
        PurchaseFactory(seller=reseller, year=2015, delivery_week=3)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)

    def test_an_invoice_still_owed_blocks_the_erasure(self, tenant):
        reseller = ResellerFactory(linked_user=None)
        invoice = InvoiceResellerFactory(
            reseller=reseller, date=datetime.date(2015, 5, 4)
        )
        InvoiceReseller.objects.filter(pk=invoice.pk).update(is_finalized=True)

        assert _sweep() == (0, 1)
        assert not _is_erased(reseller)

    def test_an_erased_reseller_is_not_swept_again(self, tenant):
        _reseller_last_active_in(2015, linked_user=None)
        _sweep()

        assert _sweep() == (0, 0)

    def test_a_customer_login_is_erased_with_the_reseller(self, tenant):
        login = JasminUserFactory(roles=[Role.CUSTOMER])
        reseller = _reseller_last_active_in(2015, linked_user=login)

        assert _sweep() == (1, 0)
        login.refresh_from_db()
        assert _is_erased(reseller)
        assert login.email.endswith(ANONYMIZED_EMAIL_SUFFIX)

    @pytest.mark.parametrize("roles", [[Role.MEMBER], [Role.OFFICE]])
    def test_a_members_or_staff_login_stays(self, tenant, roles):
        login = JasminUserFactory(roles=roles)
        member = MemberFactory(user=login) if Role.MEMBER in roles else None
        email = login.email
        reseller = _reseller_last_active_in(2015, linked_user=login)

        assert _sweep() == (1, 0)
        login.refresh_from_db()
        assert _is_erased(reseller)
        assert reseller.linked_user_id is None
        assert login.email == email
        if member is not None:
            member.refresh_from_db()
            assert member.user_id == login.pk
