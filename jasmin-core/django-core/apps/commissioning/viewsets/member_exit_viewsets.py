from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.query_params import parse_body_bool
from apps.shared.request_utils import auth_user, body
from core.serializers import ErrorResponseSerializer

from ..models import Member
from ..scoping import enforce_privileged
from ..serializers import MemberSerializer
from ..services.member_cancellation import correct_exit_date
from ..utils.validation_utils import parse_body_date


def parse_required_effective_at(request: Request) -> date:
    """The exit date of a request body: ``effective_at`` (YYYY-MM-DD),
    required."""
    return parse_body_date(
        request,
        "effective_at",
        required_code="member.cancel.effective_at_required",
        format_code="member.cancel.effective_at_format",
    )


# Mixed into ``MemberViewSet``. A comment, not a docstring: drf-spectacular
# describes a viewset without its own docstring by the first docstring in its
# MRO.
class MemberExitMixin:
    if TYPE_CHECKING:

        def get_object(self) -> Any: ...

        def get_serializer(self, *args: Any, **kwargs: Any) -> Any: ...

        def refetch_for_response(self, instance: Any) -> Any: ...

    @extend_schema(
        description=(
            "Correct the exit date of a cancelled membership to "
            "``effective_at``. The coop shares cancelled with the membership "
            "take the new exit date, and their payback due date moves with it; "
            "shares cancelled earlier keep theirs. A move to an earlier date is "
            "REFUSED (400) while a subscription runs past it. Pass "
            "``force=true`` to end those subscriptions too, in the same "
            "transaction (future deliveries dropped, charges re-planned); "
            "deliveries up to the end of the current week stay, except in "
            "onboarding mode. If one can't be ended, nothing changes (409). A "
            "subscription that has ended doesn't start again on a later date. "
            "No email is sent."
        ),
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "effective_at": {"type": "string", "format": "date"},
                    "force": {"type": "boolean", "default": False},
                },
                "required": ["effective_at"],
            }
        },
        responses={
            200: MemberSerializer,
            # Missing or malformed date, a date before the entry date,
            # ``MemberExitBeforeTransfer``, ``MemberHasActiveSubscriptions`` /
            # ``MemberSubscriptionUnderNotice``.
            400: ErrorResponseSerializer,
            # ``MemberNotCancelled`` / ``MemberExitSharesPaidBack`` /
            # ``MemberExitSubscriptionsNotEnded``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def correct_exit_date(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may correct an exit date.")
        member: Member = self.get_object()
        correct_exit_date(
            member,
            exit_date=parse_required_effective_at(request),
            force=parse_body_bool(body(request), "force"),
            corrected_by=auth_user(request),
        )

        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )
