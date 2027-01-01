from __future__ import annotations

import logging
from typing import Any

from django.contrib.postgres.aggregates import StringAgg
from django.db.models import Count, F, Prefetch, QuerySet
from django.db.models.expressions import Exists, OuterRef
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    PolymorphicProxySerializer,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrCustomer,
    IsStaff,
    IsStaffOrCustomer,
    RolePermissionsMixin,
)
from apps.shared.openapi_params import param_schema
from apps.shared.pii_logging import PIIReadLoggingMixin
from apps.shared.query_params import coerce_param
from apps.shared.request_utils import auth_user
from core.errors import ForbiddenError, NotFoundError
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from ..errors import (
    OfferGroupCannotDeleteDefault,
    OfferGroupInUse,
)
from ..models import (
    CrateContentInvoiceReseller,
    InvoiceResellerContent,
    OfferGroup,
    Order,
    OrderContent,
    OrganicCertificate,
    Reseller,
)
from ..models.choices import InvitationStatus
from ..models.members import UserInvitation
from ..schemas import catalogue_param
from ..scoping import (
    enforce_own_reseller,
    enforce_privileged,
    is_privileged,
    own_reseller_id,
    scope_to_reseller,
)
from ..serializers import (
    CrateOrderContentCreateRequestSerializer,
    CrateOrderContentSerializer,
    CrateOrderContentUpdateRequestSerializer,
    CrateOrderSummarySerializer,
    OfferGroupSerializer,
    OrderContentItemSerializer,
    OrderContentListResponseSerializer,
    OrderContentSerializer,
    ResellerSerializer,
)
from ..services import (
    CrateOrderContentService,
    OrderContentService,
    ResellerAndDeliveryStationService,
)
from ..services.customer_order_policy import (
    assert_customer_line_write_allowed,
    hide_office_order_note,
    restrict_customer_line_change,
    restrict_customer_line_delete,
    restrict_customer_new_line,
)
from ..services.order_content_service import AMOUNT_NOT_SENT
from ..services.order_days import ORDER_DAY_FIELDS
from ..services.tier_price import set_customer_line_price
from ..utils import get_contact_annotations
from ..utils.query_params import PARAM_CATALOGUE, validate_query_params
from .base_viewsets import (
    CanBeDeletedDestroyMixin,
)

logger = logging.getLogger(__name__)

_BOOL_RESELLER_PARAMS = [
    catalogue_param(name, description=description)
    for name, description in [
        ("is_active_reseller", "Filter by active reseller status"),
        ("is_active_seller", "Filter by active seller status"),
        ("is_active_donation_recipient", "Filter by active donation recipient status"),
        ("is_active_supplier", "Filter by active supplier status"),
        ("is_reseller", "Filter by reseller flag"),
        ("is_seller", "Filter by seller flag"),
        ("is_supplier", "Filter by supplier flag"),
        ("is_donation_recipient", "Filter by donation recipient flag"),
    ]
]


# Reseller fields a non-privileged (customer-portal) caller may self-edit on
# their OWN reseller row via PATCH. Deliberately an ALLOWLIST, not a blocklist:
# every other field — pricing (offer_group), billing identity (invoice_*,
# customer_number, filial_number), role / activation flags, payment terms,
# notification channels — is office-only, and any field added to the model in
# future is office-only by default until explicitly listed here.
_CUSTOMER_EDITABLE_RESELLER_FIELDS = frozenset({"name_for_member_pages"})

# Order-line fields a customer must NEVER set: with rabatt=100 they could
# self-underbill their own order straight into the delivery note + invoice (the
# row is ownership-scoped, but the serializer is ``fields = "__all__"``). Their
# price is the server's too, but a sent one is replaced rather than refused
# (``OrderContentViewSet._apply_customer_pricing``).
_ORDER_CONTENT_OFFICE_ONLY_FIELDS = frozenset({"rabatt", "tax_rate", "is_finalized"})


def uninvoiced_orders_of_outer_reseller(year: int | None = None) -> QuerySet[Order]:
    """Orders of the enclosing query's Reseller that no invoice covers yet.

    An order reaches its invoice through its delivery note, by the same two
    provenance links as ``InvoiceService.get_invoice_for_delivery_note``: the
    article lines' ``delivery_note_contents`` and the crate lines'
    ``crate_delivery_note_contents`` (the only link of a crate-only note). A
    cancelled invoice covers too, as billing refuses a note any invoice holds;
    a crate line without an invoice covers nothing. An order with no delivery
    note counts as uninvoiced.

    ``year`` narrows the verdict to one order year, so a year-scoped caller
    doesn't get resellers whose only open order lies in another year.
    """
    orders = Order.objects.filter(reseller=OuterRef("pk"))
    if year is not None:
        orders = orders.filter(year=year)
    return orders.filter(
        ~Exists(
            InvoiceResellerContent.objects.filter(
                delivery_note_contents__delivery_note__order=OuterRef("pk")
            )
        ),
        ~Exists(
            CrateContentInvoiceReseller.objects.filter(
                crate_delivery_note_contents__delivery_note__order=OuterRef("pk"),
                invoice__isnull=False,
            )
        ),
    )


# Contact fields whose rewrite needs a fresh identity proof.
_STEP_UP_CONTACT_FIELDS = ("iban",)


def _payload_sets_a_step_up_field(request: Request | None) -> bool:
    """True when the write body puts a non-empty value on a gated contact field.

    An empty string or ``null`` sets no bank account, so it is not a value the
    step-up challenge is there to protect.
    """
    data = getattr(request, "data", None) or {}
    return any(str(data.get(field) or "").strip() for field in _STEP_UP_CONTACT_FIELDS)


class ResellerViewSet(PIIReadLoggingMixin, RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsStaffOrCustomer
    write_permission = IsOfficeOrCustomer
    serializer_class = ResellerSerializer
    pagination_class = OptionalLimitOffsetPagination

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.service = ResellerAndDeliveryStationService()

    def get_permissions(self):
        from apps.accounts.permissions import requires_step_up_for_fields

        # Rewriting the linked contact's IBAN redirects where money is paid, so
        # that one field trips the step-up modal; every other reseller edit
        # (name, address, invoice settings) passes unprompted. On an update the
        # gate compares the submitted value with the stored one, so re-sending
        # an unchanged IBAN prompts for nothing. A create has nothing to
        # compare against and the gate there fires on the key alone, so it is
        # only attached when the payload carries an actual bank account —
        # a blank or null ``iban`` sets none and must not be challenged.
        permissions = super().get_permissions()
        if self.action in {"update", "partial_update"} or (
            self.action == "create" and _payload_sets_a_step_up_field(self.request)
        ):
            permissions.append(requires_step_up_for_fields(*_STEP_UP_CONTACT_FIELDS)())
        return permissions

    @extend_schema(
        parameters=[
            *_BOOL_RESELLER_PARAMS,
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param(
                "day_number",
                required=False,
                description=(
                    "Day of the week (0=Monday, 6=Sunday) the `has_orders` "
                    "annotation is scoped to. `has_orders` is annotated "
                    "whenever at least one of `year`, `delivery_week` and "
                    "`day_number` is sent, scoped to those that are."
                ),
            ),
            catalogue_param(
                "delivery_day",
                required=False,
                # The catalogue types this name as a SharesDeliveryDay id,
                # which is what it means on every other endpoint. Here the
                # value is coerced against the ``day_number`` spec instead, so
                # the documented schema is that spec's: the bounded day index,
                # not an id.
                type=param_schema(PARAM_CATALOGUE["day_number"]),
                description=(
                    "Deprecated alias of `day_number` for this endpoint: the "
                    "value is matched against the order's day index (0-6), "
                    "never against a SharesDeliveryDay id. Send `day_number` "
                    "instead; when both are present `day_number` wins."
                ),
            ),
            catalogue_param(
                "has_orders_without_invoice",
                description=(
                    "Keep only resellers that still have at least one order no "
                    "invoice covers (false keeps only those with none). Scoped "
                    "to the order year when `year` is also sent"
                ),
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        response = super().list(request, *args, **kwargs)
        # The crew's list carries each reseller's whole contact. A customer
        # gets only their own reseller, which is no bulk read.
        if is_privileged(request, privileged_roles=IsStaff.required_roles):
            self._log_pii_list_response(request, response)
        return response

    def _base_queryset(self) -> QuerySet[Reseller]:
        """Every reseller row this caller may reach, carrying the joins and
        annotations all routes need — and none of the list filters.

        ``create`` and ``update`` re-read the row they just wrote through this,
        so a list filter left on a write's query string cannot filter that row
        away and answer 404 for a write that did land.
        """
        from django.utils import timezone

        from ..models.managers import active_on_date_q

        # ``linked_delivery_station`` (reverse OneToOne) is read twice
        # per row by the serializer — in ``to_representation`` and
        # ``get_linked_delivery_station_can_be_deleted`` — and a reverse
        # OneToOne that resolves to "no row" is NOT cached, so each
        # access re-queries. ``linked_user`` is read by
        # ``get_linked_user_info``. select_related both so the list
        # endpoint stays scale-invariant (locked by
        # apps/payments/tests/test_query_count_locks.py).
        # ``serialize_user_row`` (via ``get_linked_user_info``) reads the
        # linked user's reverse ``linked_reseller`` OneToOne and its sent
        # invitation per row — both N+1 without the joins below. Mirror
        # ``_build_member_queryset`` so the list stays scale-invariant
        # (locked by apps/payments/tests/test_query_count_locks.py).
        sent_invitations_qs = UserInvitation.objects.filter(
            status=InvitationStatus.SENT
        ).order_by("-created_at")
        queryset = (
            Reseller.objects.select_related(
                "contact",
                "linked_user",
                "linked_user__linked_reseller",
                "linked_delivery_station",
            )
            .prefetch_related(
                Prefetch(
                    "linked_user__invitations",
                    queryset=sent_invitations_qs,
                    to_attr="_prefetched_sent_invitations",
                )
            )
            .annotate(
                # Drives the ListSellers certificate-button colour: does the
                # reseller hold an organic certificate whose validity window
                # covers today? One correlated subquery — stays scale-invariant.
                has_active_organic_certificate=Exists(
                    OrganicCertificate.objects.filter(reseller=OuterRef("pk")).filter(
                        active_on_date_q(timezone.localdate())
                    )
                )
            )
            .all()
        )

        contact_annotations = get_contact_annotations()
        queryset = queryset.annotate(**contact_annotations)

        # Customers may only see their own linked reseller row. The crew tier
        # bypasses: a reseller is a business contact, the read gate already
        # admits staff, and ``CommissioningListResellersViewSet`` shows them
        # the same rows unscoped — without this they get an empty required
        # seller dropdown on the isStaff purchase-documentation page.
        return scope_to_reseller(
            queryset,
            self.request,
            path="pk",
            privileged_roles=IsStaff.required_roles,
        )

    def get_queryset(self) -> QuerySet[Reseller]:
        queryset = self._base_queryset()
        # What follows are the list page's filters. A detail route and the
        # re-read after a write reach this method too, and must not be narrowed
        # by a query param that happens to be on the URL.
        if self.action != "list":
            return queryset

        params = validate_query_params(
            self.request,
            optional=[
                "is_active_reseller",
                "is_active_seller",
                "is_active_donation_recipient",
                "is_active_supplier",
                "is_reseller",
                "is_seller",
                "is_supplier",
                "is_donation_recipient",
                "year",
                "delivery_week",
                "day_number",
                "delivery_day",
                "has_orders_without_invoice",
            ],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        # ``delivery_day`` is the legacy spelling of ``day_number`` here: the
        # value is compared against ``Order.day_number``, an integer 0-6, not
        # against a SharesDeliveryDay id as the catalogue's STR typing of that
        # name suggests. Coerce it whenever it is present — not only when it is
        # the value that ends up used — so the 0-6 range the schema publishes
        # for it is the one the server enforces, and an id-shaped value is a
        # 400 naming the parameter rather than a ValueError out of the ORM.
        delivery_day = params["delivery_day"]
        if delivery_day is not None:
            delivery_day = coerce_param(
                delivery_day, "delivery_day", PARAM_CATALOGUE["day_number"]
            )
        # An explicit ``day_number`` wins over the alias.
        day_number = params["day_number"]
        if day_number is None:
            day_number = delivery_day

        queryset = queryset.filter(
            **{
                name: params[name]
                for name in (
                    "is_active_reseller",
                    "is_active_seller",
                    "is_active_donation_recipient",
                    "is_active_supplier",
                    "is_reseller",
                    "is_seller",
                    "is_supplier",
                    "is_donation_recipient",
                )
                if params[name] is not None
            }
        )

        # ``has_orders`` follows whichever of the three scope params were sent:
        # the delivery-notes and payments dropdowns send year + delivery_week
        # with no day, and a flag scoped to that week is what they mean by it.
        order_scope: dict[str, int] = {}
        if year:
            order_scope["order__year"] = year
        if delivery_week:
            order_scope["order__delivery_week"] = delivery_week
        if day_number is not None:
            order_scope["order__day_number"] = day_number
        if order_scope:
            queryset = queryset.annotate(
                has_orders=Exists(
                    OrderContent.objects.filter(
                        order__reseller=OuterRef("pk"), **order_scope
                    ).exclude(amount=0)
                ),
            )

        # Narrows the invoices page's reseller dropdown to the resellers that
        # actually still have something to invoice. Annotated only when asked
        # for, so the plain reseller list doesn't pay for the subquery.
        if params["has_orders_without_invoice"] is not None:
            queryset = queryset.annotate(
                has_orders_without_invoice=Exists(
                    uninvoiced_orders_of_outer_reseller(year)
                )
            ).filter(has_orders_without_invoice=params["has_orders_without_invoice"])

        return queryset

    @extend_schema(description="Create a reseller with a linked contact entity.")
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Customers may not create new resellers; only office/admin/management.
        enforce_privileged(request, "Only office staff may create resellers.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        reseller = self.service.create_reseller(serializer.validated_data)

        updated_instance = self.get_queryset().get(pk=reseller.pk)
        response_serializer = self.get_serializer(updated_instance)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(description="Update a reseller and its linked contact entity.")
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        # Field-level privilege guard (``partial_update`` routes here too).
        # ``get_object`` already scopes a customer to their OWN reseller, but
        # the serializer is ``fields = "__all__"`` — so without this a customer
        # could rewrite pricing (offer_group), billing identity (invoice_*,
        # customer_number) or activation flags on that row: self-assign a
        # cheaper offer group, redirect their own invoices, reactivate
        # themselves. Non-privileged callers may only touch the display
        # allowlist; their contact details are self-edited via
        # ``MyCustomerDataView``. create/destroy are office-only (above/below).
        if not is_privileged(request):
            office_only_fields = (
                set(serializer.validated_data) - _CUSTOMER_EDITABLE_RESELLER_FIELDS
            )
            if office_only_fields:
                raise ForbiddenError(
                    "Only office staff may edit these reseller fields."
                )

        updated_instance = self.service.update_reseller(
            instance, serializer.validated_data
        )

        annotated_instance = self.get_queryset().get(pk=updated_instance.pk)
        response_serializer = self.get_serializer(annotated_instance)
        return Response(response_serializer.data)

    @extend_schema(
        description=(
            "Delete a reseller in the context of ONE of its two roles. "
            "`delete_context=sellers` drops the seller role, "
            "`delete_context=resellers` the reseller role; the row itself is "
            "deleted only when the role being dropped was its last one, and is "
            "refused (409) while anything still points at it, as "
            "`can_be_deleted` reports. The parameter is required — there is no "
            "defined delete without it."
        ),
        parameters=[
            catalogue_param(
                "delete_context",
                required=True,
                description=(
                    "Which role this delete is about: `sellers` or `resellers`."
                ),
            ),
        ],
        responses={204: None, 409: ErrorResponseSerializer},
    )
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Resellers may never be deleted by a customer — office-only operation.
        enforce_privileged(request, "Only office staff may delete resellers.")
        instance = self.get_object()
        # Required, not optional: the service acts on one of the two roles and
        # has no behaviour for any other value, so a missing or misspelled one
        # would delete nothing while answering 204.
        params = validate_query_params(request, required=["delete_context"])
        delete_context = params["delete_context"]

        self.service.delete_reseller(instance, delete_context)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ``partial_update`` is inherited from ``UpdateModelMixin`` (it routes into
# ``update`` below), so its schema has to be declared at class level.
@extend_schema_view(
    partial_update=extend_schema(
        description="Update order content amount and related fields.",
        responses={
            200: OrderContentItemSerializer,
            409: ErrorResponseSerializer,
        },
    )
)
class OrderContentViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsStaffOrCustomer
    write_permission = IsOfficeOrCustomer
    serializer_class = OrderContentSerializer

    @extend_schema(
        parameters=[
            # Optional, as ``list`` treats them: each narrows the scope the
            # service answers for, and an unscoped call returns an empty one.
            catalogue_param("reseller", required=False),
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("day_number", required=False),
        ],
        description="List offers and order contents for a reseller/week/day_number.",
        responses={200: OpenApiResponse(response=OrderContentListResponseSerializer)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Optional filters (the service handles ``None`` → empty scope); the
        # catalogue still type-validates them when present.
        params = validate_query_params(
            request,
            optional=["reseller", "year", "delivery_week", "day_number"],
        )
        reseller = params["reseller"]
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]

        # Object scoping: non-privileged callers may only list order content
        # for their own linked reseller. The crew tier bypasses, matching
        # ``get_queryset`` below — the two must use the SAME set or this guard
        # returns empty before the scoped queryset is ever reached.
        if not is_privileged(request, privileged_roles=IsStaff.required_roles):
            own_id = own_reseller_id(request)
            if own_id is None:
                return Response({"items": [], "orders_delivery_day_defaults": {}})
            if reseller and str(reseller) != own_id:
                raise ForbiddenError("Cannot view order content for another reseller.")
            reseller = own_id

        result = OrderContentService.get_offers_and_order_content(
            reseller, year, delivery_week, day_number
        )
        hide_office_order_note(request, result["order"], *result["items"])

        return Response(result)

    def get_queryset(self) -> QuerySet[OrderContent]:
        queryset = OrderContent.objects.all()

        params = validate_query_params(
            self.request,
            optional=["year", "delivery_week", "day_number", "reseller"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]
        reseller = params["reseller"]

        if year:
            queryset = queryset.filter(order__year=year)
        if delivery_week:
            queryset = queryset.filter(order__delivery_week=delivery_week)
        # Monday is ``0``: key the filter on "was it sent", not on truthiness.
        if day_number is not None:
            queryset = queryset.filter(order__day_number=day_number)
        if reseller:
            queryset = queryset.filter(order__reseller=reseller)

        queryset = queryset.annotate(
            order_number=F("order__number"),
            order_number_prefix=F("order__prefix"),
            offer_name=F("offer__share_article__name"),
        )

        return scope_to_reseller(
            queryset,
            self.request,
            path="order__reseller",
            privileged_roles=IsStaff.required_roles,
        )

    @extend_schema(
        description="Create order content with an order and crates.",
        responses={
            200: OrderContentItemSerializer,
            404: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Non-privileged callers may only create order content for their own
        # linked reseller.
        reseller = serializer.validated_data["reseller"]
        enforce_own_reseller(request, reseller.pk)
        if not is_privileged(request):
            restrict_customer_new_line(serializer.validated_data, reseller)
        self._apply_customer_pricing(request, serializer.validated_data, None)

        result = OrderContentService.create_order_with_content_and_crates(
            created_by=auth_user(request),
            **serializer.validated_data,
        )
        hide_office_order_note(request, result)
        return Response(result)

    @extend_schema(
        description="Update order content amount and related fields.",
        responses={
            200: OrderContentItemSerializer,
            409: ErrorResponseSerializer,
        },
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Enforce ownership: get_object() honours the scoped get_queryset() and
        # raises 404 for rows the caller may not access.
        instance = self.get_object()
        order_content_id = kwargs.get("pk")
        partial = kwargs.pop("partial", False)
        serializer = self.get_serializer(data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        if not is_privileged(request):
            restrict_customer_line_change(validated_data, instance)
        self._apply_customer_pricing(request, validated_data, instance)

        result = OrderContentService.update_order_content(
            order_content_id=order_content_id,
            # A body without ``amount`` (a PATCH of another field) keeps the
            # stored amount instead of zeroing the line and releasing its stock.
            amount=validated_data.get("amount", AMOUNT_NOT_SENT),
            **{k: v for k, v in validated_data.items() if k != "amount"},
        )
        hide_office_order_note(request, result)
        return Response(result)

    @staticmethod
    def _apply_customer_pricing(
        request: Request, validated_data: dict, instance: OrderContent | None
    ) -> None:
        """Non-privileged (customer) callers may not set rabatt/tax_rate/
        is_finalized or make a write ``assert_customer_line_write_allowed``
        refuses, and the server prices their line (``set_customer_line_price``)
        whatever price they send. Office/staff bypass and keep their price.
        """
        if is_privileged(request):
            return
        if _ORDER_CONTENT_OFFICE_ONLY_FIELDS & set(validated_data):
            raise ForbiddenError("Only office staff may set order pricing fields.")
        assert_customer_line_write_allowed(validated_data, instance)
        set_customer_line_price(validated_data, instance)

    @extend_schema(
        description="Delete order content (and its parent order if empty).",
        responses={
            200: inline_serializer(
                name="OrderContentDeleteResponse",
                fields={
                    "message": drf_serializers.CharField(),
                    "order_deleted": drf_serializers.BooleanField(),
                },
            )
        },
    )
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Enforce ownership via scoped get_queryset().
        instance = self.get_object()
        if not is_privileged(request):
            restrict_customer_line_delete(instance)
        order_content_id = kwargs.get("pk")

        result = OrderContentService.delete_order_content(order_content_id)
        return Response(
            {
                "message": "Order content deleted successfully",
                "order_deleted": result["order_deleted"],
            },
            status=status.HTTP_200_OK,
        )


class OfferGroupViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsStaff
    write_permission = IsOffice
    serializer_class = OfferGroupSerializer
    not_deletable_error = OfferGroupInUse

    def get_queryset(self) -> QuerySet[OfferGroup]:
        return OfferGroup.objects.annotate(
            reseller_names=StringAgg(
                "reseller__contact__company_name",
                delimiter=", ",
                distinct=True,
                order_by="reseller__contact__company_name",
            ),
            reseller_count=Count("reseller", distinct=True),
        ).order_by("number")

    def refuse_if_not_deletable(self, instance: OfferGroup) -> None:
        # The seeded default offer group is protected (see OfferGroup.is_default)
        # — it must always persist as the new-reseller default. Its flag reads
        # False too, so this has to answer first to keep its own code.
        if instance.is_default:
            raise OfferGroupCannotDeleteDefault(
                "The default offer group cannot be deleted."
            )
        super().refuse_if_not_deletable(instance)


class CrateOrderContentViewSet(RolePermissionsMixin, viewsets.ViewSet):
    # A customer reads their own crate lines but never writes them: create and
    # update take the line's price and rabatt from the request body.
    read_permission = IsStaffOrCustomer
    write_permission = IsOffice
    serializer_class = CrateOrderContentSerializer

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=True),
            catalogue_param("reseller", required=True),
        ],
        description="List a reseller's crate lines for a delivery day; each id names one line.",
        responses={200: CrateOrderSummarySerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "day_number", "reseller"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]
        reseller = params["reseller"]

        # A read behind the IsStaffOrCustomer gate: the crew tier reads any
        # reseller's crates, a customer only their own.
        enforce_own_reseller(request, reseller, privileged_roles=IsStaff.required_roles)

        crates_summary = CrateOrderContentService.get_crates_summary_for_period(
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            reseller=reseller,
        )

        return Response(CrateOrderSummarySerializer(crates_summary, many=True).data)

    @extend_schema(
        request=CrateOrderContentCreateRequestSerializer,
        description="Add a crate row to the order and answer with the crate line holding it.",
        responses={
            201: CrateOrderSummarySerializer,
            404: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request) -> Response:
        # Validate the body so a non-numeric / missing ``amount`` or period int
        # yields a clean 400 instead of a bare ValueError / IntegrityError →
        # HTTP 500 once it reaches the Order / CrateOrderContent integer columns.
        serializer = CrateOrderContentCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        enforce_own_reseller(request, data["reseller"])
        result = CrateOrderContentService.create_crate_order_content(
            crate_type_id=data["crate_type"],
            amount=data["amount"],
            year=data["year"],
            delivery_week=data["delivery_week"],
            day_number=data["day_number"],
            reseller=data["reseller"],
            price_per_unit=data.get("price_per_unit"),
            rabatt=data.get("rabatt"),
            note=data.get("note"),
            created_by=auth_user(request),
            # A day left out stays left out: it may stay empty, while one sent
            # empty needs a default.
            **{field: data[field] for field in ORDER_DAY_FIELDS if field in data},
        )
        return Response(
            CrateOrderSummarySerializer(result).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        request=CrateOrderContentUpdateRequestSerializer,
        description="Update the crate line the id names.",
        parameters=[
            OpenApiParameter(name="id", location=OpenApiParameter.PATH, type=str)
        ],
        responses={
            200: PolymorphicProxySerializer(
                component_name="CrateOrderContentPartialUpdateResponse",
                # A line to show → the serialized crate line; none to show (no
                # line of the crate type with a positive amount) → the
                # ``{"success": true}`` acknowledgement envelope.
                serializers=[
                    CrateOrderSummarySerializer,
                    inline_serializer(
                        name="CrateOrderContentDeletedAck",
                        fields={"success": drf_serializers.BooleanField()},
                    ),
                ],
                resource_type_field_name=None,
            )
        },
    )
    def partial_update(self, request: Request, pk: str = None) -> Response:
        # Period (year/week/day_number/reseller) is required to scope the rows;
        # the mutable fields are optional (PATCH). Validation keeps malformed
        # period ints off the 500 path, same as create above.
        serializer = CrateOrderContentUpdateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        enforce_own_reseller(request, data["reseller"])
        result = CrateOrderContentService.update_crate_order_content_line(
            line_id=pk,
            year=data["year"],
            delivery_week=data["delivery_week"],
            day_number=data["day_number"],
            reseller=data["reseller"],
            update_data=data,
        )
        # The service returns {} when the update left no line of the crate type
        # with a positive amount to show. Return a small acknowledgement
        # envelope instead of an empty body so the schema stays honest and the
        # frontend table still receives a truthy payload.
        if not result:
            return Response({"success": True})
        return Response(CrateOrderSummarySerializer(result).data)

    @extend_schema(
        description="Delete the order's directly added crate rows on the line the id names.",
        parameters=[
            OpenApiParameter(name="id", location=OpenApiParameter.PATH, type=str),
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=True),
            catalogue_param("reseller", required=True),
            catalogue_param("order_id", required=True),
        ],
    )
    def destroy(self, request: Request, pk: str = None) -> Response:
        # Validate through the central catalogue (mirrors ``list`` above) so a
        # non-numeric ``?year=abc`` yields a clean InvalidQueryParam (400,
        # field="year") instead of a bare ValueError → HTTP 500 from the
        # service's integer ORM lookups, and so runtime matches the required-int
        # @extend_schema contract.
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "day_number", "reseller", "order_id"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]
        reseller = params["reseller"]
        order_id = params["order_id"]

        enforce_own_reseller(request, reseller)

        deleted = CrateOrderContentService.delete_crate_order_content_line(
            line_id=pk,
            year=year,
            delivery_week=delivery_week,
            day_number=day_number,
            reseller=reseller,
            order_id=order_id,
            # Bind the delete to the caller's own reseller (privileged roles
            # bypass) so an omitted or forged ``reseller`` can't reach another
            # reseller's content via the reseller-blind order_id branch
            # (cross-reseller IDOR). Same helper OrderContentViewSet scopes with.
            scope=lambda qs: scope_to_reseller(qs, request, path="order__reseller"),
        )
        if deleted:
            return Response(status=status.HTTP_204_NO_CONTENT)
        raise NotFoundError(
            "Crate order content not found.",
            code="crate_order_content.not_found",
        )
