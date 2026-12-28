"""HTTP layer for ConsentDocument + ConsentRecord.

Two viewsets:

  - ``ConsentDocumentViewSet`` — documents are tenant-wide reference
    data. Anyone authenticated can read (the registration UI needs
    the current privacy/SEPA text); only office staff may write.

  - ``ConsentRecordViewSet`` — per-member event log. Members may list
    + create their own records; staff may see any member's. The
    revoke action is exposed as a custom detail action and routes
    through ``ConsentService`` so the Member cache stays in sync.
"""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.db.models import ProtectedError
from django.http import FileResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.errors import PrivilegeRequired
from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrMember,
    RolePermissionsMixin,
    has_any_role,
)
from apps.shared.request_utils import auth_user, client_ip
from core.serializers import ErrorResponseSerializer

from ..errors import (
    ConsentDocumentImmutable,
    ConsentDocumentInUse,
    ConsentDocumentNotFound,
    ConsentDocumentNotInForce,
    ConsentTargetMemberUnresolved,
    MemberNotFound,
)
from ..models import ConsentDocument, ConsentRecord, Member
from ..schemas import catalogue_param
from ..scoping import own_member_id, scope_to_member
from ..serializers import (
    ConsentDocumentSerializer,
    ConsentRecordCreateSerializer,
    ConsentRecordRevokeSerializer,
    ConsentRecordSerializer,
)
from ..services import ConsentService
from ..utils.lookup import get_or_404
from ..utils.query_params import validate_query_params

logger = logging.getLogger(__name__)

# What a member consented to: the verbatim ``body``, the fields the version is
# looked up and identified by (``kind`` / ``locale`` / ``version`` /
# ``valid_from``), and ``title`` — which is rendered into the stored PDF's
# header and download filename and shown on every ConsentRecord as "you agreed
# to <title> v<version>". Frozen once any ConsentRecord references the document.
CONSENTED_DOCUMENT_LOCKED_FIELDS = (
    "body",
    "kind",
    "locale",
    "title",
    "valid_from",
    "version",
)


class ConsentDocumentViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    """CRUD over consent documents. Reads are PUBLIC — the registration
    wizard is anonymous and needs to display the privacy / SEPA /
    withdrawal text to prospective members before they sign up. Writes
    (publishing a new version) stay office-only.

    ``public_read_actions`` includes ``current`` on top of the default
    ``list`` / ``retrieve`` because the mixin only treats those two as
    reads — without listing ``current`` the wizard would still 403 on
    the document fetch.
    """

    write_permission = IsOffice
    # ``download_pdf`` is a public read like ``retrieve``: the PDF is the same
    # policy text (no member data — the consent event lives on ConsentRecord).
    public_read_actions = frozenset({"list", "retrieve", "current", "download_pdf"})
    serializer_class = ConsentDocumentSerializer
    queryset = ConsentDocument.objects.all()

    def perform_create(self, serializer: Any) -> None:
        document = serializer.save()
        # Render + store the immutable PDF at creation (body is append-only).
        # Best-effort: a render hiccup must not fail publishing the document —
        # ``download_pdf`` regenerates lazily via ensure_pdf if it's missing.
        try:
            document.ensure_pdf()
        except Exception:
            logger.exception("consent.pdf.render_failed doc=%s", document.pk)

    @extend_schema(
        responses={
            200: ConsentDocumentSerializer,
            # ``ConsentDocumentImmutable``.
            409: ErrorResponseSerializer,
        },
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().update(request, *args, **kwargs)

    @extend_schema(
        responses={
            200: ConsentDocumentSerializer,
            # ``ConsentDocumentImmutable``.
            409: ErrorResponseSerializer,
        },
    )
    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().partial_update(request, *args, **kwargs)

    def perform_update(self, serializer: Any) -> None:
        """Refuse to change what members consented to.

        Once any ConsentRecord references the document, a change to one of
        ``CONSENTED_DOCUMENT_LOCKED_FIELDS`` is a 409: ``save()`` would recompute
        ``body_sha256`` to match the new text (so the tamper check stays silent)
        while the stored PDF keeps the old one. Writes that leave those fields
        unchanged still pass, and drafts nobody consented to stay editable —
        their stale stored PDF is dropped and re-rendered from the new values.
        """
        document = serializer.instance
        changed_fields = sorted(
            field
            for field in CONSENTED_DOCUMENT_LOCKED_FIELDS
            if field in serializer.validated_data
            and serializer.validated_data[field] != getattr(document, field)
        )
        if not changed_fields:
            serializer.save()
            return

        with transaction.atomic():
            # Lock the row: recording a consent inserts a ConsentRecord whose FK
            # takes a KEY SHARE lock on this document, so a concurrent consent
            # is either visible to the check below or waits for this edit.
            ConsentDocument.objects.select_for_update().get(pk=document.pk)
            if ConsentRecord.objects.filter(document_id=document.pk).exists():
                raise ConsentDocumentImmutable(
                    "Members have already consented to this document version; "
                    "its text and identifying fields can no longer change. "
                    "Publish a new version instead.",
                    details={"fields": changed_fields},
                )
            stale_pdf_name = document.pdf.name if document.pdf else None
            if stale_pdf_name:
                document = serializer.save(pdf=None)
            else:
                document = serializer.save()

        # Best-effort, like perform_create: ``download_pdf`` re-renders lazily
        # via ensure_pdf if this fails.
        try:
            if stale_pdf_name:
                document.pdf.storage.delete(stale_pdf_name)
            document.ensure_pdf()
        except Exception:
            logger.exception("consent.pdf.render_failed doc=%s", document.pk)

    @extend_schema(
        summary="Download the rendered PDF of this consent document version",
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get"])
    def download_pdf(self, request: Request, pk: str | None = None) -> FileResponse:
        document = self.get_object()
        # Idempotent: serves the stored PDF, rendering it once if this older row
        # predates the feature (lazy backfill).
        document.ensure_pdf()
        return FileResponse(
            document.pdf.open("rb"),
            content_type="application/pdf",
            as_attachment=True,
            filename=document.pdf_filename,
        )

    @extend_schema(
        responses={
            204: None,
            # ``ConsentDocumentInUse``.
            409: ErrorResponseSerializer,
        },
    )
    def destroy(self, request, *args, **kwargs):
        """Translate ``ProtectedError`` (raised by Django when a row
        is referenced via an on_delete=PROTECT FK) into a clean
        409 with the project's error format. The serializer's
        ``can_be_deleted`` field tells the UI not to offer the
        delete button in the first place — this catch is the
        belt-and-suspenders server-side enforcement.
        """
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError as exc:
            raise ConsentDocumentInUse(
                "This consent document has at least one member consent "
                "attached. Publish a new version instead of deleting."
            ) from exc

    @extend_schema(
        parameters=[
            catalogue_param(
                "consent_kind",
                description="Filter by ConsentKind",
                required=False,
            ),
            catalogue_param(
                "locale",
                description="Filter by locale (e.g. 'de', 'en')",
                required=False,
            ),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = ConsentDocument.objects.all()
        params = validate_query_params(
            self.request, optional=["consent_kind", "locale"]
        )
        kind = params["consent_kind"]
        locale = params["locale"]
        if kind:
            qs = qs.filter(kind=kind)
        if locale:
            qs = qs.filter(locale=locale)
        # A version that isn't in force yet is the office's draft; everyone
        # else reads what a visitor can be asked to agree to, now or earlier.
        if not has_any_role(self.request, *IsOffice.required_roles):
            qs = qs.filter(valid_from__lte=timezone.localdate())
        return qs

    @extend_schema(
        parameters=[
            catalogue_param(
                "consent_kind",
                description="ConsentKind to look up (required)",
                required=True,
            ),
            catalogue_param(
                "locale", description="Locale (default 'de')", required=False
            ),
        ],
        responses={
            200: ConsentDocumentSerializer,
            # ``ConsentDocumentNotFound`` — no active document for (kind, locale).
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"])
    def current(self, request: Request) -> Response:
        """Return the document currently in force for ``(kind, locale)``.

        This is what a registration form should call to render the
        "I agree to ..." section: the body it gets back is what the
        user sees, and the ``id`` it sends back via POST /consents/
        is what gets recorded as proof.
        """
        params = validate_query_params(
            request, required=["consent_kind"], optional=["locale"]
        )
        # ``locale`` is catalogued as a plain string — matched byte for byte,
        # and with no default, so the list action can answer across locales.
        # Exactly one document is in force here, so a padded value still names
        # the locale the caller meant and an absent one means the primary.
        locale = (params["locale"] or "").strip() or "de"
        # Raises ConsentDocumentNotFound → 404 via exception handler
        doc = ConsentService.get_current_document(
            kind=params["consent_kind"],
            locale=locale,
        )
        return Response(ConsentDocumentSerializer(doc).data)


class ConsentRecordViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    """Per-member consent event log.

    ``list`` and ``retrieve`` are scoped — a member-role user only
    ever sees their own consents. Office staff bypass the scope.
    ``create`` always records the consent against the *caller's*
    Member (no spoofing); office staff can pass an explicit
    ``member`` to record on someone else's behalf.

    The records are an append-only proof of consent: nobody edits or deletes
    one through the API, the office included. A consent ends by ``revoke``,
    which keeps the row, or by a new signature superseding it.
    """

    read_permission = IsOfficeOrMember
    write_permission = IsOfficeOrMember
    serializer_class = ConsentRecordSerializer
    http_method_names = ["get", "post", "head", "options"]

    @extend_schema(
        parameters=[
            catalogue_param(
                "member",
                description="Filter by member id. Office staff only — members are "
                "always scoped to their own consents server-side.",
                required=False,
            ),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = ConsentRecord.objects.select_related("document", "member").all()
        # Optional ?member=<id> filter (staff only — members see only
        # themselves via scope_to_member below).
        member_id = validate_query_params(self.request, optional=["member"])["member"]
        if member_id:
            qs = qs.filter(member_id=member_id)
        # Members may only see/touch their own consents; staff bypass.
        return scope_to_member(qs, self.request, path="member_id")

    @extend_schema(
        request=ConsentRecordCreateSerializer,
        responses={
            201: ConsentRecordSerializer,
            # ``ConsentTargetMemberUnresolved`` — no member could be inferred.
            400: ErrorResponseSerializer,
            # ``PrivilegeRequired`` — non-staff recording on behalf of others.
            403: ErrorResponseSerializer,
            # ``ConsentDocumentNotFound`` / ``MemberNotFound`` — collection
            # POST, no auto-404.
            404: ErrorResponseSerializer,
            # ``ConsentDocumentNotInForce`` — a superseded or future document.
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        payload = ConsentRecordCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        document = get_or_404(
            ConsentDocument,
            payload.validated_data["document_id"],
            "Consent document",
            error_cls=ConsentDocumentNotFound,
        )
        # The trail records the text the member was shown, so only a document
        # in force today; a superseded or a future one wasn't on show.
        if (
            not ConsentService.documents_in_force(document.kind)
            .filter(pk=document.pk)
            .exists()
        ):
            raise ConsentDocumentNotInForce(
                "This consent document is not in force.",
                details={"document_id": str(document.pk)},
            )

        # Determine which Member this consent is for: either the
        # caller (member-role) or an explicit ``member`` override
        # (office-only — refuse to honour for non-staff). Both the
        # ownership comparison below and the lookup read the serializer's
        # normalised value, so a padded id is judged and resolved alike.
        requested_member_id = payload.validated_data.get("member")
        target_member_id = requested_member_id or own_member_id(request)
        if target_member_id is None:
            raise ConsentTargetMemberUnresolved(
                "No target Member could be inferred from the request."
            )
        # Spoof check: a member-role caller MAY include their own
        # member id in the payload, but never anyone else's. The office
        # roles bypass this — they legitimately record consents
        # on behalf of members during paper-based onboarding.
        if (
            requested_member_id
            and str(requested_member_id) != str(own_member_id(request))
            and not has_any_role(request, *IsOffice.required_roles)
        ):
            raise PrivilegeRequired(
                "Only office staff may record consent on behalf of others."
            )

        member = get_or_404(
            Member, target_member_id, "Member", error_cls=MemberNotFound
        )

        # The address and the browser are evidence of the member's own act.
        # When the office records a consent given on paper, they would be the
        # office's; the audit log names who recorded it.
        by_the_member = str(member.pk) == str(own_member_id(request))
        record = ConsentService.record(
            member=member,
            document=document,
            ip_address=(client_ip(request) or None) if by_the_member else None,
            user_agent=request.headers.get("user-agent", "") if by_the_member else "",
        )
        return Response(
            ConsentRecordSerializer(record).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        request=ConsentRecordRevokeSerializer,
        responses={
            200: ConsentRecordSerializer,
            # ``ConsentRevokeReasonReserved``.
            400: ErrorResponseSerializer,
            # ``ConsentAlreadyRevoked``, ``ConsentNotRevocable``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def revoke(self, request: Request, pk: str | None = None) -> Response:
        """Withdraw a previously-given consent (DSGVO Art. 7(3))."""
        record = self.get_object()  # honours scope_to_member
        payload = ConsentRecordRevokeSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        updated = ConsentService.revoke(
            record,
            reason=payload.validated_data.get("reason", ""),
            revoked_by=auth_user(request),
        )
        return Response(ConsentRecordSerializer(updated).data)
