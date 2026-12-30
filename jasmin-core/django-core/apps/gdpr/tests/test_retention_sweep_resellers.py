"""The retention sweep erases a reseller ten years after the end of the
calendar year of its last order, delivery note or invoice, or of the farm's
last purchase from it.

The clock stands on 2026-06-03, so the last activity has to lie in 2015 or
before.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine

from apps.authz.roles import Role
from apps.commissioning.models import (
    InvoiceReseller,
    OrganicCertificate,
    Purchase,
    Reseller,
)
from apps.commissioning.tests.factories import (
    AdditionalTheoreticalPurchaseFactory,
    DeliveryNoteResellerFactory,
    DeliveryStationFactory,
    HarvestFactory,
    InvoiceResellerFactory,
    JasminUserFactory,
    MemberFactory,
    MovementShareArticleFactory,
    OrderContentFactory,
    OrderFactory,
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    TheoreticalHarvestFactory,
    TheoreticalPurchaseFactory,
)
from apps.gdpr.models import DeletionLog
from apps.gdpr.services import GDPRService
from apps.gdpr.services.lapsed_resellers import reseller_retention_cutoff
from apps.gdpr.services.subjects import ANONYMIZED_EMAIL_SUFFIX, ErasureSubject
from apps.gdpr.tasks import (
    _clear_control_numbers_of_erased_resellers,
    _clear_document_notes_of_erased_resellers,
    _delete_certificates_kept_by_erasure,
    _run_resellers_for_current_schema,
)

CUTOFF = datetime.date(2015, 12, 31)


@pytest.fixture(autouse=True)
def _june_2026():
    with time_machine.travel(datetime.datetime(2026, 6, 3, 12, 0), tick=False):
        yield


def _sweep() -> tuple[int, int]:
    return _run_resellers_for_current_schema(reseller_retention_cutoff())


def _reseller_last_active_in(year: int, **reseller_fields):
    reseller = ResellerFactory(**reseller_fields)
    order = OrderFactory(reseller=reseller, year=year, delivery_week=10)
    DeliveryNoteResellerFactory(order=order, date=datetime.date(year, 3, 10))
    InvoiceResellerFactory(
        reseller=reseller, date=datetime.date(year, 3, 31), has_been_paid=True
    )
    return reseller


def _supplier_last_bought_from_in(year: int, **reseller_fields):
    """A reseller with one purchase of ``year``, by default a seller out of use
    that was never a customer."""
    fields = {"is_reseller": False, "is_seller": True, "is_active_seller": False}
    reseller = ResellerFactory(linked_user=None, **(fields | reseller_fields))
    PurchaseFactory(
        seller=reseller, year=year, delivery_week=10, amount=5, note="vorher anrufen"
    )
    return reseller


def _order_line_with_copies(reseller) -> list:
    """An order line with a note, its planned harvest, and the documented
    harvest and its stock movement the note was copied to."""
    article = ShareArticleFactory()
    fields = {"share_article": article, "note": "bei Huber abgeben"}
    line = OrderContentFactory(order=OrderFactory(reseller=reseller), **fields)
    planned = TheoreticalHarvestFactory(
        share_content=None, order_content=line, **fields
    )
    harvest = HarvestFactory(amount=20, **fields)
    movement = MovementShareArticleFactory(harvest=harvest, **fields)
    return [line, planned, harvest, movement]


def _is_erased(reseller) -> bool:
    reseller.refresh_from_db()
    return DeletionLog.objects.filter(reseller_pk=reseller.pk).exists()


@pytest.mark.django_db
class TestResellerRetentionSweep:
    def test_the_cutoff_is_the_end_of_the_year_eleven_years_back(self):
        assert reseller_retention_cutoff() == CUTOFF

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

    @pytest.mark.parametrize("active", [True, False])
    def test_a_supplier_without_any_activity_stays(self, tenant, active):
        reseller = ResellerFactory(
            linked_user=None,
            is_reseller=False,
            is_supplier=True,
            is_active_supplier=active,
        )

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

    def test_a_purchase_planned_from_an_old_customer_keeps_it(self, tenant):
        reseller = _reseller_last_active_in(
            2015, linked_user=None, is_seller=True, is_active_seller=False
        )
        TheoreticalPurchaseFactory(
            seller=reseller, year=2026, delivery_week=24, share_content=None
        )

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

    def test_certificates_go_ten_years_after_the_last_purchase(self, tenant):
        """An erasure on request keeps the certificates that prove a recent
        purchase was organic; the sweep deletes them once its period has ended."""
        reseller = ResellerFactory(
            linked_user=None, is_seller=True, organic_control_number="DE-ÖKO-006-1"
        )
        still_in_use = ResellerFactory(linked_user=None, is_seller=True)
        for holder in (reseller, still_in_use):
            OrganicCertificate.objects.create(
                reseller=holder,
                certificate_number="C-1",
                valid_from=datetime.date(2015, 1, 5),
            )
        purchase = PurchaseFactory(seller=reseller, year=2016, delivery_week=3)

        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        assert _delete_certificates_kept_by_erasure(tenant) == 0
        reseller.refresh_from_db()
        assert reseller.organic_control_number is None
        assert reseller.organic_certificates.count() == 1

        Purchase.objects.filter(pk=purchase.pk).update(year=2015)
        assert _delete_certificates_kept_by_erasure(tenant) == 1
        assert not reseller.organic_certificates.exists()
        assert still_in_use.organic_certificates.count() == 1

    def test_an_erased_supplier_put_back_into_use_keeps_its_new_certification(
        self, tenant
    ):
        """The row still carries the placeholder name, and nothing has been
        bought from it again yet."""
        reseller = ResellerFactory(linked_user=None, is_seller=True)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        Reseller.objects.filter(pk=reseller.pk).update(
            is_active_seller=True, organic_control_number="DE-ÖKO-006-1"
        )
        OrganicCertificate.objects.create(
            reseller=reseller,
            certificate_number="C-1",
            valid_from=datetime.date(2026, 1, 5),
        )

        assert _delete_certificates_kept_by_erasure(tenant) == 0
        _clear_control_numbers_of_erased_resellers()

        reseller.refresh_from_db()
        assert reseller.organic_certificates.count() == 1
        assert reseller.organic_control_number == "DE-ÖKO-006-1"

    def test_a_control_number_left_by_an_earlier_erasure_is_cleared(self, tenant):
        erased, other = (
            ResellerFactory(linked_user=None, organic_control_number="DE-ÖKO-006-1")
            for _ in range(2)
        )
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(erased))
        Reseller.objects.filter(pk=erased.pk).update(
            organic_control_number="DE-ÖKO-006-1"
        )

        _clear_control_numbers_of_erased_resellers()

        erased.refresh_from_db()
        other.refresh_from_db()
        assert erased.organic_control_number is None
        assert other.organic_control_number == "DE-ÖKO-006-1"

    def test_document_notes_left_by_an_earlier_erasure_are_cleared(self, tenant):
        erased, back_in_use, other = (
            ResellerFactory(linked_user=None) for _ in range(3)
        )
        for reseller in (erased, back_in_use):
            GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        Reseller.objects.filter(pk=back_in_use.pk).update(is_active_reseller=True)
        orders = {
            reseller.pk: OrderFactory(
                reseller=reseller, year=2026, delivery_week=10, note="bei Huber abgeben"
            )
            for reseller in (erased, back_in_use, other)
        }

        _clear_document_notes_of_erased_resellers()

        for order in orders.values():
            order.refresh_from_db()
        assert orders[erased.pk].note is None
        assert orders[back_in_use.pk].note == "bei Huber abgeben"
        assert orders[other.pk].note == "bei Huber abgeben"

    def test_the_copies_of_an_order_note_go_in_the_same_run(self, tenant):
        """They are found through the order line's note, so clearing it first
        would leave them behind for good."""
        reseller = ResellerFactory(linked_user=None)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        rows = _order_line_with_copies(reseller)

        _clear_document_notes_of_erased_resellers()

        for row in rows:
            row.refresh_from_db()
            assert row.note is None, row._meta.label

    def test_a_row_back_in_use_as_a_supplier_loses_only_its_customer_notes(
        self, tenant
    ):
        reseller = ResellerFactory(linked_user=None)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        Reseller.objects.filter(pk=reseller.pk).update(
            is_seller=True, is_active_seller=True
        )
        old = _order_line_with_copies(reseller)
        purchase = PurchaseFactory(
            seller=reseller, delivery_week=23, note="vorher anrufen"
        )

        _clear_document_notes_of_erased_resellers()

        for row in old:
            row.refresh_from_db()
            assert row.note is None, row._meta.label
        purchase.refresh_from_db()
        assert purchase.note == "vorher anrufen"

    def test_purchase_notes_left_by_an_earlier_erasure_are_cleared(self, tenant):
        reseller = ResellerFactory(linked_user=None, is_seller=True)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        purchase = PurchaseFactory(seller=reseller, note="vorher anrufen")

        _clear_document_notes_of_erased_resellers()

        purchase.refresh_from_db()
        assert purchase.note is None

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


@pytest.mark.django_db
class TestSupplierRetentionSweep:
    """A reseller the farm only bought from has no order, delivery note or
    invoice: its last purchase starts the ten years."""

    def test_a_supplier_last_bought_from_in_2015_is_erased(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)
        assert reseller.contact.company_name == "Gelöscht"
        assert reseller.contact.email is None
        purchase = Purchase.objects.get(seller=reseller)
        assert purchase.amount == 5
        assert purchase.note is None

    def test_a_purchase_in_the_first_week_of_2016_keeps_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        PurchaseFactory(seller=reseller, year=2016, delivery_week=1)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_purchase_without_an_amount_yet_keeps_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        PurchaseFactory(seller=reseller, year=2026, delivery_week=24, amount=None)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_planned_purchase_keeps_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        TheoreticalPurchaseFactory(
            seller=reseller, year=2026, delivery_week=24, share_content=None
        )

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_an_additional_planned_purchase_keeps_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        AdditionalTheoreticalPurchaseFactory(
            seller=reseller, year=2026, delivery_week=24
        )

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_a_purchase_planned_in_2015_does_not_keep_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        TheoreticalPurchaseFactory(
            seller=reseller, year=2015, delivery_week=24, share_content=None
        )

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)

    @pytest.mark.parametrize(
        "role",
        [
            {"is_active_seller": True},
            {"is_seller": False, "is_supplier": True},
            {"is_reseller": True},
            {"is_donation_recipient": True},
        ],
        ids=["seller", "supplier", "customer", "donation recipient"],
    )
    def test_an_active_role_keeps_the_supplier(self, tenant, role):
        reseller = _supplier_last_bought_from_in(2015, **role)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    @pytest.mark.parametrize(
        "role",
        [
            {"is_seller": False, "is_supplier": True, "is_active_supplier": False},
            {"is_reseller": True, "is_active_reseller": False},
            {"is_donation_recipient": True, "is_active_donation_recipient": False},
        ],
        ids=["supplier", "customer", "donation recipient"],
    )
    def test_a_role_out_of_use_does_not_keep_the_supplier(self, tenant, role):
        reseller = _supplier_last_bought_from_in(2015, **role)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)

    def test_an_order_in_2016_keeps_the_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        OrderFactory(reseller=reseller, year=2016, delivery_week=1)

        assert _sweep() == (0, 0)
        assert not _is_erased(reseller)

    def test_its_organic_certificate_goes_with_it(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        OrganicCertificate.objects.create(
            reseller=reseller,
            certificate_number="C-1",
            valid_from=datetime.date(2015, 1, 5),
        )

        assert _sweep() == (1, 0)
        assert not reseller.organic_certificates.exists()

    def test_the_contact_of_a_delivery_station_stays(self, tenant):
        reseller = _supplier_last_bought_from_in(
            2015,
            contact__company_name="Hofladen Huber",
            contact__order_email="bestellung@example.com",
        )
        DeliveryStationFactory(contact=reseller.contact)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)
        assert reseller.contact.company_name == "Hofladen Huber"
        assert reseller.contact.order_email is None

    def test_an_article_keeps_naming_its_erased_supplier(self, tenant):
        reseller = _supplier_last_bought_from_in(2015)
        article = ShareArticleFactory(is_purchased=True, seller_1=reseller)

        assert _sweep() == (1, 0)
        assert _is_erased(reseller)
        article.refresh_from_db()
        assert article.seller_1_id == reseller.pk

    def test_an_erased_supplier_is_not_swept_again(self, tenant):
        _supplier_last_bought_from_in(2015)
        _sweep()

        assert _sweep() == (0, 0)
