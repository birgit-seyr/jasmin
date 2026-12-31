"""Requests the farm handles for a member, a reseller or a login.

Someone without a login, or who asks by letter, email, phone or in person,
can't use the self-service endpoints in :mod:`.views`. The office answers them
here, keyed by the member or reseller record. A login that belongs to neither,
a colleague's for instance, is answered by an admin, who alone manages logins.
"""

from __future__ import annotations

import logging

from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import RequiresStepUp
from apps.authz.permissions import IsAdmin, IsOffice
from apps.commissioning.models import Member, Reseller
from apps.shared.request_utils import auth_user, body, client_ip
from core.errors import NotFoundError
from core.serializers import ErrorResponseSerializer
from core.tenant_db import connection

from .errors import (
    InvalidDeletionChannel,
    RetentionPeriodActive,
    SubjectAlreadyErased,
)
from .models import OFFICE_DELETION_CHANNELS
from .serializers import (
    AdminFiledDeletionSerializer,
    AdminFileDeletionRequestSerializer,
    AdminSubjectAccessBundleSerializer,
)
from .services import GDPRService, send_deletion_approved_email
from .services.subjects import ErasureSubject

logger = logging.getLogger("gdpr")

_SUBJECT_ID_PARAMETERS = {
    "member": OpenApiParameter(
        name="member_id", location=OpenApiParameter.PATH, type=str
    ),
    "reseller": OpenApiParameter(
        name="reseller_id", location=OpenApiParameter.PATH, type=str
    ),
    "user": OpenApiParameter(name="user_id", location=OpenApiParameter.PATH, type=str),
}


def _member_subject(member_id: str) -> ErasureSubject:
    member = Member.objects.select_related("user").filter(pk=member_id).first()
    if member is None:
        raise NotFoundError("Member not found.")
    return ErasureSubject.of_member(member)


def _reseller_subject(reseller_id: str) -> ErasureSubject:
    reseller = (
        Reseller.objects.select_related("linked_user", "contact")
        .filter(pk=reseller_id)
        .first()
    )
    if reseller is None:
        raise NotFoundError("Reseller not found.")
    return ErasureSubject.of_reseller(reseller)


def _user_subject(user_id: str) -> ErasureSubject:
    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        raise NotFoundError("User not found.")
    return ErasureSubject.of_user(user)


def _subject_log_ref(subject: ErasureSubject) -> str:
    return " ".join(
        f"{name}={record.pk}"
        for name, record in (
            ("user", subject.user),
            ("member", subject.member),
            ("reseller", subject.reseller),
        )
        if record is not None
    )


def _erase_subject(request: Request, subject: ErasureSubject) -> Response:
    """File the subject's deletion request as the office received it, then
    approve and run it straight away.

    A refused erasure leaves the request in the pending inbox: for an admin
    when the login is above the caller's own, or until the retention
    obligations the 409 names, along with ``request_id``, are closed."""
    channel = body(request).get("channel")
    if not isinstance(channel, str) or channel not in {
        value for value, _label in OFFICE_DELETION_CHANNELS
    }:
        raise InvalidDeletionChannel(
            "Say how the person asked: email, letter, phone or in person."
        )
    if subject.is_erased:
        raise SubjectAlreadyErased("This person's personal data is already erased.")

    admin = auth_user(request)
    contact_kept = GDPRService.contact_kept_for_station(subject.reseller)
    deletion_request = GDPRService.file_deletion_for_subject(
        subject, admin_user=admin, channel=channel, requested_ip=client_ip(request)
    )
    try:
        deletion_request = GDPRService.admin_approve_deletion(
            deletion_request, admin_user=admin
        )
    except RetentionPeriodActive as exc:
        raise RetentionPeriodActive(
            exc.details["reasons"],
            blocker_codes=exc.details["blocker_codes"],
            request_id=deletion_request.pk,
        ) from None

    send_deletion_approved_email(deletion_request)
    logger.warning(
        "gdpr.deletion_executed_for_office request_id=%s %s channel=%s actor=%s "
        "tenant=%s ip=%s",
        deletion_request.pk,
        _subject_log_ref(subject),
        channel,
        admin.email,
        connection.schema_name,
        client_ip(request),
    )
    return Response(
        AdminFiledDeletionSerializer(
            {
                "request_id": deletion_request.pk,
                "state": str(deletion_request.state),
                "contact_kept_for_station": contact_kept,
            }
        ).data
    )


def _subject_access_response(request: Request, subject: ErasureSubject) -> Response:
    GDPRService.refuse_login_above(subject.user, auth_user(request))
    bundle = GDPRService.get_subject_access_bundle_for(subject)
    logger.warning(
        "gdpr.sar_exported_by_office %s actor=%s tenant=%s ip=%s",
        _subject_log_ref(subject),
        auth_user(request).email,
        connection.schema_name,
        client_ip(request),
    )
    return Response(AdminSubjectAccessBundleSerializer(bundle).data)


_ERASE_RESPONSES = {
    200: AdminFiledDeletionSerializer,
    400: ErrorResponseSerializer,
    401: ErrorResponseSerializer,
    403: ErrorResponseSerializer,
    404: ErrorResponseSerializer,
    409: ErrorResponseSerializer,
}
_SUBJECT_ACCESS_RESPONSES = {
    200: AdminSubjectAccessBundleSerializer,
    401: ErrorResponseSerializer,
    403: ErrorResponseSerializer,
    404: ErrorResponseSerializer,
}


@extend_schema(
    tags=["gdpr"],
    summary="Office: erase a member's personal data on their request (Art. 17)",
    request=AdminFileDeletionRequestSerializer,
    parameters=[_SUBJECT_ID_PARAMETERS["member"]],
    responses=_ERASE_RESPONSES,
)
@api_view(["POST"])
@permission_classes([IsOffice, RequiresStepUp])
def gdpr_admin_erase_member_view(request: Request, member_id: str) -> Response:
    """Erase a member who asked the office, including one without a login.
    Step-up like the inbox approve: the erasure is irreversible."""
    return _erase_subject(request, _member_subject(member_id))


@extend_schema(
    tags=["gdpr"],
    summary="Office: erase a reseller's personal data on their request (Art. 17)",
    request=AdminFileDeletionRequestSerializer,
    parameters=[_SUBJECT_ID_PARAMETERS["reseller"]],
    responses=_ERASE_RESPONSES,
)
@api_view(["POST"])
@permission_classes([IsOffice, RequiresStepUp])
def gdpr_admin_erase_reseller_view(request: Request, reseller_id: str) -> Response:
    """Erase a reseller who asked the office, including one without a login."""
    return _erase_subject(request, _reseller_subject(reseller_id))


@extend_schema(
    tags=["gdpr"],
    summary="Admin: erase a login's personal data on their request (Art. 17)",
    request=AdminFileDeletionRequestSerializer,
    parameters=[_SUBJECT_ID_PARAMETERS["user"]],
    responses=_ERASE_RESPONSES,
)
@api_view(["POST"])
@permission_classes([IsAdmin, RequiresStepUp])
def gdpr_admin_erase_user_view(request: Request, user_id: str) -> Response:
    """Erase the person behind a login, with the member or reseller tied to it
    if there is one."""
    return _erase_subject(request, _user_subject(user_id))


@extend_schema(
    tags=["gdpr"],
    summary="Office: a member's Subject Access Request bundle (Art. 15)",
    parameters=[_SUBJECT_ID_PARAMETERS["member"]],
    responses=_SUBJECT_ACCESS_RESPONSES,
)
@api_view(["GET"])
@permission_classes([IsOffice, RequiresStepUp])
def gdpr_admin_member_subject_access_view(request: Request, member_id: str) -> Response:
    """Everything stored about a member, for the office to send them.
    Step-up: it is the subject's complete personal data in one response."""
    return _subject_access_response(request, _member_subject(member_id))


@extend_schema(
    tags=["gdpr"],
    summary="Office: a reseller's Subject Access Request bundle (Art. 15)",
    parameters=[_SUBJECT_ID_PARAMETERS["reseller"]],
    responses=_SUBJECT_ACCESS_RESPONSES,
)
@api_view(["GET"])
@permission_classes([IsOffice, RequiresStepUp])
def gdpr_admin_reseller_subject_access_view(
    request: Request, reseller_id: str
) -> Response:
    """Everything stored about a reseller, for the office to send them."""
    return _subject_access_response(request, _reseller_subject(reseller_id))


@extend_schema(
    tags=["gdpr"],
    summary="Admin: a login's Subject Access Request bundle (Art. 15)",
    parameters=[_SUBJECT_ID_PARAMETERS["user"]],
    responses=_SUBJECT_ACCESS_RESPONSES,
)
@api_view(["GET"])
@permission_classes([IsAdmin, RequiresStepUp])
def gdpr_admin_user_subject_access_view(request: Request, user_id: str) -> Response:
    """What is stored about the person behind a login, for an admin to send
    them. An employee's name, planned days and absences in the staff plan
    aren't in it."""
    return _subject_access_response(request, _user_subject(user_id))
