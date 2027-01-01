from __future__ import annotations

from django.db import transaction
from django.db.models import (
    Case,
    Func,
    IntegerField,
    OuterRef,
    Subquery,
    Sum,
    When,
)
from django.db.models.functions import Coalesce, TruncMonth
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrMember,
    RolePermissionsMixin,
)
from apps.authz.scoping import enforce_owner, is_privileged, scope_by_user_attr
from apps.shared.money import round_money
from apps.shared.openapi_params import catalogue_parameter
from apps.shared.pii_logging import PIIReadLoggingMixin
from apps.shared.query_params import YEAR_PARAM, ParamSpec, validate_query_params
from apps.shared.request_utils import auth_user
from core.errors import InvalidQueryParam
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from .constants import OPEN_CHARGE_STATUSES, ChargeStatus, PaymentMethodOptions
from .emails import send_sepa_mandate_email, usable_mandate
from .models import BillingProfile, BillingRun, ChargeSchedule
from .serializers import (
    BillingProfileMemberSerializer,
    BillingProfileSerializer,
    BillingRunSerializer,
    ChargeScheduleMonthlyIncomeSerializer,
    ChargeScheduleSerializer,
    CreateBillingRunSerializer,
    ReplaceMandateSerializer,
    SepaMandateStatusSerializer,
)
from .services import BillingProfileService, BillingRunService, ChargeScheduleService

# The typed query params the payments read endpoints accept (validated via
# the shared catalogue machinery; a bad or out-of-range value 400s).
PARAM_CATALOGUE: dict[str, ParamSpec] = {
    "year": YEAR_PARAM,
    "month": ParamSpec("int", min_value=1, max_value=12),
    "date_from": ParamSpec("date"),
    "date_to": ParamSpec("date"),
    # Filter-only params: declared so the OpenAPI schema derives from this
    # catalogue too, rather than being re-typed inline at each endpoint.
    "member": ParamSpec("str"),
    "status": ParamSpec("choice", choices=tuple(ChargeStatus.values)),
}


def catalogue_param(name, *, description=None, required=False, **overrides):
    """Build an OpenApiParameter from PARAM_CATALOGUE[name], the payments
    binding of the generic helper in :mod:`apps.shared.openapi_params`.
    ``overrides`` win."""
    return catalogue_parameter(
        name,
        PARAM_CATALOGUE,
        description=description,
        required=required,
        **overrides,
    )


# "Billed" income = every charge that represents owed revenue not written off:
# the open ones (PLANNED / ISSUED / PARTIAL) plus the collected ones (PAID).
# WAIVED (forgiven) and FAILED (returned by the bank) are excluded.
BILLED_INCOME_STATUSES = (*OPEN_CHARGE_STATUSES, ChargeStatus.PAID)


@extend_schema_view(
    list=extend_schema(
        tags=["Payments — Billing profiles"],
        summary="List billing profiles",
        description=(
            "Members see only their own billing profile. Office, admin and "
            "management see every member's profile; bank identifiers are "
            "returned masked (``iban_masked`` / ``account_holder_masked``) — "
            "the decrypted values are write-only and never echoed."
        ),
        parameters=[
            catalogue_param(
                "member",
                required=False,
                description=(
                    "Filter by member id. Office, admin and management may "
                    "filter to any member; any other caller is limited to "
                    "their own linked member, and a foreign id is refused."
                ),
            ),
        ],
    ),
    retrieve=extend_schema(
        tags=["Payments — Billing profiles"],
        summary="Retrieve a single billing profile",
    ),
    create=extend_schema(
        tags=["Payments — Billing profiles"],
        summary="Create a billing profile (Office only)",
    ),
    update=extend_schema(
        tags=["Payments — Billing profiles"],
        summary="Replace a billing profile (Office only)",
        # A write to a USED mandate is refused with a stable code
        # (``billing_profile.iban_locked`` /
        # ``billing_profile.mandate_reference_locked``), so the client can send
        # the operator to the replace-mandate flow instead of showing a generic
        # failure. Undocumented, the generated client advertises no 400 here.
        responses={
            200: BillingProfileSerializer,
            400: ErrorResponseSerializer,
        },
    ),
    partial_update=extend_schema(
        tags=["Payments — Billing profiles"],
        summary="Patch a billing profile (Office only)",
        responses={
            200: BillingProfileSerializer,
            400: ErrorResponseSerializer,
        },
    ),
)
class BillingProfileViewSet(
    PIIReadLoggingMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    """Members read their own profile; office, admin and management read every
    profile. Writes here are office-only: a member signs their own mandate
    through ``MySepaMandateView``.

    Edits that touch any of the SEPA-mandate fields require step-up
    auth, because rewriting IBAN / mandate-reference could redirect a
    member's direct-debit money to an attacker-controlled account.
    ``is_active`` is included too: toggling it has direct payment
    consequences — it gates ``create_run`` eligibility and re-enables /
    disables collection on the mandate — so flipping it must not be a
    silent, un-stepped-up PATCH. Only ``notes`` PATCHes without prompting.
    """

    read_permission = IsOfficeOrMember
    write_permission = IsOffice
    serializer_class = BillingProfileSerializer
    # No DELETE: it would take the mandate with its signature and first-use date,
    # which the edits protect. A mandate no longer used is set inactive.
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    _SEPA_SENSITIVE_FIELDS = (
        "iban",
        "account_holder",
        "sepa_mandate_reference",
        "sepa_mandate_signed_at",
        # Activating / deactivating a mandate is payment-relevant
        # (eligibility + collection), so it requires step-up like the mandate
        # fields — not a benign toggle.
        "is_active",
        # Switching ``payment_method`` INTO SEPA_DIRECT_DEBIT re-arms direct-debit
        # collection — and, on a profile that was moved OFF SEPA while keeping its
        # mandate columns (e.g. an Art. 7(3) consent revoke that only flips the
        # method), silently resurrects a usable mandate (``is_sepa_ready`` -> True,
        # next run debits the member). That is exactly the payment-relevant toggle
        # ``is_active`` is gated for, so gate it too. ``requires_step_up_for_fields``
        # only fires on an actual value change, so unrelated PATCHes are untouched.
        "payment_method",
    )

    # Fields that are sensitive only when TOGGLED on an EXISTING mandate — on
    # create there is no mandate to hijack and both are always present in the
    # payload (model defaults), so gating every create on step-up would be
    # friction without benefit. (A SEPA create still steps up via ``iban`` etc.)
    _CREATE_EXEMPT_STEP_UP_FIELDS = ("is_active", "payment_method")

    def get_permissions(self):
        from apps.accounts.permissions import (
            RequiresStepUp,
            requires_step_up_for_fields,
        )

        perms = super().get_permissions()
        if self.action == "replace_mandate":
            # Unconditional rather than field-conditional: the action always
            # writes an IBAN and mints a new mandate reference, so there is no
            # benign payload shape to let through.
            perms.append(RequiresStepUp())
        elif self.action in {"create", "update", "partial_update"}:
            fields: tuple[str, ...] = self._SEPA_SENSITIVE_FIELDS
            if self.action == "create":
                fields = tuple(
                    f for f in fields if f not in self._CREATE_EXEMPT_STEP_UP_FIELDS
                )
            perms.append(requires_step_up_for_fields(*fields)())
        return perms

    def get_serializer_class(self):
        # ``read_permission = IsOfficeOrMember`` lets a member GET their OWN
        # profile (queryset scoped to it). The office serializer exposes the
        # internal ``notes`` field — ``read_only_fields`` guards writes, not
        # reads — so serve every caller the queryset scopes to their own profile
        # the narrowed serializer on the read actions: a member, also one who
        # holds a crew role beside it. The roles that read every profile keep
        # the full serializer; writes are office-only; anonymous /
        # schema-generation fall through to the office shape.
        request = self.request
        if (
            self.action in {"list", "retrieve"}
            and request.user.is_authenticated
            and not is_privileged(request)
        ):
            return BillingProfileMemberSerializer
        return BillingProfileSerializer

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        # The billing-profile list carries a masked bank identifier for every
        # member (country code + last 4, holder initials); the decrypted values
        # are write-only and never echoed. A bulk read of that still needs an
        # Art. 5(2) accountability trail, like the member and reseller lists,
        # so log it explicitly here (the mixin only auto-logs the detail
        # retrieve()).
        if status.is_success(response.status_code):
            member = validate_query_params(
                request, PARAM_CATALOGUE, optional=["member"]
            )["member"]
            self._log_pii_list_read(
                request, f"list(member={member})" if member else "list(all)"
            )
        return response

    def get_queryset(self):
        qs = BillingProfile.objects.select_related("member").all()
        qs = scope_by_user_attr(
            qs, self.request, user_attr="member_profile", path="member"
        )
        # Privileged roles can narrow to one member. Lets callers that only need one
        # member's mandate fetch + decrypt a single row instead of the whole
        # tenant, and keeps the PII-read audit line scoped (``list(member=...)``).
        member_id = validate_query_params(
            self.request, PARAM_CATALOGUE, optional=["member"]
        )["member"]
        if member_id:
            # A non-privileged caller may narrow only to their OWN profile; a
            # foreign ``?member=`` is a 403, not a silent empty set — the same
            # contract the charge-schedule list enforces. Privileged roles
            # (office/admin/management) bypass, and ``scope_by_user_attr`` above
            # stays the defense-in-depth backstop.
            enforce_owner(self.request, member_id, user_attr="member_profile")
            qs = qs.filter(member_id=member_id)
        if self.action in {"update", "partial_update"}:
            # Read under the row lock the export and the member's own signing
            # take; see ``update``.
            qs = qs.select_for_update(of=("self",))
        return qs

    def update(self, request, *args, **kwargs):
        # The serializer saves every column of the instance it is handed. Read
        # unlocked, an edit made while an export runs would write the row back
        # as it was before the export stamped ``sepa_mandate_first_use_at`` —
        # the stamp that locks a used mandate's IBAN and reference, here and in
        # self-service. ``partial_update`` comes through here too.
        with transaction.atomic():
            return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        send_sepa_mandate_email(serializer.save())

    def perform_update(self, serializer):
        # Read before the save, which writes into the same instance.
        mandate_before = usable_mandate(serializer.instance)
        profile = serializer.save()
        if usable_mandate(profile) != mandate_before:
            send_sepa_mandate_email(profile)

    @extend_schema(
        summary="Per-member SEPA mandate status (no bank identifiers)",
        description=(
            "Lightweight mandate-status list for overview tables (e.g. the Subscriptions "
            "SEPA column): whether each member has an active, usable SEPA "
            "mandate (``has_active_sepa_mandate`` mirrors ``is_sepa_ready``) "
            "plus the mandate reference and the signed / paper-received dates. "
            "Excludes IBAN / account holder, so a bulk read neither decrypts "
            "nor exposes bank PII, so it emits no bank-identifier audit line. "
            "Office-only (mapped to ``write_permission`` — it is "
            "not one of the member-readable ``_READ_ACTIONS``)."
        ),
        responses={200: SepaMandateStatusSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="mandate_status")
    def mandate_status(self, request, *args, **kwargs):
        """Return each member's SEPA mandate status, without bank identifiers."""
        # No ``?member`` scoping: office-only + no PII, so the whole-tenant list
        # is the intended payload. ``member_id`` is a local column (no join), so
        # only the name ordering touches the member table — no N+1.
        profiles = BillingProfile.objects.order_by(
            "member__last_name", "member__first_name"
        )
        data = SepaMandateStatusSerializer(profiles, many=True).data
        return Response(data)

    @extend_schema(
        tags=["Payments — Billing profiles"],
        summary="Replace the SEPA mandate (Office only)",
        description=(
            "Issues a NEW SEPA mandate for this profile against the submitted "
            "IBAN: a freshly minted ``sepa_mandate_reference``, the new "
            "signature date (today unless given), and a cleared "
            "``sepa_mandate_first_use_at``, so the next export announces the "
            "mandate as FRST. This is the deliberate alternative to editing "
            "``iban`` on a mandate that has already been collected against, "
            "which is refused: the bank matches collections to the reference it "
            "holds against the authorised account, so another account needs "
            "another mandate rather than a swap underneath the old reference. "
            "Step-up authentication is required, as for any IBAN write."
        ),
        request=ReplaceMandateSerializer,
        responses={
            200: BillingProfileSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="replace_mandate",
        permission_classes=[IsOffice],
    )
    def replace_mandate(self, request, pk=None):
        """Issue a new SEPA mandate pointing at another account."""
        profile = self.get_object()
        serializer = ReplaceMandateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = BillingProfileService.replace_mandate(
            profile,
            iban=serializer.validated_data["iban"],
            account_holder=serializer.validated_data.get("account_holder"),
            signed_at=serializer.validated_data.get("sepa_mandate_signed_at"),
        )
        return Response(
            BillingProfileSerializer(profile, context={"request": request}).data
        )


@extend_schema_view(
    list=extend_schema(
        tags=["Payments — Charge schedule"],
        summary="List charge schedule rows",
        description=(
            "Read-only ledger of planned/issued/paid charges. Members see "
            "only their own rows; office, admin and management see all."
        ),
        parameters=[
            catalogue_param(
                "member",
                required=False,
                description=(
                    "Filter by member id. Office, admin and management may "
                    "filter to any member; any other caller is limited to "
                    "their own linked member, and a foreign id is refused."
                ),
            ),
            catalogue_param(
                "status",
                required=False,
                description="Filter by ChargeStatus value (PLANNED, ISSUED, ...).",
            ),
            catalogue_param(
                "year",
                required=False,
                description="Filter by due_date year.",
            ),
            catalogue_param(
                "month",
                required=False,
                description="Filter by due_date month (1–12). Requires `year`.",
            ),
        ],
        responses={
            200: ChargeScheduleSerializer(many=True),
            400: ErrorResponseSerializer,
        },
    ),
    retrieve=extend_schema(
        tags=["Payments — Charge schedule"],
        summary="Retrieve a single charge",
    ),
)
class ChargeScheduleViewSet(RolePermissionsMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only ledger view.

    Members see only their own rows; office, admin and management see all.
    Mutations only happen via the regenerator service or BillingRunService.
    """

    pagination_class = OptionalLimitOffsetPagination

    read_permission = IsOfficeOrMember
    write_permission = IsOffice  # unused; ReadOnly viewset
    serializer_class = ChargeScheduleSerializer

    def get_queryset(self):
        # N+1 lock: ChargeScheduleSerializer.get_subscription_label()
        # walks subscription -> share_type_variation -> share_type. Without
        # joining all three, list payloads issue ~3 extra queries per row.
        # Locked by apps/payments/tests/test_query_count_locks.py.
        qs = ChargeSchedule.objects.select_related(
            "member",
            "subscription",
            "subscription__share_type_variation",
            "subscription__share_type_variation__share_type",
            "billing_run",
        ).all()
        params = self.request.query_params
        member_id = params.get("member")
        if member_id:
            # A non-privileged caller may query only their OWN charges; a
            # foreign ``?member=`` is a 403, not a silent empty set. Privileged
            # roles (office/admin/management) bypass. ``scope_by_user_attr``
            # below is the defense-in-depth backstop.
            enforce_owner(self.request, member_id, user_attr="member_profile")
            qs = qs.filter(member_id=member_id)
        # ``month`` alone is meaningless (it would match that month across ALL
        # years); the documented contract is "month requires year" — enforce it.
        if params.get("month") and not params.get("year"):
            raise InvalidQueryParam(
                "`month` requires `year`.",
                field="month",
                details={"month": params.get("month"), "year": params.get("year")},
            )
        # Catalogue-validated: an unknown ``status`` or an out-of-range
        # ``year``/``month`` 400s instead of quietly returning every charge
        # ever — or, for a mistyped status, none at all.
        validated = validate_query_params(
            self.request, PARAM_CATALOGUE, optional=["status", "year", "month"]
        )
        if validated["status"]:
            qs = qs.filter(status=validated["status"])
        if validated["year"] is not None:
            qs = qs.filter(due_date__year=validated["year"])
        if validated["month"] is not None:
            qs = qs.filter(due_date__month=validated["month"])
        return scope_by_user_attr(
            qs, self.request, user_attr="member_profile", path="member"
        )

    @extend_schema(
        tags=["Payments — Charge schedule"],
        summary="Regenerate planned charges (Office only)",
        description=(
            "Re-runs the schedule generator for every active subscription in "
            "the current tenant. Idempotent. Only PLANNED rows are touched."
        ),
        request=None,
        responses={
            200: inline_serializer(
                name="RegenerateChargesResponse",
                fields={
                    "regenerated_subscriptions": drf_serializers.IntegerField(),
                    "details": drf_serializers.DictField(
                        child=drf_serializers.IntegerField(),
                        help_text="subscription_id -> created PLANNED rows",
                    ),
                },
            ),
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"], permission_classes=[IsOffice])
    def regenerate(self, request):
        """Regenerate PLANNED charges for all subscriptions (Office only)."""
        result = ChargeScheduleService.regenerate_all()
        return Response({"regenerated_subscriptions": len(result), "details": result})

    @extend_schema(
        tags=["Payments — Charge schedule"],
        summary="Monthly billed income (Office only)",
        description=(
            "Sums the expected amount of every billed charge "
            "(PLANNED / ISSUED / PARTIAL / PAID — excludes WAIVED and FAILED) "
            "per due-date month within the inclusive [date_from, date_to] "
            "window. Powers the DashboardSubscriptions income chart."
        ),
        parameters=[
            catalogue_param(
                "date_from",
                required=True,
                description="Inclusive start (YYYY-MM-DD), matched on due_date.",
            ),
            catalogue_param(
                "date_to",
                required=True,
                description="Inclusive end (YYYY-MM-DD), matched on due_date.",
            ),
        ],
        responses={
            200: ChargeScheduleMonthlyIncomeSerializer(many=True),
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="income_by_month",
        permission_classes=[IsOffice],
        # One aggregated row per month, returned whole — the action never calls
        # the paginator. Without this the viewset's paginator would document
        # limit/offset the endpoint ignores.
        pagination_class=None,
    )
    def income_by_month(self, request):
        """Billed income per due-date month within [date_from, date_to]."""
        params = validate_query_params(
            request, PARAM_CATALOGUE, required=["date_from", "date_to"]
        )
        date_from = params["date_from"]
        date_to = params["date_to"]
        # One GROUP BY over the ledger — no N+1. Money stays Decimal end to end
        # (Sum of a DecimalField is Decimal); quantized to 2dp and sent as a
        # STRING so full precision survives the wire.
        rows = (
            ChargeSchedule.objects.filter(
                status__in=BILLED_INCOME_STATUSES,
                due_date__gte=date_from,
                due_date__lte=date_to,
            )
            .annotate(month=TruncMonth("due_date"))
            .values("month")
            .annotate(total=Sum("expected_amount"))
            .order_by("month")
        )
        data = [
            {
                "month": row["month"].strftime("%Y-%m"),
                "amount": str(round_money(row["total"])),
            }
            for row in rows
        ]
        return Response(ChargeScheduleMonthlyIncomeSerializer(data, many=True).data)


def _unbundled_charge_count() -> Coalesce:
    """For each run, how many charges another run for its period and payment
    method would take now: those that came due after the run was created (a
    subscription confirmed, an opt-in or a delivery added just after it)."""

    def count_for(payment_method: str) -> Subquery:
        due = BillingRunService.due_charges(
            OuterRef("period_start"), OuterRef("period_end"), payment_method
        )
        return Subquery(
            due.order_by()
            .annotate(n=Func("pk", function="COUNT", output_field=IntegerField()))
            .values("n")
        )

    return Coalesce(
        Case(
            *(
                When(payment_method=method, then=count_for(method))
                for method in PaymentMethodOptions.values
            ),
        ),
        0,
    )


@extend_schema_view(
    list=extend_schema(
        tags=["Payments — Billing runs"],
        summary="List billing runs (Office only)",
        parameters=[
            catalogue_param(
                "year",
                required=False,
                description="Filter to runs whose period falls in this year "
                "(matched on period_start's year).",
            ),
        ],
        responses={
            200: BillingRunSerializer(many=True),
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    ),
    retrieve=extend_schema(
        tags=["Payments — Billing runs"],
        summary="Retrieve a single billing run",
        responses={
            200: BillingRunSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    ),
    destroy=extend_schema(
        tags=["Payments — Billing runs"],
        summary="Delete a DRAFT billing run (Office only)",
        responses={
            204: None,
            # BillingRunNotDraft — only DRAFT runs may be deleted.
            # BillingRunChargesBeingReplanned — retry once the re-plan is done.
            409: ErrorResponseSerializer,
        },
    ),
)
class BillingRunViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    """Office-only. Manages SEPA export batches."""

    # Read is office rather than staff, and the reason is a comment rather
    # than part of the docstring: drf-spectacular publishes the docstring as
    # the endpoint description, and this rationale describes exactly where
    # the weak point is. The serializer hands out ``sepa_xml_export_url``, a
    # signed link to the pain.008 file listing every debited member's name
    # and IBAN, and that link carries no role check of its own — possession
    # of the token is the authorization. This gate is the only thing between
    # an internal role and that file, and the viewset applies no row scoping
    # either, so a broader gate would mean the whole billing history.
    read_permission = IsOffice
    write_permission = IsOffice
    queryset = BillingRun.objects.all()
    serializer_class = BillingRunSerializer
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        qs = BillingRun.objects.all()
        if self.action != "list":
            # ``?year=`` scopes the list. retrieve / destroy / export each
            # address one run by id through ``get_object``, where a stray year
            # would 404 a run that exists.
            return qs
        year = validate_query_params(self.request, PARAM_CATALOGUE, optional=["year"])[
            "year"
        ]
        if year is not None:
            qs = qs.filter(period_start__year=year)
        return qs.annotate(unbundled_charge_count=_unbundled_charge_count())

    @extend_schema(
        tags=["Payments — Billing runs"],
        summary="Create a billing run (Office only)",
        description=(
            "Bundles eligible PLANNED charges (matching due_date and "
            "payment_method) into a new DRAFT BillingRun. Use the `export` "
            "action afterwards to generate the SEPA XML file."
        ),
        request=CreateBillingRunSerializer,
        responses={
            201: BillingRunSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            # BillingRunChargesBeingReplanned — retry once the re-plan is done.
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request, *args, **kwargs):
        serializer = CreateBillingRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # ``BillingRunService.create_run`` is the single enforcement point for
        # the run's own invariants — period order, a collection_date in the past
        # (SEPA can't settle a debit before today, so the bank would bounce the
        # whole pain.008 batch), no eligible charges, no valid mandates, charges
        # a re-plan still holds — so a management command or bulk job is held
        # to exactly the same rules as this endpoint. It raises payments
        # JasminErrors, which carry stable dotted codes and reach the canonical
        # handler on their own, no ``ValidationError`` re-wrap needed.
        run = BillingRunService.create_run(
            period_start=serializer.validated_data["period_start"],
            period_end=serializer.validated_data["period_end"],
            collection_date=serializer.validated_data["collection_date"],
            created_by=auth_user(request),
            payment_method=serializer.validated_data["payment_method"],
        )
        return Response(
            BillingRunSerializer(run, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    def destroy(self, request, *args, **kwargs):
        BillingRunService.delete_draft(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        tags=["Payments — Billing runs"],
        summary="Export a billing run (Office only)",
        description=(
            "Exports a DRAFT run: flips its charges to ISSUED and marks the "
            "run EXPORTED. SEPA Direct Debit runs also get a pain.008.001.02 "
            "XML attached; Bank Transfer runs produce no direct-debit file "
            "(those charges are settled manually)."
        ),
        request=None,
        responses={
            200: BillingRunSerializer,
            # SepaExportInvalid / BillingRunHasNoCharges.
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
            # BillingRunNotDraft — re-export of a non-DRAFT run.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], permission_classes=[IsOffice])
    def export(self, request, pk=None):
        """Generate the SEPA pain.008 XML and flip charges to ISSUED."""
        run = self.get_object()
        # ``BillingRunService.export`` raises payments JasminErrors
        # (BillingRunNotDraft → 409, BillingRunHasNoCharges /
        # SepaExportInvalid → 400) which reach the canonical handler.
        run = BillingRunService.export(run)
        return Response(BillingRunSerializer(run, context={"request": request}).data)
