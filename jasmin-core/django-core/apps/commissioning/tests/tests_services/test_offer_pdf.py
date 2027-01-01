"""The PDF that goes out with an offer email: uploaded before the send, attached,
kept as sent, and deleted after its retention period."""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest import mock

import pytest
import time_machine
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.commissioning.models import OfferPdf, OfferSending
from apps.commissioning.services import OfferService
from apps.commissioning.services.scheduled_upkeep import prune_offer_pdfs
from apps.commissioning.tasks import run_bulk_offer_send
from apps.commissioning.tests.factories import (
    OfferFactory,
    OfferGroupFactory,
    OfferPdfFactory,
    ResellerFactory,
)
from apps.notifications.models import BackgroundJob
from apps.shared.tenants.models import Tenant

pytestmark = pytest.mark.django_db

URL_UPLOAD = reverse("upload_offer_pdf")
URL_STATUS = reverse("offer_sending_status")

EMAIL_CTX = {
    "tenant_name": "Hof",
    "tenant_language": "en",
    "bank_details": "",
    "frontend_base_url": "https://test.example.org",
}


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def offer_group(tenant):
    return OfferGroupFactory()


@pytest.fixture
def reseller(offer_group):
    return ResellerFactory(offer_group=offer_group)


def _upload(client, offer_group, reseller, content=b"%PDF-1.4 new", year=2026):
    return client.post(
        URL_UPLOAD,
        {
            "offer_group": offer_group.id,
            "reseller": reseller.id,
            "year": year,
            "delivery_week": 15,
            "file": SimpleUploadedFile(
                "o.pdf", content, content_type="application/pdf"
            ),
        },
        format="multipart",
    )


def _record_sent(offer_group, reseller, offer_pdf=None) -> None:
    OfferSending.objects.create(
        offer_group=offer_group,
        reseller=reseller,
        year=2026,
        delivery_week=15,
        offer_pdf=offer_pdf,
    )


def _content(offer_pdf) -> bytes:
    with offer_pdf.file.open("rb") as file_handle:
        return file_handle.read()


def _is_on_disk(stored_file) -> bool:
    return stored_file.storage.exists(stored_file.name)


class TestUpload:
    def test_it_is_stored_for_the_reseller_and_week(
        self, api_client, offer_group, reseller
    ):
        response = _upload(api_client, offer_group, reseller)

        assert response.status_code == 204, response.data
        offer_pdf = OfferPdf.objects.get(reseller=reseller)
        assert (offer_pdf.year, offer_pdf.delivery_week) == (2026, 15)
        assert _content(offer_pdf) == b"%PDF-1.4 new"

    def test_a_new_one_leaves_the_earlier_one_as_it_is(
        self, api_client, offer_group, reseller
    ):
        _upload(api_client, offer_group, reseller, b"%PDF-1.4 old")
        earlier = OfferPdf.objects.get(reseller=reseller)

        _upload(api_client, offer_group, reseller)

        earlier.refresh_from_db()
        assert _content(earlier) == b"%PDF-1.4 old"
        assert OfferPdf.objects.filter(reseller=reseller).count() == 2

    @pytest.mark.parametrize("year", [1899, 40000])
    def test_a_year_out_of_range_is_refused(
        self, api_client, offer_group, reseller, year
    ):
        response = _upload(api_client, offer_group, reseller, year=year)

        assert response.status_code == 400

    def test_a_file_that_is_no_pdf_is_refused(self, api_client, offer_group, reseller):
        response = _upload(api_client, offer_group, reseller, b"<html></html>")

        assert response.status_code == 400
        assert not OfferPdf.objects.filter(reseller=reseller).exists()

    def test_a_reseller_of_another_group_is_not_found(self, api_client, offer_group):
        other = ResellerFactory(offer_group=OfferGroupFactory())

        assert _upload(api_client, offer_group, other).status_code == 404

    def test_it_takes_the_office_role(
        self, anon_client, member_user, offer_group, reseller
    ):
        anon_client.force_authenticate(member_user)

        assert _upload(anon_client, offer_group, reseller).status_code == 403


class TestSend:
    def _send(self, offer_group, *resellers, during_the_send=None):
        def send(*_args, **_kwargs):
            if during_the_send:
                during_the_send()
            return True

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            side_effect=send,
        ) as send_email:
            result = OfferService.bulk_send_offers_via_email(
                reseller_ids=[reseller.id for reseller in resellers],
                year=2026,
                delivery_week=15,
                offer_group=offer_group,
                email_ctx=EMAIL_CTX,
            )
        return result, send_email

    def _offer(self, offer_group, **values):
        return OfferFactory(
            offer_group=offer_group,
            **{"is_finalized": True, "price_1": Decimal("2.50"), **values},
        )

    def test_each_reseller_gets_their_own_pdf(self, offer_group, reseller):
        second = ResellerFactory(offer_group=offer_group)
        self._offer(offer_group)
        OfferPdfFactory(
            offer_group=offer_group, reseller=reseller, file__data=b"%PDF first"
        )
        OfferPdfFactory(
            offer_group=offer_group, reseller=second, file__data=b"%PDF second"
        )

        _result, send_email = self._send(offer_group, reseller, second)

        sent = {
            call.kwargs["related_object_id"]: call.kwargs["attachments"]
            for call in send_email.call_args_list
        }
        assert sent == {
            reseller.id: [("Offer-week-15-2026.pdf", b"%PDF first", "application/pdf")],
            second.id: [("Offer-week-15-2026.pdf", b"%PDF second", "application/pdf")],
        }

    def test_the_newest_one_goes_out(self, offer_group, reseller):
        self._offer(offer_group)
        now = timezone.now()
        newest = OfferPdfFactory(
            offer_group=offer_group,
            reseller=reseller,
            created_at=now,
            file__data=b"%PDF newest",
        )
        OfferPdfFactory(
            offer_group=offer_group,
            reseller=reseller,
            created_at=now - datetime.timedelta(hours=1),
        )

        _result, send_email = self._send(offer_group, reseller)

        assert send_email.call_args.kwargs["attachments"][0][1] == b"%PDF newest"
        assert OfferSending.objects.get(reseller=reseller).offer_pdf == newest

    def test_an_upload_during_a_send_changes_nothing_about_it(
        self, api_client, offer_group, reseller
    ):
        second = ResellerFactory(offer_group=offer_group)
        self._offer(offer_group)
        sent = {
            each.id: OfferPdfFactory(offer_group=offer_group, reseller=each)
            for each in (reseller, second)
        }

        def upload_both():
            for each in (reseller, second):
                _upload(api_client, offer_group, each)

        result, _send_email = self._send(
            offer_group, reseller, second, during_the_send=upload_both
        )

        assert result["successful"] == 2
        assert {
            sending.reseller_id: sending.offer_pdf
            for sending in OfferSending.objects.filter(offer_group=offer_group)
        } == sent

    @pytest.mark.parametrize("file_is_gone", [False, True])
    def test_without_a_pdf_no_email_goes_out(self, offer_group, reseller, file_is_gone):
        self._offer(offer_group)
        if file_is_gone:
            offer_pdf = OfferPdfFactory(offer_group=offer_group, reseller=reseller)
            offer_pdf.file.storage.delete(offer_pdf.file.name)

        result, send_email = self._send(offer_group, reseller)

        assert result["failed"] == 1
        assert "PDF is missing" in result["results"][0]["error"]
        send_email.assert_not_called()
        assert not OfferSending.objects.filter(reseller=reseller).exists()

    @pytest.mark.parametrize(
        "values", [{"price_1": None}, {"is_finalized": False}], ids=["price", "draft"]
    )
    def test_with_nothing_to_offer_no_email_goes_out(
        self, offer_group, reseller, values
    ):
        self._offer(offer_group, **values)
        OfferPdfFactory(offer_group=offer_group, reseller=reseller)

        result, send_email = self._send(offer_group, reseller)

        assert result["failed"] == 1
        send_email.assert_not_called()

    @pytest.mark.parametrize(
        ("queued_kwargs", "expected"),
        [
            ({}, ("Hof Sonne", "de", "KW 15/2026")),
            ({"email_ctx": EMAIL_CTX}, ("Hof", "en", "Week 15, 2026")),
        ],
        ids=["queued without a context", "queued with its context"],
    )
    def test_the_job_writes_in_the_farms_name_and_language(
        self, tenant, offer_group, reseller, queued_kwargs, expected
    ):
        farm_name, language, period = expected
        Tenant.objects.filter(pk=tenant.pk).update(
            name="Hof Sonne", tenant_language="de"
        )
        self._offer(offer_group)
        OfferPdfFactory(offer_group=offer_group, reseller=reseller)
        job = BackgroundJob.objects.create(kind="offer.bulk_send")

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            return_value=True,
        ) as send_email:
            run_bulk_offer_send.call_local(
                schema_name=tenant.schema_name,
                job_id=str(job.id),
                reseller_ids=[reseller.id],
                year=2026,
                delivery_week=15,
                offer_group_id=offer_group.id,
                **queued_kwargs,
            )

        job.refresh_from_db()
        assert (job.status, job.error) == (BackgroundJob.STATUS_DONE, "")
        assert job.result["successful"] == 1
        kwargs = send_email.call_args.kwargs
        assert kwargs["language"] == language
        assert kwargs["context"]["tenant_name"] == farm_name
        assert kwargs["context"]["offer"]["period"] == period


class TestSendingStatus:
    def _status(self, client, offer_group) -> dict:
        response = client.get(
            URL_STATUS,
            {"year": 2026, "delivery_week": 15, "offer_group": offer_group.id},
        )
        return {row["id"]: row["sent_pdf"] for row in response.data}

    def test_it_links_the_pdf_that_was_sent(self, api_client, offer_group, reseller):
        offer_pdf = OfferPdfFactory(offer_group=offer_group, reseller=reseller)
        assert self._status(api_client, offer_group) == {reseller.id: None}

        _record_sent(offer_group, reseller, offer_pdf)
        _upload(api_client, offer_group, reseller)

        assert offer_pdf.file.name in self._status(api_client, offer_group)[reseller.id]

    def test_an_email_sent_without_a_pdf_links_none(
        self, api_client, offer_group, reseller
    ):
        _record_sent(offer_group, reseller)
        _upload(api_client, offer_group, reseller)

        assert self._status(api_client, offer_group) == {reseller.id: None}


class TestPruning:
    @pytest.fixture(autouse=True)
    def frozen_clock(self):
        with time_machine.travel(
            datetime.datetime(2033, 1, 3, 12, 0, tzinfo=datetime.UTC), tick=False
        ):
            yield

    def _pdf(self, offer_group, created_at, *, sent) -> OfferPdf:
        reseller = ResellerFactory(offer_group=offer_group)
        offer_pdf = OfferPdfFactory(
            offer_group=offer_group, reseller=reseller, created_at=created_at
        )
        if sent:
            _record_sent(offer_group, reseller, offer_pdf)
        return offer_pdf

    def test_sent_ones_stay_six_full_calendar_years(self, offer_group):
        expired = self._pdf(
            offer_group,
            datetime.datetime(2026, 12, 31, 12, 0, tzinfo=datetime.UTC),
            sent=True,
        )
        kept = self._pdf(
            offer_group,
            datetime.datetime(2027, 1, 4, 12, 0, tzinfo=datetime.UTC),
            sent=True,
        )

        prune_offer_pdfs()

        assert list(OfferPdf.objects.filter(pk__in=[expired.pk, kept.pk])) == [kept]
        assert _is_on_disk(kept.file)
        assert not _is_on_disk(expired.file)
        # The email still counts as sent.
        assert (
            OfferSending.objects.get(reseller=expired.reseller_id).offer_pdf_id is None
        )

    def test_unsent_ones_go_after_a_week(self, offer_group):
        now = timezone.now()
        abandoned = self._pdf(offer_group, now - datetime.timedelta(days=8), sent=False)
        fresh = self._pdf(offer_group, now - datetime.timedelta(days=6), sent=False)

        prune_offer_pdfs()

        assert list(OfferPdf.objects.filter(pk__in=[abandoned.pk, fresh.pk])) == [fresh]

    def test_a_deactivated_tenants_ones_go_too(self, offer_group, tenant):
        abandoned = self._pdf(
            offer_group, timezone.now() - datetime.timedelta(days=8), sent=False
        )
        Tenant.objects.filter(pk=tenant.pk).update(is_active=False)

        prune_offer_pdfs()

        assert not OfferPdf.objects.filter(pk=abandoned.pk).exists()

    def test_one_a_newer_one_was_sent_instead_of_goes_too(self, offer_group):
        last_week = timezone.now() - datetime.timedelta(days=8)
        sent = self._pdf(offer_group, last_week, sent=True)
        superseded = OfferPdfFactory(
            offer_group=offer_group, reseller=sent.reseller, created_at=last_week
        )

        prune_offer_pdfs()

        assert list(OfferPdf.objects.filter(pk__in=[sent.pk, superseded.pk])) == [sent]
