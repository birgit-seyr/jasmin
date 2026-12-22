from __future__ import annotations

from typing import Any

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, RolePermissionsMixin
from apps.shared.request_utils import auth_user
from core.serializers import ErrorResponseSerializer

from ..errors import CoopShareConfirmedImmutable, CoopShareNotFromTransfer
from ..models import CoopShare, Member
from ..schemas import catalogue_param
from ..serializers import (
    AdminConfirmationRequestSerializer,
    CoopShareOnboardingSerializer,
    CoopShareSerializer,
    CoopShareTransferRequestSerializer,
    CoopShareTransferReversalSerializer,
    CoopShareTransferSerializer,
)
from ..services import MemberService
from ..services.coop_share_emails import (
    send_coop_shares_confirmed_email,
    send_coop_shares_repaid_email,
)
from ..services.onboarding_policy import confirmation_datetime, onboarding_mode_enabled
from ..utils.query_params import validate_query_params


@extend_schema_view(
    retrieve=extend_schema(responses={200: CoopShareSerializer}),
    create=extend_schema(responses={201: CoopShareSerializer}),
    update=extend_schema(responses={200: CoopShareSerializer}),
    partial_update=extend_schema(responses={200: CoopShareSerializer}),
    destroy=extend_schema(responses={204: None}),
)
class CoopShareViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsOffice
    write_permission = IsOffice
    serializer_class = CoopShareSerializer

    def get_serializer_class(self):
        # Office writes while the tenant is in onboarding mode may set the
        # historical ``paid_at``. Writes are office-only via
        # ``write_permission``. Schema generation (``swagger_fake_view``) has no
        # tenant and keeps documenting ``CoopShareSerializer``.
        if (
            self.action in {"create", "update", "partial_update"}
            and not getattr(self, "swagger_fake_view", False)
            and onboarding_mode_enabled()
        ):
            return CoopShareOnboardingSerializer
        return CoopShareSerializer

    @extend_schema(
        parameters=[
            # Both are optional filters — see ``get_queryset`` below, which
            # only narrows when they are present: the per-member CoopSharesModal
            # sends ``member`` and omits ``year`` to ask for all of its years,
            # while a bare call is the tenant-wide office list.
            catalogue_param("member", required=False),
            catalogue_param("year", required=False),
        ],
        responses={200: CoopShareSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[CoopShare]:
        # ``admin_confirmed_by`` is read by the serializer's
        # ``admin_confirmed_by_name`` (source=admin_confirmed_by.username) — keep
        # it select_related to avoid an N+1 across the rows.
        queryset = CoopShare.objects.all().select_related(
            "member", "admin_confirmed_by"
        )

        # List-only: a detail route reaches one share by id, where the office
        # page's member/year filters would 404 a share that exists.
        if self.action == "list":
            params = validate_query_params(self.request, optional=["member", "year"])
            if params["member"]:
                queryset = queryset.filter(member=params["member"])
            if params["year"]:
                queryset = queryset.filter(due_date__year=params["year"])

        return queryset.order_by("-paid_at")

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance: CoopShare = self.get_object()
        if instance.admin_confirmed:
            raise CoopShareConfirmedImmutable(
                "Confirmed coop shares cannot be deleted (statutory GenG "
                "retention). Cancel the share (or the member) instead."
            )
        return super().destroy(request, *args, **kwargs)

    @staticmethod
    def _emails_further_shares(member: Member, *, onboarding: bool) -> bool:
        """Whether confirming a share of this member gets an email of its own,
        asked before the confirm: an applicant gets the admission email and a
        trial member the conversion email in the same step."""
        return not onboarding and member.admin_confirmed and not member.is_trial

    def perform_create(self, serializer: Any) -> None:
        # Office-created shares are confirmed by definition — the office IS the
        # authority. (Member self-service shares are created via
        # MyCoopShareSubscribeView and stay admin_confirmed=False until an
        # office user confirms them through the ``confirm`` action below.)
        # Create + auto-confirm are ONE unit: confirm runs the trial-conversion
        # bounds check, so an out-of-range share must roll back the insert too.
        from django.db import transaction

        from core.db_locks import acquire_advisory_xact_lock

        with transaction.atomic():
            # Serialise concurrent creates PER MEMBER: the min/max bounds check
            # in ``CoopShare.clean()`` is check-then-act (read the member's
            # total, compare, insert), so two parallel creates could both pass
            # against the same stale total and overshoot the GenG max window.
            # The advisory lock makes the second writer wait until the first
            # commits, so its clean() sees the fresh total (mirrors
            # ``Member._generate_member_number``).
            member = serializer.validated_data["member"]
            acquire_advisory_xact_lock(f"coop_share_bounds:{member.pk}")
            # In onboarding mode the office enters shares a member already
            # holds, so neither the shares nor a trial member's conversion
            # sends an email.
            onboarding = onboarding_mode_enabled()
            emails_shares = self._emails_further_shares(member, onboarding=onboarding)
            instance = serializer.save()
            instance.confirm(self.request.user, notify=not onboarding)
            if emails_shares:
                send_coop_shares_confirmed_email(instance)

    def perform_update(self, serializer: Any) -> None:
        from django.db import transaction

        from core.db_locks import acquire_advisory_xact_lock

        from ..services.coop_share_service import CoopShareService

        stale_instance: CoopShare = serializer.instance
        # The same per-member lock as ``perform_create``: ``CoopShare.clean()``
        # re-reads the member's total for the GenG min/max check, so two
        # concurrent updates (or an update racing a create) could both pass
        # against the same stale total. A reassignment also re-validates the
        # LOSING member, so both members are locked — in sorted order, so two
        # opposite reassignments can't deadlock.
        member_ids = {str(stale_instance.member_id)}
        new_member = serializer.validated_data.get("member")
        if new_member is not None:
            member_ids.add(str(new_member.pk))
        with transaction.atomic():
            for member_id in sorted(member_ids):
                acquire_advisory_xact_lock(f"coop_share_bounds:{member_id}")
            # Re-read the row under a row lock (``confirm`` locks it too). A
            # confirmation that committed after ``get_object`` must still lock
            # the committed terms, and saving the stale instance would write its
            # ``admin_confirmed=False`` back over that confirmation.
            current = CoopShare.objects.select_for_update().get(pk=stale_instance.pk)
            CoopShareService.apply_confirmed_share_edit_lock(
                current, serializer.validated_data
            )
            serializer.instance = current
            was_paid_back = current.paid_back_date is not None
            coop_share = serializer.save()
            if coop_share.paid_back_date is not None and not was_paid_back:
                send_coop_shares_repaid_email(coop_share)

    @extend_schema(
        description=(
            "Office-confirm a pending coop share. The body is optional. While "
            "the tenant's onboarding mode is on, ``confirmed_at`` (YYYY-MM-DD, "
            "not in the future) dates the confirmation; no email is sent; and a "
            "share of a member who has already left can be confirmed on a day "
            "up to the exit date, after which it is cancelled with that exit "
            "date. In onboarding mode only a pending share can be confirmed, "
            "and a departed member's share is refused when the member can't be "
            "admitted (coop shares out of range). Sending ``confirmed_at`` "
            "while the mode is off is refused (400)."
        ),
        request=AdminConfirmationRequestSerializer,
        responses={
            200: CoopShareSerializer,
            # ``ConfirmationDate*`` errors / ``MemberCoopSharesOutOfRange``.
            400: ErrorResponseSerializer,
            # ``MemberAlreadyCancelled`` / ``MemberAlreadyRejected`` / ``CoopShareNotPending``.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="confirm")
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        """Office-confirm a pending (e.g. member-self-subscribed) coop share.

        Vice-versa cascade: if the share belongs to a not-yet-admitted member,
        confirming the share admits the member too (initial admission from the
        equity side), which confirms the member's other pending shares and sends
        the admission email. Best-effort: a member not yet eligible (e.g. below
        the min-shares window) stays pending and the share is still confirmed.
        The confirm is refused for a rejected member (409 ``MemberAlreadyRejected``);
        re-opening the application or a new invitation re-admits them. Members
        admitted earlier skip this.

        In onboarding mode the confirmation date, the email suppression and the
        departed-member admission reach the share and the member cascade alike.
        Once a departed member is admitted, their open shares (this one
        included) are cancelled with the member's exit date. Onboarding mode
        refuses a share that is not pending, so a manual date never re-stamps an
        existing confirmation, and it refuses a departed member's share when the
        member can't be admitted: that share could never be cancelled with the
        exit date and would stay open on a closed membership."""
        from django.db import transaction

        from ..errors import (
            CoopShareNotPending,
            MemberAlreadyConfirmed,
            MemberCoopSharesOutOfRange,
        )
        from ..services.member_cancellation import (
            cancel_coop_shares_of_departed_member,
        )

        coop_share = self.get_object()
        confirmation = AdminConfirmationRequestSerializer(data=request.data)
        confirmation.is_valid(raise_exception=True)
        onboarding = onboarding_mode_enabled()
        confirmed_at = confirmation_datetime(
            confirmation.validated_data.get("confirmed_at"), onboarding=onboarding
        )

        with transaction.atomic():
            # Re-fetch under a row lock: two concurrent confirms would both
            # see the pre-confirm state on the unlocked instance and run the
            # confirm side-effects (trial conversion, member admission
            # cascade + email) twice. The second request blocks here and then
            # operates on the already-confirmed row.
            coop_share = CoopShare.objects.select_for_update().get(pk=coop_share.pk)
            if onboarding and (
                coop_share.admin_confirmed or coop_share.cancelled_at is not None
            ):
                raise CoopShareNotPending()
            emails_shares = (
                not coop_share.admin_confirmed
                and self._emails_further_shares(
                    coop_share.member, onboarding=onboarding
                )
            )
            coop_share.confirm(
                request.user,
                confirmed_at=confirmed_at,
                notify=not onboarding,
                allow_cancelled=onboarding,
            )
            if emails_shares:
                send_coop_shares_confirmed_email(coop_share)

            member = coop_share.member
            member_admitted = member.admin_confirmed
            if not member_admitted:
                # Lock the member row too — the admission cascade's
                # ``admin_confirmed`` check must not race a concurrent
                # member-confirm (or a sibling share's cascade).
                member = Member.objects.select_for_update().get(pk=member.pk)
                member_admitted = member.admin_confirmed
                if not member_admitted:
                    try:
                        MemberService().confirm_and_notify(
                            member,
                            admin_user=auth_user(request),
                            request=request,
                            confirmed_at=confirmed_at,
                            notify=not onboarding,
                            allow_cancelled=onboarding,
                        )
                        member_admitted = True
                    except MemberAlreadyConfirmed:
                        pass
                    except MemberCoopSharesOutOfRange:
                        # A departed member's share is only cancelled with the
                        # exit date once the member is admitted. Roll the share
                        # confirm back rather than leave it confirmed and open.
                        if onboarding and member.cancelled_at is not None:
                            raise

            # Only reachable in onboarding mode: ``confirm`` refuses a departed
            # member's share otherwise.
            if member_admitted and member.cancelled_at is not None:
                cancel_coop_shares_of_departed_member(member)
                coop_share.refresh_from_db()

        return Response(self.get_serializer(coop_share).data)

    @extend_schema(
        request=CoopShareTransferRequestSerializer,
        responses={
            201: CoopShareTransferSerializer,
            400: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"], url_path="transfer")
    def transfer(self, request: Request) -> Response:
        """Transfer confirmed, paid coop shares from one member to another (GenG §76).

        Existing coop share rows stay unchanged: the giving member gets a negative
        row and the receiving member a positive row per share value, both
        confirmed and paid on the transfer date. The min/max window is checked on
        the final state of both members: a giving member left above 0 but below
        the minimum is refused (``member.coop_shares_out_of_range``). A giving
        member left without confirmed shares has those rows closed without a
        payback date and is cancelled effective on the transfer date, which the
        request has to confirm with ``confirm_member_cancellation``. Transfers
        are recorded in date order: one dated before another transfer of either
        member is refused (``coop_share_transfer.before_another``)."""
        from ..services.coop_share_service import CoopShareService

        serializer = CoopShareTransferRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = CoopShareService.transfer(
            from_member=data["from_member"],
            to_member=data["to_member"],
            amount=data["amount_of_coop_shares"],
            transfer_date=data["transfer_date"],
            note=data.get("note") or None,
            from_member_note=data.get("from_member_note") or None,
            to_member_note=data.get("to_member_note") or None,
            confirm_member_cancellation=data["confirm_member_cancellation"],
            actor=auth_user(request),
        )
        response_serializer = CoopShareTransferSerializer(
            result.transfer,
            context={"from_member_cancelled": result.from_member_cancelled},
        )
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=None,
        responses={
            200: CoopShareTransferReversalSerializer,
            400: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="reverse_transfer")
    def reverse_transfer(self, request: Request, pk: str | None = None) -> Response:
        """Undo the coop share transfer that created this row, when it was
        recorded by mistake: both members' rows from it are deleted, the rows it
        settled are reopened and, when it ended the giving member's membership,
        that membership too. Refused while a later transfer of either member
        builds on it (``coop_share_transfer.reversal_blocked``), when a member
        has left since (``coop_share_transfer.reversal_after_exit``), and when
        the result leaves a member outside the share window."""
        from ..services.coop_share_service import CoopShareService

        coop_share: CoopShare = self.get_object()
        if coop_share.transfer is None:
            raise CoopShareNotFromTransfer()
        result = CoopShareService.reverse_transfer(coop_share.transfer)
        return Response(
            CoopShareTransferReversalSerializer(
                {
                    "transfer": result.transfer_id,
                    "from_member": result.from_member_id,
                    "to_member": result.to_member_id,
                    "from_member_reinstated": result.from_member_reinstated,
                }
            ).data
        )
