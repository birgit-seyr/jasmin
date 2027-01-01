import copy
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.utils.serializer_helpers import BindingDict

from apps.accounts.serializers import AdminUserRowSerializer
from apps.authz.permissions import IsStaff, has_any_role
from core.errors import JasminError

from ..models import ContactEntity
from ..utils import (
    build_storage_fields,
    extract_selected_storage_id,
    extract_storage_fields_from_data,
)
from ..utils.deletion_utils import (
    bulk_deletable_pks,
    bulk_in_use_pks,
    can_delete_instance,
    parent_in_use,
)

# Server-owned columns that a generic create/PATCH must never set. Shared so
# every ``fields = "__all__"`` serializer over a model carrying the matching
# mixin locks the same set, and a column added to the mixin can't silently stay
# writable on one of them.
#
# ``FinalizableMixin``: stamped only by ``finalize()`` / ``unfinalize()`` via
# the dedicated finalize endpoints and document services. A client-written
# ``is_finalized`` would also skip the finalized-row protection, which decides
# from the in-memory flag.
FINALIZATION_READONLY_FIELDS = ("is_finalized", "finalized_at", "finalized_by")
# ``CreatedMixin``: authorship is stamped server-side from the request user.
AUDIT_READONLY_FIELDS = ("created_by", "created_at")
# ``SourceSnapshotMixin``: the upstream values frozen when a document line is
# derived from its source line. The ``*_differs`` / ``original_*`` flags (and the
# GoBD correction trail they show) read these, so only the services set them.
SOURCE_SNAPSHOT_READONLY_FIELDS = (
    "source_amount",
    "source_unit",
    "source_size",
    "source_price_per_unit",
    "source_rabatt",
)


# Lock ``READ_ONLY_ON_UPDATE`` fields once an instance is bound — for FKs chosen
# when a row is created that must never be re-pointed afterwards (a document
# line's parent document, a delivery's subscription). Same shape as
# ``BillingProfileSerializer.member``: writable on create, read-only on update,
# where DRF drops the key silently.
#
# Deliberately a comment, not a docstring: drf-spectacular takes a component's
# description from the first docstring in the serializer's MRO, so a docstring
# here would replace the API description of every serializer using the mixin.
class ReadOnlyOnUpdateMixin:
    READ_ONLY_ON_UPDATE: tuple[str, ...] = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            for field_name in self.READ_ONLY_ON_UPDATE:
                self.fields[field_name].read_only = True


def mask_capacity_for_anonymous(
    data: dict, request, *, internal_fields: tuple[str, ...] = ()
) -> None:
    """Anonymous (public registration) reads must not leak exact occupancy,
    the raw capacity, or internal logistics fields — mutate ``data`` in place
    to an availability-only view.

    ``capacity_by_week`` collapses to ``{occupied: 0, free: 99|0}`` (a busy
    week still reads full, an open one still reads available, but the exact
    subscriber count is gone), ``capacity`` is dropped, and any
    ``internal_fields`` are removed. No-op for authenticated requests —
    office/member keep the exact numbers.
    """
    if request is None or request.user.is_authenticated:
        return
    capacity_by_week = data.get("capacity_by_week")
    if isinstance(capacity_by_week, dict):
        data["capacity_by_week"] = {
            key: {"occupied": 0, "free": 99 if entry["free"] > 0 else 0}
            for key, entry in capacity_by_week.items()
        }
    data["capacity"] = None
    for field in internal_fields:
        data.pop(field, None)


def _comparable(value: Any) -> Any:
    if value is None:
        return ""
    return value.strip() if isinstance(value, str) else value


def changed_fields(attrs: dict, stored: dict) -> list[str]:
    """The fields of ``stored`` that ``attrs`` sets to another value. A grid
    sends an empty text cell as ``""`` or ``None`` alike, and DRF trims the text
    it receives while a stored value may still carry blanks, so neither counts
    as a change."""
    return [
        field
        for field, value in stored.items()
        if field in attrs and _comparable(attrs[field]) != _comparable(value)
    ]


def rows_being_serialized(serializer: serializers.BaseSerializer) -> list:
    """The rows ``serializer`` answers with in this run, for a lookup in one
    query: the whole list or page under ``many=True``, which its parent holds,
    else its own instance."""
    if serializer.parent is not None and serializer.parent.instance is not None:
        return list(serializer.parent.instance)
    return [serializer.instance]


class DeletableListSerializer(serializers.ListSerializer):
    """ListSerializer that pre-computes ``can_be_deleted`` in bulk.

    The naive per-row implementation in :class:`DeletableMixin` checks every
    reverse relation with ``.exists()`` — i.e. R queries per row, an O(N*R)
    N+1 on list endpoints.

    This list serializer collapses that to **R queries total** (one
    ``EXISTS`` semi-join per reverse relation, hidden ones included). Each child
    serializer's ``get_can_be_deleted`` then reads the precomputed set
    instead of hitting the DB.

    Falls back to the per-instance path when ``bulk_deletable_pks`` can't
    batch a relation, so behaviour stays identical to ``can_delete_instance``.
    """

    # Set on `self` once `to_representation` runs; child serializers read it.
    _bulk_deletable_pks: set | None = None
    _bulk_failed: bool = False
    _bulk_in_use_pks: set | None = None

    def to_representation(self, data):
        instances = list(data)
        if instances:
            if isinstance(self.child, InUseMixin):
                self._bulk_in_use_pks = bulk_in_use_pks(
                    type(instances[0]), [obj.pk for obj in instances]
                )
            else:
                self._compute_bulk_deletable(instances)
        return super().to_representation(instances)

    def _compute_bulk_deletable(self, instances: list) -> None:
        model = type(instances[0])
        pks = [obj.pk for obj in instances]
        # One ``EXISTS`` per visible reverse relation; an exotic manager
        # makes the helper return ``failed=True`` and we fall back to the
        # per-instance path. Presence of ANY related row => not deletable
        # (PROTECT or not), matching ``can_delete_instance``.
        deletable, failed = bulk_deletable_pks(
            model,
            pks,
            exclude_models=list(getattr(self.child, "deletable_exclude", ())),
        )
        if failed:
            self._bulk_failed = True
            return
        self._bulk_deletable_pks = deletable


class DeletableMixin:
    """Mixin to add ``can_be_deleted`` to serializers.

    Works with ``fields = '__all__'`` by injecting the field in
    ``get_fields()``. On list endpoints, the bulk
    :class:`DeletableListSerializer` precomputes deletability with R
    queries (one per reverse relation) instead of N*R — see
    ``apps/payments/tests/test_query_count_locks.py`` for the lock.
    """

    # Models whose rows pointing at the object don't put it in use: rows the
    # object owns, which go with it (a pending member's invitation). A model's
    # name leaves out all its keys to the object, "Model.field" one of them.
    deletable_exclude: tuple[str, ...] = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # Auto-wire the bulk ListSerializer for any subclass that hasn't
        # already specified its own. We touch the subclass's own Meta
        # only — never the parent's — to avoid leaking across siblings.
        meta = cls.__dict__.get("Meta")
        if meta is None:
            return
        if not hasattr(meta, "list_serializer_class"):
            meta.list_serializer_class = DeletableListSerializer

    def get_fields(self):
        fields = super().get_fields()
        fields["can_be_deleted"] = serializers.SerializerMethodField()
        # Wire up the method manually since the field is added dynamically
        fields["can_be_deleted"].bind("can_be_deleted", self)
        fields["can_be_deleted"].parent = self
        return fields

    def get_can_be_deleted(self, obj) -> bool:
        # Bulk path: parent ListSerializer precomputed for the whole page.
        parent = getattr(self, "parent", None)
        if (
            isinstance(parent, DeletableListSerializer)
            and not parent._bulk_failed
            and parent._bulk_deletable_pks is not None
        ):
            return obj.pk in parent._bulk_deletable_pks
        # Detail / create / update path — single instance, single check.
        can_delete, _ = can_delete_instance(
            obj, exclude_models=list(self.deletable_exclude), include_hidden=True
        )
        return can_delete


class InUseMixin:
    """Adds ``in_use``: whether rows outside the record use it, by
    :func:`parent_in_use`, the rule the serializer's own field locks apply, so
    a grid locks the same cells. The record can be deleted exactly while it
    isn't in use: the rows that go with it, such as its prices, are deleted
    with it. List it before :class:`DeletableMixin`, which then computes the
    flag for all a list's rows at once."""

    def get_fields(self):
        fields = super().get_fields()
        fields["in_use"] = serializers.SerializerMethodField()
        return fields

    def get_can_be_deleted(self, obj) -> bool:
        return not self.get_in_use(obj)

    def get_in_use(self, obj) -> bool:
        parent = getattr(self, "parent", None)
        if (
            isinstance(parent, DeletableListSerializer)
            and parent._bulk_in_use_pks is not None
        ):
            return obj.pk in parent._bulk_in_use_pks
        return parent_in_use(obj)


class NameFieldMixin:
    """Mixin to automatically add related name fields."""

    # Define which name fields you want (override in subclass if needed)
    NAME_FIELDS: ClassVar[list[str | tuple[str, str]]] = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._add_name_fields()

    def _add_name_fields(self):
        """Automatically add name fields defined in NAME_FIELDS."""
        for field_config in self.NAME_FIELDS:
            if isinstance(field_config, tuple):
                field_name, source = field_config
            else:
                field_name = field_config
                # Auto-detect source: 'share_article_name' → 'share_article.name'
                source = f"{field_name.replace('_name', '')}.name"

            self.fields[field_name] = serializers.CharField(
                source=source, read_only=True
            )


class UserNameFieldMixin:
    """Inject ``<fk>_name`` CharFields resolving a user FK to its ``username``
    (read-only, null-safe) — the audit-name pattern (``created_by`` /
    ``admin_confirmed_by`` / ``cancelled_by``). Mirrors :class:`NameFieldMixin`
    via a ``USER_NAME_FIELDS`` list; each ``<fk>_name`` auto-derives source
    ``<fk>.username``. (Distinct from :class:`CreatedByNameMixin`, which renders
    full-name-preferred for the reseller documents — these audit fields
    deliberately show the raw username.)"""

    USER_NAME_FIELDS: list[str] = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in self.USER_NAME_FIELDS:
            source = f"{field_name.removesuffix('_name')}.username"
            self.fields[field_name] = serializers.CharField(
                source=source, read_only=True, allow_null=True
            )


class MemberStringFieldMixin:
    """Provides ``get_member_string`` for a ``member_string =
    SerializerMethodField()`` — a human-readable ``# <number> - <first> <last>``
    label (name only when the member has no number yet). Subclasses override
    ``_resolve_member(obj)`` (default ``obj.member``); the formatter is shared so
    the label can't drift across the subscription / coop-share / loan rows."""

    def _resolve_member(self, obj):
        return obj.member

    @staticmethod
    def _format_member_string(member) -> str:
        first = member.first_name or ""
        last = member.last_name or ""
        if member.member_number is not None:
            return f"# {member.member_number} - {first} {last}".rstrip()
        return f"{first} {last}".strip()

    def get_member_string(self, obj) -> str:
        return self._format_member_string(self._resolve_member(obj))


class ShareTypeVariationStringMixin:
    """Provides ``get_share_type_variation_string`` for a
    ``share_type_variation_string = SerializerMethodField()`` — the combined
    ``<ShareType name> - <size>`` label the abos tables show for a variation,
    mirrored on the delivery-pause rows so a pause reads the same way as the
    subscription it affects. Subclasses override ``_resolve_variation(obj)``
    (default ``obj.share_type_variation``); the formatter is shared so the
    label can't drift between the two serializers."""

    def _resolve_variation(self, obj):
        return obj.share_type_variation

    @staticmethod
    def _format_variation_string(variation) -> str:
        return f"{variation.share_type.name} - {variation.size_label}"

    def get_share_type_variation_string(self, obj) -> str:
        return self._format_variation_string(self._resolve_variation(obj))


class DynamicPrefixPassthroughMixin:
    """Re-attach undeclared dynamic dict keys onto a ``Serializer``'s output.

    A plain declared-field ``Serializer`` drops any source key it doesn't
    declare. Several tour / matrix serializers are fed dicts carrying
    per-variation and per-box-combination count keys (``variation_<id>`` /
    ``combo_<key>``) built at the service layer, which the frontend reads by
    iteration. Subclasses list the prefixes in ``DYNAMIC_KEY_PREFIXES``; the
    mixin's ``to_representation`` merges the matching source keys back in (only
    when serializing a dict, and only keys not already declared). Subclasses
    that need to layer further post-processing (e.g. anonymous masking) call
    ``super().to_representation(instance)`` first."""

    DYNAMIC_KEY_PREFIXES: tuple[str, ...] = ()

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if isinstance(instance, dict) and self.DYNAMIC_KEY_PREFIXES:
            for key, value in instance.items():
                if key.startswith(self.DYNAMIC_KEY_PREFIXES) and key not in ret:
                    ret[key] = value
        return ret


class LinkedUserInfoMixin:
    """Provides ``get_linked_user_info`` for a ``linked_user_info =
    SerializerMethodField()`` — a snapshot of the related JasminUser for the
    user-status modal (member + reseller contexts). ``LINKED_USER_ATTR`` names
    the accessor (``user`` vs ``linked_user``); ``serialize_user_row`` is the
    single shape feeding both modals."""

    LINKED_USER_ATTR = "user"

    @extend_schema_field(AdminUserRowSerializer(allow_null=True))
    def get_linked_user_info(self, obj) -> dict | None:
        user = getattr(obj, self.LINKED_USER_ATTR, None)
        if user is None:
            return None
        from apps.accounts.services.user_admin_service import serialize_user_row

        return serialize_user_row(user)


class LinePricingFieldsMixin:
    """Adds ``line_netto`` and ``line_brutto`` (string decimals) to a line-item
    serializer. Values come straight from the model's ``LinePricingMixin``
    properties so the formula lives in one place (``models.mixin``).

    The fields are injected via ``get_fields()`` (same pattern as
    ``DeletableMixin``): this mixin is a plain ``object``, and DRF's
    metaclass only collects declared Field class attributes from
    serializer bases — declared on a non-Serializer mixin they are
    silently dropped, leaving the fields neither at runtime nor in the
    schema.
    """

    def get_fields(self):
        fields = super().get_fields()
        fields["line_netto"] = serializers.DecimalField(
            max_digits=12, decimal_places=2, read_only=True
        )
        fields["line_brutto"] = serializers.DecimalField(
            max_digits=12, decimal_places=2, read_only=True
        )
        return fields


class TaxBreakdownRowSerializer(serializers.Serializer):
    """One VAT rate of a document: decimal strings."""

    rate = serializers.CharField()
    netto = serializers.CharField()
    tax = serializers.CharField()
    brutto = serializers.CharField()


class TaxBreakdownFieldMixin:
    """Adds ``tax_breakdown`` to a parent document serializer (Order /
    DeliveryNote / Invoice). Decimals are converted to strings so the JSON
    is stable and frontend-safe.

    Injected via ``get_fields()`` for the same metaclass reason as
    ``LinePricingFieldsMixin`` above.
    """

    def get_fields(self):
        fields = super().get_fields()
        field = serializers.SerializerMethodField()
        # Wire up the method manually since the field is added dynamically
        # (same pattern as DeletableMixin).
        field.bind("tax_breakdown", self)
        field.parent = self
        fields["tax_breakdown"] = field
        return fields

    @extend_schema_field(TaxBreakdownRowSerializer(many=True))
    def get_tax_breakdown(self, obj) -> list[dict]:
        return [
            {
                "rate": str(group["rate"]),
                "netto": str(group["netto"]),
                "tax": str(group["tax"]),
                "brutto": str(group["brutto"]),
            }
            for group in obj.tax_breakdown
        ]


class CreatedByNameMixin:
    """Adds ``created_by_name`` — a human-readable name for the document's
    ``created_by`` user — to a parent document serializer (Invoice /
    DeliveryNote). Injected via ``get_fields()`` for the same metaclass reason
    as ``LinePricingFieldsMixin``.
    """

    if TYPE_CHECKING:
        context: dict[str, Any]

    def get_fields(self):
        fields = super().get_fields()
        field = serializers.SerializerMethodField()
        field.bind("created_by_name", self)
        field.parent = self
        fields["created_by_name"] = field
        return fields

    def get_created_by_name(self, obj) -> str | None:
        """Return a human-readable name for ``created_by``."""
        # For staff readers only: a customer reads their own documents through
        # the same serializer, and the fallback is the staff member's login address.
        request = self.context.get("request")
        if request is None or not has_any_role(request, *IsStaff.required_roles):
            return None
        user = obj.created_by
        if not user:
            return None
        return user.get_full_name() or user.username


class ShareArticleResolutionMixin:
    """Adds ``share_article_name`` + ``organic_status`` to a line-item content
    serializer (Invoice / DeliveryNote), resolving through the line's ``offer``
    when ``share_article`` isn't set directly.

    ``organic_status`` is the EU 2018/848 disclosure: the PDF appends "*" (organic)
    or "**" (in transition) to the article name and prints a footer block
    referencing ``Tenant.organic_control_number`` iff any line carries one of
    those marks. Injected via ``get_fields()`` for the same metaclass reason as
    ``LinePricingFieldsMixin``.
    """

    def get_fields(self):
        fields = super().get_fields()
        for name in ("share_article_name", "organic_status"):
            field = serializers.SerializerMethodField()
            field.bind(name, self)
            field.parent = self
            fields[name] = field
        return fields

    def get_share_article_name(self, obj) -> str | None:
        """Get share article name from direct relation or through offer."""
        if obj.share_article:
            return obj.share_article.name
        if obj.offer:
            return obj.offer.share_article.name
        return None

    def get_organic_status(self, obj) -> str | None:
        if obj.share_article:
            return obj.share_article.organic_status
        if obj.offer:
            return obj.offer.share_article.organic_status
        return None


class StorageFieldsMixin:
    """
    Mixin to add dynamic storage fields functionality to serializers.
    example: storage_xkdiealkyi
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._add_storage_fields()

    def _active_storages(self) -> list:
        """Active Storage rows, fetched once per serializer instance.

        DRF's list serializer reuses ONE child instance for every row, so
        memoizing here evaluates ``Storage.objects.filter(is_active=True)``
        once per response instead of once per row.
        Tenant-safe: a serializer instance only ever serves one request /
        schema.

        Defensive against being instantiated outside a tenant context (e.g.
        drf-spectacular schema generation on the public schema, where the
        Storage table is unreachable) — returns ``[]`` so the dynamic fields
        are simply skipped.
        """
        cached = getattr(self, "_active_storages_cache", None)
        if cached is None:
            from django.db import DatabaseError

            from ..models.basics import Storage

            try:
                cached = list(Storage.objects.filter(is_active=True))
            except DatabaseError:
                cached = []
            self._active_storages_cache = cached
        return cached

    def _add_storage_fields(self):
        """Add a boolean field per active storage (e.g. ``storage_<id>``)."""
        for storage in self._active_storages():
            field_name = f"storage_{storage.id}"
            self.fields[field_name] = serializers.BooleanField(
                required=False, default=False
            )

    def to_representation(self, instance):
        """
        Convert model instance to dictionary representation.
        Handles both dict data and model instances.
        """
        if isinstance(instance, dict):
            # Data is already a dictionary (from summary method)
            return instance
        else:
            # Data is a model instance, use default serialization
            data = super().to_representation(instance)

            # Add storage fields (active storages cached for the whole list).
            storage_fields = build_storage_fields(
                instance, active_storages=self._active_storages()
            )
            data.update(storage_fields)

            return data

    def to_internal_value(self, data):
        """
        Handle incoming data with storage fields.
        """
        # Let the parent handle the basic validation
        validated_data = super().to_internal_value(data)

        # Add storage fields using utility function
        storage_fields = extract_storage_fields_from_data(
            data, active_storages=self._active_storages()
        )
        validated_data.update(storage_fields)

        return validated_data


# Refuses a write that would break one of the model's unique constraints with
# that constraint's own coded error, instead of DRF's generic unique-together
# message (which names the raw fields) or the database's IntegrityError.
#
# ``UNIQUE_CONSTRAINT_ERRORS`` maps a constraint name to its error class and
# message. The check is the constraint's own ``validate()``, so its fields,
# condition and NULL handling are the database's. Set ``Meta.validators = []``
# alongside, or DRF adds its generic check first. A constraint on exactly one
# field names that field in the error.
#
# A ``storage_<id>`` flag set to true moves the row to that storage, as
# ``GenericDocumentationService`` does when it saves, so the check runs against
# the storage the row will land on.
#
# A comment, not a docstring: drf-spectacular describes a serializer's schema
# component with the first docstring in its MRO, and this mixin comes first.
class UniqueConstraintErrorsMixin:
    UNIQUE_CONSTRAINT_ERRORS: ClassVar[dict[str, tuple[type[JasminError], str]]] = {}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        model = self.Meta.model
        constraints = {
            constraint.name: constraint for constraint in model._meta.constraints
        }
        candidate = self._unique_candidate(model, attrs)
        for name, (error_class, message) in self.UNIQUE_CONSTRAINT_ERRORS.items():
            constraint = constraints[name]
            try:
                constraint.validate(model, candidate)
            except DjangoValidationError:
                fields: tuple[str, ...] = getattr(constraint, "fields", ())
                raise error_class(
                    message,
                    field=fields[0] if len(fields) == 1 else None,
                    details={"non_field_errors": [message]},
                ) from None
        return attrs

    def _unique_candidate(self, model, attrs):
        """The row as it would be saved: the stored row (or a new one) with the
        validated values on top."""
        instance = getattr(self, "instance", None)
        candidate = copy.copy(instance) if instance is not None else model()
        for field in model._meta.concrete_fields:
            if field.name in attrs:
                setattr(candidate, field.name, attrs[field.name])
        storage_id = extract_selected_storage_id(attrs)
        if storage_id:
            candidate.storage_id = storage_id
        return candidate


# Shared DIFF_FIELDS sets for DifferenceTrackingMixin subclasses (the reseller
# invoice + delivery-note content serializers). One home so a field added to a
# document type's diff can't be silently skipped on its twin.
ARTICLE_DIFF_FIELDS = ["amount", "price_per_unit", "rabatt", "unit", "size"]
CRATE_DIFF_FIELDS = ["amount", "price_per_unit", "rabatt"]


@extend_schema_field(OpenApiTypes.BOOL)
class DiffersField(serializers.Field):
    """``<field>_differs``: whether the row's ``model_field`` moved away from
    its snapshot. Read from the parent ``DifferenceTrackingMixin``."""

    def __init__(self, model_field: str):
        self.model_field = model_field
        super().__init__(source="*", read_only=True)

    def to_representation(self, value):
        return self.parent._differs(value, self.model_field)


# Snapshot value is Decimal/int/str/None — DRF coerces all of these to string
# on the JSON wire, so the schema calls it a string.
@extend_schema_field(OpenApiTypes.STR)
class OriginalField(serializers.Field):
    """``original_<field>``: the snapshot of ``model_field``. Read from the
    parent ``DifferenceTrackingMixin``."""

    def __init__(self, model_field: str):
        self.model_field = model_field
        super().__init__(source="*", read_only=True)

    def to_representation(self, value):
        return self.parent._original(value, self.model_field)


class DifferenceTrackingMixin:
    """Expose ``<field>_differs`` and ``original_<field>`` for each of
    ``DIFF_FIELDS``.

    Reads the snapshot of the upstream value from the model's local
    ``source_<field>`` column. Pure local field comparison — no FK
    traversal, no N+1 queries.

    Diff is auto-skipped when :meth:`_diff_disabled` returns True. Default
    impl returns ``True`` for stornos and corrections (negated/adjusted
    amounts make the comparison meaningless).
    """

    DIFF_FIELDS: list[str]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for model_field in self.DIFF_FIELDS:
            self.fields[f"{model_field}_differs"] = DiffersField(model_field)
            self.fields[f"original_{model_field}"] = OriginalField(model_field)

    # -- override hooks ----------------------------------------------------
    def _diff_disabled(self, obj) -> bool:
        """Return True to skip the entire diff for this row.

        Default rule: invoice rows belonging to a storno or correction
        document — their amounts are negated/adjusted, so comparing them to
        the original delivery-note row is misleading.
        """
        invoice = getattr(obj, "invoice", None)
        if invoice and invoice.document_type in (
            "storno",
            "correction",
        ):
            return True
        return False

    # -- internals ---------------------------------------------------------
    def _source_attr(self, obj, model_field: str):
        # ``DIFF_FIELDS`` is paired with matching ``source_<field>``
        # snapshot columns on the model (see ``SourceSnapshotMixin``).
        # No safety default: a ``DIFF_FIELDS`` entry without its source
        # column should raise here, not silently report "no diff".
        return getattr(obj, f"source_{model_field}")

    def _differs(self, obj, model_field: str) -> bool:
        if self._diff_disabled(obj):
            return False
        source = self._source_attr(obj, model_field)
        if source is None:
            return False
        # ``model_field`` is the live attribute paired with the
        # snapshot; it MUST exist on the model — raise on typo rather
        # than silently flag every row as "differs".
        return getattr(obj, model_field) != source

    def _original(self, obj, model_field: str):
        if self._diff_disabled(obj):
            return None
        # Return the raw snapshot value; the JSON serializer handles type
        # coercion (Decimal → str, int → number, etc.). The frontend wraps
        # the value in ``String(...)`` for display either way.
        return self._source_attr(obj, model_field)


class ContactFieldsSerializer(serializers.ModelSerializer):
    """The ``ContactEntity`` fields a reseller or a delivery station carries
    flat in its own payload, derived from the model like any other serializer's
    fields: validators, lengths, nullability and requiredness included."""

    class Meta:
        model = ContactEntity
        exclude = ("id", "user")


class DynamicContactFieldsMixin:
    """
    Mixin to add the ``ContactFieldsSerializer`` fields to a serializer, flat.

    Usage:
        class MySerializer(DynamicContactFieldsMixin, serializers.ModelSerializer):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._add_contact_fields(required_from_model=True)
    """

    contact_field_names: tuple[str, ...] = ()

    if TYPE_CHECKING:

        @property
        def fields(self) -> BindingDict: ...

    def _add_contact_fields(self, *, required_from_model: bool) -> None:
        """Add the contact fields, each as required as the model makes it when
        ``required_from_model``, else all optional."""
        contact_fields = ContactFieldsSerializer().fields
        self.contact_field_names = tuple(contact_fields)
        for name, field in contact_fields.items():
            # An unbound copy, built from the same arguments.
            field = copy.deepcopy(field)
            if not required_from_model:
                field.required = False
            self.fields[name] = field

        # The model's ``contact`` FK is never written directly by the client —
        # it's built from the flattened fields above by the create/update
        # service, which assigns ``validated_data["contact"]`` itself. Mark it
        # read-only so a NON-NULL FK (e.g. ``Reseller.contact`` = PROTECT) does
        # not become a required write field that rejects the flattened-field
        # payload with "contact: this field is required".
        if "contact" in self.fields:
            self.fields["contact"] = serializers.PrimaryKeyRelatedField(
                read_only=True, allow_null=True
            )
