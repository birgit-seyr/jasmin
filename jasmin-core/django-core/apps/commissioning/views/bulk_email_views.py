"""The office's bulk emails to resellers: offers, documents, payment reminders and
payment receipts.

Each runs as a background job (202, the client polls the job) or, where the
deployment has none (``has_email_records``), within the request (200, see
``services.bulk_email_direct``). The receipts go out with the payment itself;
their endpoint sends only what that request had no time for.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import RequiresStepUp
from apps.authz.permissions import APIViewRolePermissionsMixin, IsOffice
from apps.shared.host_capabilities import has_email_records
from apps.shared.request_utils import auth_user, body
from apps.shared.tenants.email_service import (
    assert_tenant_can_send_email,
    capture_tenant_email_context,
)
from core.serializers import ErrorResponseSerializer

from ..errors import CommissioningError, OfferGroupNotFound
from ..models import OfferGroup
from ..serializers.bulk_serializer import (
    BulkEmailSendResultSerializer,
    BulkIdsRequestSerializer,
)
from ..serializers.reseller_requests_serializer import (
    BackgroundJobEnqueueResponseSerializer,
    BulkDocumentRequestSerializer,
    BulkSendOffersRequestSerializer,
)
from ..services import OfferService
from ..services.bulk_email_direct import by_reseller, one_by_one, send_within_request
from ..services.document_email import bulk_send_documents
from ..services.invoice_reminder import bulk_send_invoice_reminders
from ..services.payment_receipts import send_receipts_within_request
from ..utils.lookup import get_or_404
from ..utils.validation_utils import parse_bulk_ids, validate_bulk_document_request

_WITHIN_THE_REQUEST = (
    " Inside a host application without background jobs the emails go out "
    "within the request instead: it answers 200 with the results and the "
    "``remaining_ids`` it had no time for, to be sent with another request."
)


@transaction.atomic
def _enqueue(request: Request, *, kind: str, task: Any, task_kwargs: dict) -> Response:
    """Queue the send as a background job of which only one per ``kind`` runs."""
    from apps.notifications.jobs import enqueue_job

    job = enqueue_job(
        kind=kind,
        task=task,
        task_kwargs=task_kwargs,
        created_by=auth_user(request),
        exclusive=True,
    )
    return Response(
        BackgroundJobEnqueueResponseSerializer(
            {"job_id": job.id, "kind": job.kind, "status": job.status}
        ).data,
        status=status.HTTP_202_ACCEPTED,
    )


class BulkSendInvoiceRemindersViaEmailView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsOffice
    write_permission = IsOffice
    # Step-up required: sends mass outbound email (one per reseller
    # across every overdue invoice). A stolen session shouldn't be able
    # to fan out hundreds of emails on the tenant's SMTP without a
    # fresh password re-confirmation.
    permission_classes = (RequiresStepUp,)

    @extend_schema(
        summary="Enqueue bulk invoice-reminder job",
        description=(
            "Enqueues a Huey background job that sends consolidated "
            "payment-reminder emails (one per reseller, covering all "
            "of their ticked overdue invoices). Returns 202 with a "
            "``job_id``; the frontend polls ``GET /api/notifications/"
            "jobs/{job_id}/`` until status is ``done`` or ``failed``."
            + _WITHIN_THE_REQUEST
        ),
        request=BulkDocumentRequestSerializer,
        responses={
            200: BulkEmailSendResultSerializer,
            202: BackgroundJobEnqueueResponseSerializer,
            400: ErrorResponseSerializer,
            # ``JobAlreadyRunning``; within the request also
            # ``EmailSendingNotSetUp`` — the tenant has no SMTP host of its own.
            409: ErrorResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        order_ids = parse_bulk_ids(request)
        model = body(request).get("model")

        if model != "invoice":
            raise CommissioningError(
                "model must be 'invoice'",
                field="model",
                code="bulk_invoice_reminder.model_invalid",
            )

        kind = "invoice_reminder.bulk_send"
        if has_email_records():
            from apps.commissioning.tasks import run_bulk_invoice_reminder_send

            return _enqueue(
                request,
                kind=kind,
                task=run_bulk_invoice_reminder_send,
                task_kwargs={"order_ids": [str(order_id) for order_id in order_ids]},
            )

        assert_tenant_can_send_email()
        email_ctx = capture_tenant_email_context()
        return Response(
            send_within_request(
                kind,
                by_reseller(order_ids),
                lambda ids: bulk_send_invoice_reminders(
                    order_ids=ids, email_ctx=email_ctx
                ),
            )
        )


class BulkSendDocumentsViaEmailView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsOffice
    write_permission = IsOffice
    # Step-up required: one email per selected document goes out from the
    # tenant's mail server, which a stolen session must not fan out unconfirmed.
    permission_classes = (RequiresStepUp,)

    @extend_schema(
        summary="Enqueue a bulk send of invoices or delivery notes",
        description=(
            "Enqueues a Huey background job that emails each selected order's "
            "finalized invoice or delivery note (``model``) as a PDF to the "
            "reseller's invoice address. A document already sent is skipped; "
            "one that can't be sent (not finalized, no PDF, no address, "
            "invoices on paper only) is reported in the job result. Returns "
            "202 with a ``job_id``; the frontend polls ``GET /api/"
            "notifications/jobs/{job_id}/`` until status is ``done`` or "
            "``failed``." + _WITHIN_THE_REQUEST
        ),
        request=BulkDocumentRequestSerializer,
        responses={
            200: BulkEmailSendResultSerializer,
            202: BackgroundJobEnqueueResponseSerializer,
            400: ErrorResponseSerializer,
            # ``EmailSendingNotSetUp`` — the tenant has no SMTP host of its own;
            # ``JobAlreadyRunning``.
            409: ErrorResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        params = validate_bulk_document_request(request)
        assert_tenant_can_send_email()
        order_ids, model = params["order_ids"], params["model"]

        kind = f"{model}.bulk_send"
        if has_email_records():
            from apps.commissioning.tasks import run_bulk_document_send

            return _enqueue(
                request,
                kind=kind,
                task=run_bulk_document_send,
                task_kwargs={
                    "order_ids": [str(order_id) for order_id in order_ids],
                    "model": model,
                },
            )

        return Response(
            send_within_request(
                kind,
                one_by_one(order_ids),
                lambda ids: bulk_send_documents(order_ids=ids, model=model),
            )
        )


class BulkSendPaymentReceiptsViaEmailView(APIViewRolePermissionsMixin, APIView):
    """No step-up: marking an invoice as paid, which sends the same receipts,
    asks for none, and a receipt only ever goes to the stored address of a
    reseller whose invoice is paid. A password prompt here would also come after
    the payment is recorded, and dismissing it would lose the receipts."""

    read_permission = IsOffice
    write_permission = IsOffice

    @extend_schema(
        summary="Send the payment receipts that are left over",
        description=(
            "Emails the receipts of the invoices (``ids``) that "
            "``bulk_set_to_paid_documents`` returned as "
            "``remaining_receipt_ids``, and answers with those it had no time "
            "for in turn. An invoice no longer marked as paid gets no receipt "
            "and no row."
        ),
        request=BulkIdsRequestSerializer,
        responses={
            200: BulkEmailSendResultSerializer,
            400: ErrorResponseSerializer,
            # ``EmailSendingNotSetUp`` — the tenant has no SMTP host of its own;
            # ``JobAlreadyRunning``.
            409: ErrorResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        invoice_ids = parse_bulk_ids(request)
        assert_tenant_can_send_email()
        return Response(send_receipts_within_request(invoice_ids))


class BulkSendOffersViaEmailView(APIViewRolePermissionsMixin, APIView):
    read_permission = IsOffice
    write_permission = IsOffice
    # Step-up required: fans out offer emails to every selected
    # reseller. Same blast-radius reasoning as the invoice-reminder
    # variant above.
    permission_classes = (RequiresStepUp,)

    @extend_schema(
        summary="Enqueue bulk offer-send job",
        description=(
            "Enqueues a Huey background job that sends offer emails to "
            "the selected resellers. Returns 202 with a ``job_id``; the "
            "frontend polls ``GET /api/notifications/jobs/{job_id}/`` "
            "until status is ``done`` or ``failed``. The job's ``result`` "
            "holds ``total_processed``, ``successful``, ``failed`` and "
            "``results``: one entry per reseller with ``reseller_id``, "
            "``reseller_name``, ``success`` and, where it applies, ``error`` "
            "with its ``error_code``, or ``already_sent``." + _WITHIN_THE_REQUEST
        ),
        request=BulkSendOffersRequestSerializer,
        responses={
            200: BulkEmailSendResultSerializer,
            202: BackgroundJobEnqueueResponseSerializer,
            # ``JobAlreadyRunning``; within the request also
            # ``EmailSendingNotSetUp`` — the tenant has no SMTP host of its own.
            409: ErrorResponseSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        serializer = BulkSendOffersRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        offer_group = get_or_404(
            OfferGroup, data["offer_group"], "Offer group", error_cls=OfferGroupNotFound
        )

        kind = "offer.bulk_send"
        if has_email_records():
            from apps.commissioning.tasks import run_bulk_offer_send

            return _enqueue(
                request,
                kind=kind,
                task=run_bulk_offer_send,
                task_kwargs={
                    "reseller_ids": data["reseller_ids"],
                    "year": data["year"],
                    "delivery_week": data["delivery_week"],
                    "offer_group_id": str(offer_group.id),
                },
            )

        assert_tenant_can_send_email()
        email_ctx = capture_tenant_email_context()
        return Response(
            send_within_request(
                kind,
                one_by_one(data["reseller_ids"]),
                lambda ids: OfferService.bulk_send_offers_via_email(
                    reseller_ids=ids,
                    year=data["year"],
                    delivery_week=data["delivery_week"],
                    offer_group=offer_group,
                    email_ctx=email_ctx,
                ),
            )
        )
