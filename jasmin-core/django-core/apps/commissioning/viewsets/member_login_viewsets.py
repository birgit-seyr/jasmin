from __future__ import annotations

from typing import TYPE_CHECKING, Any

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.request_utils import auth_user
from core.serializers import ErrorResponseSerializer

from ..models import Member
from ..scoping import enforce_privileged
from ..serializers import MemberSerializer
from ..services import MemberService
from ..services.onboarding_policy import assert_member_email_action_allowed


# The office's two ways to give an existing member a login: invite a new one,
# or link the one that has the member's address already. Mixed into
# ``MemberViewSet``.
#
# Deliberately a comment, not a docstring: drf-spectacular describes a viewset
# without its own docstring by the first docstring in its MRO.
class MemberLoginMixin:
    if TYPE_CHECKING:

        def get_object(self) -> Any: ...

        def get_serializer(self, *args: Any, **kwargs: Any) -> Any: ...

        def refetch_for_response(self, instance: Any) -> Any: ...

    @extend_schema(
        description=(
            "Send (or re-send) a JasminUser invitation email to this member. "
            "Creates a JasminUser in pending_invitation status linked to the "
            "member if one does not already exist. Refused while the tenant's "
            "onboarding mode is on, because no member emails are sent then: "
            "no user or invitation is created and no quota is used."
        ),
        # No body: the name and the address come from the member.
        request=None,
        responses={
            200: MemberSerializer,
            # ``MemberInvitationError``: no email, an active user, or an
            # address that already holds another member's login.
            400: ErrorResponseSerializer,
            # ``EmailActionBlockedInOnboardingMode``, or ``EmailSendingNotSetUp``
            # while the tenant has no SMTP host of its own.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def send_invitation(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may send invitations.")
        member: Member = self.get_object()
        assert_member_email_action_allowed()

        # Raises MemberInvitationError (400) when not eligible.
        MemberService().send_invitation(member, admin_user=auth_user(request))

        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        description=(
            "Link this member to the existing login that has its email address. "
            "The login keeps its password, status and other roles, the member "
            "its admission, and no email is sent. A login with a staff or "
            "customer role is linked only by an admin, after step-up (403 "
            "``auth.step_up_required`` without it); anyone else gets a 409 "
            "conflict. A rejected member is refused with a 409 until the "
            "application is re-opened."
        ),
        request=None,
        responses={
            200: MemberSerializer,
            # ``MemberHasNoEmail``.
            400: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            # ``MemberLinkConflict``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def link_login(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may link logins.")
        member: Member = self.get_object()
        MemberService().link_login(
            member, admin_user=auth_user(request), request=request
        )

        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )
