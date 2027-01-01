"""Super-admin endpoints for the operational checklist.

URL surface (registered via ``DefaultRouter`` in ``urls.py``):

    GET   /ops-checklist/                       — list every item
    POST  /ops-checklist/<pk>/mark-done/        — append a run, returns the
                                                  refreshed item
    POST  /ops-checklist/<pk>/run-rotation/     — dispatch a rotation by the
                                                  item's ``kind``. Returns
                                                  generated secret +
                                                  instructions for the
                                                  operator. NEVER logs the
                                                  generated secret value;
                                                  only the rotation event.

Marking an item done is the user-driven mutation; ``run-rotation`` is
the more involved one — see ``apps/shared/super_admin/services/rotation.py``
for the per-kind implementations.

Items are seeded and added by migrations; nothing here creates or deletes
them.
"""

from __future__ import annotations

import logging
from typing import Any

from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import ViewSet

from apps.shared.query_params import parse_body_bool
from apps.shared.request_utils import body
from core.errors import BadRequestError, NotFoundError
from core.serializers import ErrorResponseSerializer

from .models import OpsChecklistItem, OpsChecklistRun
from .permissions import IsSuperAdmin, super_admin_user
from .serializers import (
    OpsChecklistItemSerializer,
    OpsChecklistMarkDoneRequestSerializer,
    RunRotationResponseSerializer,
)
from .services.rotation import (
    DISPATCHABLE_KINDS,
    UnknownRotationKind,
    rotate,
)
from .views.authentication import SuperAdminJWTAuthentication

logger = logging.getLogger("super_admin")


def _serialize_item(item: OpsChecklistItem) -> dict[str, Any]:
    # Prefer the prefetched, pre-ordered runs (list view) so we resolve the
    # last run + its ``completed_by`` without a per-row query; fall back to the
    # property for callers that didn't prefetch (``mark_done`` returns a single
    # freshly-fetched item). Resolve ONCE and thread it into next_due/overdue.
    ordered = getattr(item, "_ordered_runs", None)
    last = (ordered[0] if ordered else None) if ordered is not None else item.last_run
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "description": item.description,
        "interval_days": item.interval_days,
        "is_active": item.is_active,
        "created_at": item.created_at,
        "last_run": (
            {
                "id": last.id,
                "completed_at": last.completed_at,
                "completed_by_email": (
                    last.completed_by.email if last.completed_by else None
                ),
                "notes": last.notes,
            }
            if last is not None
            else None
        ),
        "next_due_at": item.next_due_at_for(last),
        "is_overdue": item.is_overdue_for(last),
    }


def _get_checklist_item(pk: str | None) -> OpsChecklistItem:
    """Resolve a checklist item by its id, or raise the documented 404.

    ``pk`` arrives from the URL as a string while the model has an integer
    primary key, and Django validates the int on ``filter()`` too — so a
    non-numeric id raises ValueError before any row is looked at. Coerce it
    here: an id that cannot name a row is "no such item", not a server error.
    """
    if pk is None:
        raise NotFoundError("Checklist item not found.")
    try:
        item_id = int(pk)
    except ValueError:
        raise NotFoundError("Checklist item not found.") from None
    item = OpsChecklistItem.objects.filter(pk=item_id).first()
    if item is None:
        raise NotFoundError("Checklist item not found.")
    return item


class OpsChecklistViewSet(ViewSet):
    """Super-admin ops checklist."""

    authentication_classes = [SuperAdminJWTAuthentication]
    permission_classes = [IsSuperAdmin]

    # Step-up gate on the destructive action. ``run_rotation`` dispatches
    # secret / DB-password / Bunny-token regeneration and the mass
    # email-credential clear (``rotate_email_creds`` wipes every tenant's
    # stored SMTP password + flips is_verified=False platform-wide). That's
    # exactly the blast radius a stolen super-admin session must NOT be able
    # to fire without a fresh password re-confirmation — same gate as
    # ``TenantManagementViewSet``.
    _STEP_UP_ACTIONS = frozenset({"run_rotation"})

    def get_permissions(self):
        from apps.accounts.permissions import RequiresStepUp

        perms = super().get_permissions()
        if self.action in self._STEP_UP_ACTIONS:
            return [*perms, RequiresStepUp()]
        return perms

    @extend_schema(
        tags=["super-admin"],
        responses={
            200: OpsChecklistItemSerializer(many=True),
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
        description=(
            "List every operational checklist item with its computed "
            "``next_due_at`` and ``is_overdue`` flag. Use ``mark-done`` "
            "to append a completion."
        ),
    )
    def list(self, request: Request) -> Response:
        # Prefetch each item's runs newest-first into ``_ordered_runs`` with
        # ``completed_by`` joined, so ``_serialize_item`` reads last-run +
        # next-due + overdue from memory — one query for all runs instead of
        # ~4 per row.
        items = OpsChecklistItem.objects.prefetch_related(
            Prefetch(
                "runs",
                queryset=OpsChecklistRun.objects.order_by(
                    "-completed_at"
                ).select_related("completed_by"),
                to_attr="_ordered_runs",
            )
        ).all()
        return Response([_serialize_item(i) for i in items])

    @extend_schema(
        tags=["super-admin"],
        request=OpsChecklistMarkDoneRequestSerializer,
        responses={
            200: OpsChecklistItemSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
        description=(
            "Append an ``OpsChecklistRun`` for this item. The run records "
            "the calling super-admin, the timestamp, and any notes you "
            "want to keep for future-you. Returns the refreshed item with "
            "the new ``last_run`` + recomputed ``next_due_at``."
        ),
    )
    @action(detail=True, methods=["post"], url_path="mark-done")
    def mark_done(self, request: Request, pk: str | None = None) -> Response:
        item = _get_checklist_item(pk)

        serializer = OpsChecklistMarkDoneRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        notes = serializer.validated_data["notes"].strip()
        actor = super_admin_user(request)
        run = OpsChecklistRun.objects.create(
            item=item,
            completed_by=actor,
            notes=notes,
        )
        logger.info(
            "ops.checklist.marked_done item=%s actor=%s run=%s",
            item.kind,
            actor.email,
            run.id,
        )
        item.refresh_from_db()
        return Response(_serialize_item(item))

    @extend_schema(
        tags=["super-admin"],
        request=inline_serializer(
            name="RunRotationRequest",
            fields={
                "dry_run": drf_serializers.BooleanField(required=False, default=False),
            },
        ),
        responses={
            200: RunRotationResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
        description=(
            "Dispatch the rotation matching this item's ``kind``. The four "
            "supported kinds are ``rotate_django_secret``, "
            "``rotate_db_password``, ``rotate_bunny_token``, "
            "``rotate_email_creds``. The fifth declared rotation, "
            "``rotate_field_encryption``, has its own dedicated management "
            "command (chunked over many rows) and is NOT served here.\n\n"
            "Returns a body shaped:\n\n"
            "    {\n"
            '        "kind": "rotate_django_secret",\n'
            '        "generated_secret": "abc...xyz",  # may be null\n'
            '        "instructions": "1. Copy the key...",\n'
            '        "items_affected": 0,\n'
            '        "extras": {...}\n'
            "    }\n\n"
            "The ``generated_secret`` is returned exactly once — the caller "
            "MUST show it to the operator + drop it. We never log the "
            "value, only the rotation event."
        ),
    )
    @action(detail=True, methods=["post"], url_path="run-rotation")
    def run_rotation(self, request: Request, pk: str | None = None) -> Response:
        item = _get_checklist_item(pk)
        if item.kind not in DISPATCHABLE_KINDS:
            raise BadRequestError(
                f"This checklist item's kind ({item.kind!r}) is "
                "not a runnable rotation. Use mark-done instead, "
                "or run the dedicated management command for "
                "kinds like rotate_field_encryption."
            )

        # ``dry_run`` only matters for ``rotate_email_creds``; the
        # secret-generators are side-effect-free anyway.
        dry_run = parse_body_bool(body(request), "dry_run")

        try:
            result = rotate(item.kind, dry_run=dry_run)
        except UnknownRotationKind:
            # ``DISPATCHABLE_KINDS`` guard above should have caught this;
            # belt-and-suspenders.
            raise BadRequestError(f"Unknown rotation kind: {item.kind!r}") from None

        # Event-only logging — NEVER include ``result.generated_secret``
        # in any log line. We're rotating because the old credential is
        # compromised or stale; leaking the new one into a log file
        # would defeat the rotation.
        logger.info(
            "ops.rotation.executed kind=%s actor=%s dry_run=%s items_affected=%s",
            item.kind,
            super_admin_user(request).email,
            dry_run,
            result.items_affected,
        )
        return Response(
            {
                "kind": result.kind,
                "generated_secret": result.generated_secret,
                "instructions": result.instructions,
                "items_affected": result.items_affected,
                "extras": result.extras,
            }
        )
