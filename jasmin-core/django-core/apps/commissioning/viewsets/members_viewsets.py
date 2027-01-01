from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import (
    Case,
    Count,
    DateField,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    Prefetch,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.http import StreamingHttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrMember,
    RolePermissionsMixin,
)
from apps.shared.pii_logging import PIIReadLoggingMixin
from apps.shared.query_params import parse_body_bool
from apps.shared.request_utils import auth_user, body
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from ..errors import (
    MemberConfirmedImmutable,
    MemberInUse,
    MemberRejectedKept,
    UserAlreadyLinked,
)
from ..models import (
    CoopShare,
    Member,
    Subscription,
)
from ..models.choices import InvitationStatus
from ..models.managers import active_on_date_q
from ..models.members import UserInvitation
from ..schemas import (
    EXPORT_DATE_RANGE_PARAMETERS,
    catalogue_param,
)
from ..scoping import enforce_privileged, is_privileged, scope_to_member
from ..serializers import (
    AdminConfirmationRequestSerializer,
    MemberCreateRequestSerializer,
    MemberCreateResponseSerializer,
    MemberEmailLogSerializer,
    MemberOnboardingSerializer,
    MemberSelfReadSerializer,
    MemberSerializer,
)
from ..services import ConsentService, MemberService
from ..services.member_email import member_email_log_filter
from ..services.onboarding_policy import (
    confirmation_datetime,
    onboarding_mode_enabled,
)
from ..utils.query_params import validate_query_params
from .base_viewsets import CanBeDeletedDestroyMixin, RefetchForResponseMixin
from .member_exit_viewsets import MemberExitMixin, parse_required_effective_at
from .member_login_viewsets import MemberLoginMixin

logger = logging.getLogger(__name__)


def _build_member_queryset(request: Request, *, filtered: bool) -> QuerySet[Member]:
    """Return the annotated Member queryset, narrowed by the list filters when
    ``filtered`` is set.

    Only the list route passes ``filtered=True``. A detail route addresses one
    member by id — and ``refetch_for_response`` re-reads the row a write just
    saved — so a list filter applied there would 404 a member who exists, or
    drop the very row a successful PATCH has to return.

    Kept outside `MemberViewSet.get_queryset` to keep the viewset thin.
    The N+1 lock note (see joins/prefetch below) is enforced by
    ``apps/payments/tests/test_query_count_locks.py``.
    """
    sent_invitations_qs = UserInvitation.objects.filter(
        status=InvitationStatus.SENT
    ).order_by("-created_at")
    queryset: QuerySet[Member] = Member.objects.select_related(
        "user", "user__linked_reseller", "admin_confirmed_by", "created_by"
    ).prefetch_related(
        Prefetch(
            "user__invitations",
            queryset=sent_invitations_qs,
            to_attr="_prefetched_sent_invitations",
        )
    )

    filters = (
        validate_query_params(
            request,
            optional=[
                "is_active",
                "is_trial",
                "only_with_subscriptions",
                "exclude_trial_members",
                "consent_withdrawn",
            ],
        )
        if filtered
        else {}
    )
    queryset = queryset.filter(
        **{
            name: filters[name]
            for name in ("is_active", "is_trial")
            if filters.get(name) is not None
        }
    )
    # One-armed, unlike the two filters above: ``?exclude_trial_members=true``
    # drops the trial members, ``=false`` (or absent) means "don't exclude".
    # Running it as a value filter would turn an explicit false into
    # ``is_trial=True`` — the exact inverse of what the name promises.
    if filters.get("exclude_trial_members"):
        queryset = queryset.filter(is_trial=False)
    if filters.get("only_with_subscriptions"):
        queryset = queryset.filter(subscriptions__isnull=False).distinct()
    consent_withdrawn = filters.get("consent_withdrawn")
    if consent_withdrawn is not None:
        queryset = queryset.filter(consent_withdrawn_at__isnull=not consent_withdrawn)

    today = timezone.localdate()
    active_count_sq = (
        Subscription.objects.filter(
            active_on_date_q(today),
            member=OuterRef("pk"),
            admin_confirmed=True,
            # Exclude cancelled subs (canonical "active" = cancelled_at IS NULL),
            # matching Member.active_subscriptions_count.
            cancelled_at__isnull=True,
        )
        .order_by()
        .values("member")
        .annotate(c=Count("*"))
        .values("c")
    )
    # Per-member sum of coop-share quantities, used by the office
    # Members table to display "X shares" on the coop-shares button +
    # paint that button red when a non-trial member has zero shares
    # (violates the GenG min-equity invariant the bounds rule
    # enforces). Subquery so we don't fan out the row count via JOIN.
    coop_shares_sq = (
        # Live equity excludes cancelled (divested) shares, matching the enforced
        # GenG invariant (CoopShareService.member_total_shares / CoopShare.clean
        # both filter cancelled_at__isnull=True). Without this the min-equity
        # warning never fires for a member who divested all their shares.
        CoopShare.objects.filter(member=OuterRef("pk"), cancelled_at__isnull=True)
        .order_by()
        .values("member")
        .annotate(total=Sum("amount_of_coop_shares"))
        .values("total")
    )
    # What those live shares are worth, each at the value it was subscribed
    # at — the tenant's share value may have changed since.
    coop_shares_value_sq = (
        CoopShare.objects.filter(member=OuterRef("pk"), cancelled_at__isnull=True)
        .order_by()
        .values("member")
        .annotate(
            total=Sum(
                F("amount_of_coop_shares") * F("value_one_coop_share"),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            )
        )
        .values("total")
    )
    # Latest date on which the member is owed cooperative equity.
    # ``CoopShare.payback_due_date`` is snapshotted per share when it's
    # cancelled, paid or not, but only a paid share is owed back, and shares
    # given away net out: their negative row carries the date of the rows they
    # came from.
    payback_due_date_sq = (
        CoopShare.objects.filter(
            member=OuterRef("pk"),
            paid_at__isnull=False,
            payback_due_date__isnull=False,
        )
        .values("payback_due_date")
        .annotate(owed=Sum("amount_of_coop_shares"))
        .filter(owed__gt=0)
        .order_by("-payback_due_date")
        .values("payback_due_date")[:1]
    )
    # The member's coop shares awaiting office confirmation; none for a rejected
    # applicant, whose shares can't be confirmed. Drives the gold "needs
    # confirmation" badge on the Members table's coop-shares button + the
    # member-detail card. Subquery so it doesn't fan out / clash with the other
    # coop-share aggregates.
    coop_shares_pending_count_sq = (
        CoopShare.objects.filter(
            member=OuterRef("pk"),
            member__admin_rejected_at__isnull=True,
            admin_confirmed=False,
            admin_rejected_at__isnull=True,
            cancelled_at__isnull=True,
        )
        .order_by()
        .values("member")
        .annotate(c=Count("*"))
        .values("c")
    )
    queryset = queryset.annotate(
        active_subscriptions_count=Coalesce(
            Subquery(active_count_sq, output_field=IntegerField()),
            Value(0),
            output_field=IntegerField(),
        ),
        coop_shares_total=Coalesce(
            Subquery(
                coop_shares_sq,
                output_field=DecimalField(max_digits=10, decimal_places=2),
            ),
            Value(Decimal("0")),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        ),
        coop_shares_value=Coalesce(
            Subquery(
                coop_shares_value_sq,
                output_field=DecimalField(max_digits=14, decimal_places=2),
            ),
            Value(Decimal("0")),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        payback_due_date=Subquery(payback_due_date_sq, output_field=DateField()),
        coop_shares_pending_count=Coalesce(
            Subquery(coop_shares_pending_count_sq, output_field=IntegerField()),
            Value(0),
            output_field=IntegerField(),
        ),
        priority=Case(
            When(
                admin_confirmed=False,
                admin_rejected_at__isnull=True,
                then=0,
            ),
            default=1,
            output_field=IntegerField(),
        ),
    ).order_by(
        "priority",
        F("member_number").asc(nulls_last=True),
        # Stable tiebreak: pending members share priority=0 + member_number NULL,
        # so without this LIMIT/OFFSET pagination could overlap/skip applicants.
        "-created_at",
        "id",
    )

    # Members may only see/update their own profile; staff bypass.
    return scope_to_member(queryset, request, path="pk")


@extend_schema_view(
    # ``get_serializer_class`` serves office/staff the full ``MemberSerializer``
    # (every model column + the office-only
    # ``admin_confirmed_by_name`` / ``created_by_name`` / ``linked_user_info`` /
    # annotated counts) and serves a member-role caller reading their OWN row the
    # narrower ``MemberSelfReadSerializer`` (a strict SUBSET: it drops ``note`` +
    # the admin confirm/reject audit trail and never declares the office method
    # fields).
    # We document the office SUPERSET here so the generated type isn't inferred;
    # member-role responses are that shape minus the dropped office-internal keys.
    retrieve=extend_schema(responses={200: MemberSerializer}),
)
class MemberViewSet(
    RefetchForResponseMixin,
    MemberExitMixin,
    MemberLoginMixin,
    PIIReadLoggingMixin,
    CanBeDeletedDestroyMixin,
    RolePermissionsMixin,
    viewsets.ModelViewSet,
):
    # Members may READ their own row (the scoped queryset confines them to it),
    # but all WRITES are office-only. Member self-edit goes through the narrow,
    # PK-less MyMemberDataView allowlist (MyMemberDataUpdateSerializer) — NOT
    # this office serializer, which exposes is_active / is_trial / etc. Leaving
    # write open to members here would let them PATCH those fields on their own
    # row (update/partial_update are not enforce_privileged-gated).
    read_permission = IsOfficeOrMember
    write_permission = IsOffice
    serializer_class = MemberSerializer
    not_deletable_error = MemberInUse
    # Opt-in pagination: callers that don't pass `?limit=` keep getting the
    # full list (unchanged response shape). Pages that need pagination pass
    # `?limit=200` (or similar) and get `{count, next, previous, results}`.
    pagination_class = OptionalLimitOffsetPagination

    def get_serializer_class(self):
        # ``read_permission = IsOfficeOrMember`` lets a member-role caller
        # GET their OWN row (the queryset is scoped to it). The office
        # ``MemberSerializer`` exposes every column + office-internal fields
        # (free-text ``note``, the admin confirm/reject audit trail,
        # ``linked_user_info``) — ``read_only_fields`` guards writes, not
        # reads. So every caller without an office role, a member who also
        # packs or gardens included, gets a narrowed self-read serializer on
        # the read actions. Writes are office-only, and anonymous / schema
        # generation falls through to the office serializer (the documented
        # response shape).
        request = self.request
        if (
            self.action in {"list", "retrieve"}
            and getattr(request, "user", None)
            and request.user.is_authenticated
            and not is_privileged(request)
        ):
            return MemberSelfReadSerializer
        # Office writes while the tenant is in onboarding mode may set the
        # historical member_number / entry_date. Writes are office-only via
        # ``write_permission``. Schema generation (``swagger_fake_view``) has no
        # tenant and keeps documenting ``MemberSerializer``.
        if (
            self.action in {"create", "update", "partial_update"}
            and not getattr(self, "swagger_fake_view", False)
            and onboarding_mode_enabled()
        ):
            return MemberOnboardingSerializer
        return MemberSerializer

    @extend_schema(
        parameters=[
            catalogue_param("is_active"),
            catalogue_param("is_trial", required=False),
            catalogue_param(
                "only_with_subscriptions",
                required=False,
                description="Only return members that have subscriptions",
            ),
            catalogue_param(
                "exclude_trial_members",
                required=False,
                description="Exclude trial members from results",
            ),
            catalogue_param(
                "consent_withdrawn",
                required=False,
                description=(
                    "true: only members who withdrew a consent the office has "
                    "not reviewed yet; false: only the others"
                ),
            ),
        ],
        # Office/staff get the full ``MemberSerializer``; a member-role caller
        # reading their own row gets the narrower ``MemberSelfReadSerializer``
        # subset (see ``get_serializer_class`` + the class-level note). The
        # documented office superset covers both. Pagination is opt-in via
        # ``?limit=`` (``OptionalLimitOffsetPagination``).
        responses={200: MemberSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        response = super().list(request, *args, **kwargs)
        # The office's list carries each member's whole record. A member gets
        # only their own row, which is no bulk read.
        if is_privileged(request):
            self._log_pii_list_response(request, response)
        return response

    def get_queryset(self) -> QuerySet[Member]:
        return _build_member_queryset(self.request, filtered=self.action == "list")

    @extend_schema(
        description=(
            "Create a Member. If the supplied email matches an existing "
            "JasminUser, the new Member is linked to that user (instead of "
            "rejecting with a uniqueness error). The behaviour depends on "
            "the user's account status:\n"
            "  * ``active``              → link, and confirm the member when "
            "its coop shares already fit the tenant's window (a trial member, "
            "or a tenant without a minimum), sending a 'you are now a member' "
            "email if ``notify_user=true``. Otherwise the member stays pending "
            "until the office confirms it. In onboarding mode the member is "
            "only linked.\n"
            "  * ``pending_invitation``  → link only; accepting an invitation "
            "sent through this member's ``send_invitation`` confirms it.\n"
            "  * ``pending_approval``, ``inactive`` → 409 conflict.\n\n"
            "A user with a staff or customer role is linked only by an admin, "
            "after step-up (403 ``auth.step_up_required`` without it); anyone "
            "else gets a 409 conflict.\n\n"
            "An address whose login belongs to another member saves the member "
            "without a login (``email_has_login_of_other_member``).\n"
        ),
        request=MemberCreateRequestSerializer,
        responses={
            201: MemberCreateResponseSerializer,
            403: ErrorResponseSerializer,
            # ``MemberLinkConflict`` — see the status table above.
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        enforce_privileged(request, "Only office staff may create members.")

        raw_email = body(request).get("email")
        # A non-string email is a hand-crafted body. It can't match a user, so
        # skip the lookup and let the serializer's ``EmailField`` refuse it a
        # few lines below; ``.strip()`` on it would answer with a 500 instead.
        # Blanking it rather than raising here also keeps the refusal identical
        # whether or not an account with that address exists.
        email: str = raw_email.strip().lower() if isinstance(raw_email, str) else ""
        notify_user = parse_body_bool(body(request), "notify_user")

        service = MemberService()
        existing_user = service.find_existing_user_for_email(email)
        login_of_other_member = False
        if existing_user is not None:
            try:
                # Raises MemberLinkConflict (409) when blocked.
                service.assert_user_can_be_linked(existing_user, request=request)
            except UserAlreadyLinked:
                # Two members may share an inbox, but only one of them can hold
                # its login: this one is saved without.
                existing_user = None
                login_of_other_member = True

        # Strip the optional flag before serializer validation.
        data = {k: v for k, v in body(request).items() if k != "notify_user"}
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)

        from apps.shared.tenants.models import RateLimitedAction
        from apps.shared.tenants.rate_limits import enforce_action_quota

        # Volume cap on member creation — an uncapped loop pollutes the
        # legally-relevant Genossenschaft member register. Atomic with the save
        # so only a successful create counts; the cap is platform-owned (public
        # Tenant), so a compromised office account can't raise it. The link to
        # an existing login is in the same transaction: a link that fails
        # leaves no member behind for a retry to duplicate.
        with transaction.atomic():
            enforce_action_quota(RateLimitedAction.MEMBER_CREATION, actor=request.user)
            # ``created_by`` is read-only on the serializer — stamp it here.
            member: Member = serializer.save(created_by=auth_user(request))
            if existing_user is not None:
                service.link_to_user(
                    member,
                    existing_user,
                    admin_user=auth_user(request),
                    notify_user=notify_user,
                    # Onboarding mode only links: the office confirms the member
                    # later with its historical date, as the CSV import does.
                    confirm_active_user=not onboarding_mode_enabled(),
                )

        headers = self.get_success_headers(serializer.data)
        out = self.refetch_for_response(member)
        return Response(
            {
                **self.get_serializer(out).data,
                "email_has_login_of_other_member": login_of_other_member,
            },
            status=status.HTTP_201_CREATED,
            headers=headers,
        )

    @extend_schema(responses={204: None, 409: ErrorResponseSerializer})
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        enforce_privileged(request, "Only office staff may delete members.")
        return super().destroy(request, *args, **kwargs)

    def refuse_if_not_deletable(self, instance: Member) -> None:
        # Only a pending applicant may go; the reviewed ones answer with their
        # own codes before the general in-use check.
        if instance.admin_confirmed:
            raise MemberConfirmedImmutable(
                "Confirmed members cannot be deleted. Use the `cancel` action "
                "instead (it stamps cancelled_at and preserves the record)."
            )
        if instance.admin_rejected_at:
            raise MemberRejectedKept(
                "Rejected applicants are kept and cannot be deleted."
            )
        super().refuse_if_not_deletable(instance)

    @extend_schema(
        description=(
            "Confirm a pending member. The body is optional. While the tenant's "
            "onboarding mode is on, ``confirmed_at`` (YYYY-MM-DD, not in the "
            "future) dates the confirmation, the entry date and the "
            "confirmation of the member's pending coop shares; no email is "
            "sent; and a member who has already left can be confirmed on a day "
            "up to their exit date, after which their open coop shares are "
            "cancelled with that exit date. Sending ``confirmed_at`` while the "
            "mode is off is refused (400)."
        ),
        request=AdminConfirmationRequestSerializer,
        responses={
            200: MemberSerializer,
            # ``ConfirmationDate*`` errors.
            400: ErrorResponseSerializer,
            # ``MemberAlreadyConfirmed`` / ``MemberAlreadyRejected`` / ``MemberAlreadyCancelled``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may confirm members.")
        member: Member = self.get_object()
        confirmation = AdminConfirmationRequestSerializer(data=request.data)
        confirmation.is_valid(raise_exception=True)
        onboarding = onboarding_mode_enabled()
        confirmed_at = confirmation_datetime(
            confirmation.validated_data.get("confirmed_at"), onboarding=onboarding
        )

        with transaction.atomic():
            # Re-fetch under a row lock: two concurrent confirms would both
            # read ``admin_confirmed=False`` on the unlocked instance and run
            # the admission side-effects (member number, entry date, email)
            # twice. The second request blocks here, then the service's
            # already-confirmed check raises the 409.
            member = Member.objects.select_for_update().get(pk=member.pk)

            # Raises MemberAlreadyConfirmed / MemberAlreadyRejected (409) when not pending.
            MemberService().confirm_and_notify(
                member,
                admin_user=auth_user(request),
                confirmed_at=confirmed_at,
                notify=not onboarding,
                allow_cancelled=onboarding,
            )

        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        description="Reject a pending member with an optional reason.",
        # Mirrors SubscriptionViewSet.reject's inline request schema.
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                },
            }
        },
        responses={
            200: MemberSerializer,
            # ``MemberAlreadyConfirmed``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may reject members.")
        member: Member = self.get_object()
        reason: str | None = body(request).get("reason")

        MemberService().reject_and_notify(
            member, admin_user=auth_user(request), reason=reason
        )

        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        description=(
            "Re-open a rejected member's application: the rejection and its "
            "reason are cleared, so the member is pending again and is confirmed "
            "the normal way. The subscriptions the rejection rejected and the "
            "login it deactivated stay as they are. No email is sent."
        ),
        request=None,
        responses={
            200: MemberSerializer,
            # ``MemberNotRejected``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def reopen(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may re-open applications.")
        member = MemberService.reopen_application(self.get_object())
        updated_member = self.refetch_for_response(member)
        return Response(
            self.get_serializer(updated_member).data, status=status.HTTP_200_OK
        )

    @extend_schema(
        description=(
            "Office-cancel a membership effective on the given date "
            "(``effective_at``, YYYY-MM-DD; the legal GenG exit date). Cascades "
            "to the member's coop shares (cancelled + payback_due_date "
            "snapshotted = effective + retention). By default the cancellation "
            "is REFUSED (409) while the member still holds active subscriptions "
            "— end those first. Pass ``force=true`` to cancel anyway: the active "
            "subscriptions are then ended in the same transaction (term "
            "truncated, future deliveries dropped, charges re-planned). The "
            "response lists any subscription that could NOT be ended (it keeps a "
            "live mandate and needs manual attention)."
        ),
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "effective_at": {"type": "string", "format": "date"},
                    "reason": {"type": "string"},
                    "force": {"type": "boolean", "default": False},
                },
                "required": ["effective_at"],
            }
        },
        responses={
            200: inline_serializer(
                name="MemberCancelResult",
                fields={
                    "member": MemberSerializer(),
                    "subscriptions_not_ended": drf_serializers.ListField(
                        child=drf_serializers.CharField(),
                        help_text=(
                            "Subscription IDs the force-cancel could not end — "
                            "these still hold an active mandate."
                        ),
                    ),
                },
            ),
            400: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        from ..errors import MemberAlreadyCancelled
        from ..services.member_cancellation import cancel_member_with_coop_shares

        enforce_privileged(request, "Only office staff may cancel members.")
        member: Member = self.get_object()
        if member.cancelled_at is not None:
            raise MemberAlreadyCancelled("This membership is already cancelled.")

        effective = parse_required_effective_at(request)
        # Default: refuse if active subscriptions remain (the service raises
        # MemberHasActiveSubscriptions → 409). ``force`` bypasses the restraint
        # and ends the subscriptions as part of the cascade.
        # Strictly parsed (a JSON boolean, or true/false, 1/0, yes/no,
        # on/off): a bare ``bool()`` cast reads the string "false" as True and
        # would force-end every active subscription the caller wanted kept.
        force = parse_body_bool(body(request), "force")
        cancellation = cancel_member_with_coop_shares(
            member,
            cancelled_effective_at=effective,
            cancelled_by=request.user,
            reason=body(request).get("reason"),
            force=force,
        )

        updated_member = self.refetch_for_response(member)
        return Response(
            {
                "member": self.get_serializer(updated_member).data,
                "subscriptions_not_ended": cancellation.subscriptions_not_ended,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        description=(
            "Office only. Marks the review of the member's withdrawn consent "
            "as done: clears ``consent_withdrawn_at``. The withdrawal itself "
            "stays on its consent record."
        ),
        request=None,
        responses={200: MemberSerializer},
    )
    @action(detail=True, methods=["post"])
    def mark_consent_reviewed(
        self, request: Request, pk: str | None = None
    ) -> Response:
        enforce_privileged(
            request, "Only office staff may mark a consent review as done."
        )
        member: Member = self.get_object()
        ConsentService.mark_withdrawal_reviewed(member)
        updated_member = self.refetch_for_response(member)
        return Response(self.get_serializer(updated_member).data)

    @extend_schema(
        description=(
            "GenG §30 member register (Mitgliederliste) as CSV for a date "
            "range — every member who was a member at any point in the window, "
            "with their Eintritt/Austritt dates and the cooperative shares + "
            "paid-in capital held as of the window end."
        ),
        parameters=EXPORT_DATE_RANGE_PARAMETERS,
        responses={
            (200, "text/csv"): OpenApiTypes.BINARY,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"], url_path="export_csv")
    def export_csv(self, request: Request) -> StreamingHttpResponse:
        # Office-only: a custom @action falls under ``write_permission``
        # (IsOffice) via RolePermissionsMixin, so a member-role caller cannot
        # pull the whole register even though list/retrieve allow members.
        from ..services.member_register_export import (
            build_member_register_csv_response,
        )

        params = validate_query_params(request, required=["date_from", "date_to"])
        response = build_member_register_csv_response(
            date_from=params["date_from"], date_to=params["date_to"]
        )
        self._log_pii_list_read(request, "export(register)")
        return response

    @extend_schema(
        description=(
            "The EmailLog rows of this member: those logged for the member "
            "or its login, and those sent to the member's or the login's "
            "address in any spelling, leaving out rows logged for another "
            "member or login. Projected to the audit-relevant columns "
            "(purpose, subject, status, sent_at, delivered_at) for the "
            "office's 'Sent emails' modal."
        ),
        responses={200: MemberEmailLogSerializer(many=True)},
    )
    @action(detail=True, methods=["get"])
    def emails(self, request: Request, pk: str | None = None) -> Response:
        enforce_privileged(request, "Only office staff may view sent emails.")
        member: Member = self.get_object()
        from apps.notifications.models import EmailLog

        rows = (
            EmailLog.objects.filter(member_email_log_filter(member))
            .order_by("-created_at")
            .values(
                "id",
                "purpose",
                "subject",
                "template",
                "status",
                "sent_at",
                "delivered_at",
                "created_at",
            )
        )
        return Response(
            MemberEmailLogSerializer(list(rows), many=True).data,
            status=status.HTTP_200_OK,
        )
