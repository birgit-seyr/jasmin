"""Serializers of the deletion requests: the office's inbox and its erase
endpoints, the deletion log, the requester's own status, and the dry-run
preview.

They exist to give drf-spectacular / orval a typed row shape — without them
the views would have to use ``inline_serializer(... DictField())`` and the
frontend would lose all per-field types.
"""

from __future__ import annotations

from rest_framework import serializers

from ..models import OFFICE_DELETION_CHANNELS
from ..services.retention import RetentionBlockerCode


class RetentionBlockerSerializer(serializers.Serializer):
    """A retention obligation that still blocks an erasure, and how many
    records hold it: coop share rows, running subscriptions, charges still
    owed or unpaid invoices."""

    code = serializers.ChoiceField(choices=RetentionBlockerCode.choices)
    count = serializers.IntegerField()


class AdminPendingDeletionSerializer(serializers.Serializer):
    """One pending-deletion row for the admin inbox."""

    id = serializers.CharField()
    # Empty when the office filed the request for someone without an email.
    requested_email = serializers.CharField(allow_blank=True)
    # Who the request is about: the member or reseller name the office
    # knows them by, else the requested email.
    subject_label = serializers.CharField()
    member_id = serializers.CharField(allow_null=True)
    reseller_id = serializers.CharField(allow_null=True)
    # How the subject asked; ``self_service`` unless the office filed it.
    channel = serializers.CharField()
    requested_at = serializers.DateTimeField()
    due_on = serializers.DateField(
        help_text=(
            "Last day to approve or reject the request: one month after it "
            "was made (Art. 12(3) GDPR)."
        )
    )
    email_confirmed_at = serializers.DateTimeField(allow_null=True)
    current_user_email = serializers.EmailField(allow_null=True)
    # The retention obligations blocking this request right now, as English
    # sentences and coded — empty = ready to approve.
    blockers = serializers.ListField(child=serializers.CharField())
    blocker_codes = RetentionBlockerSerializer(many=True)


class AdminPendingDeletionListSerializer(serializers.Serializer):
    """Envelope for ``gdpr_admin_pending_deletions_view``. Kept as
    ``{pending: [...]}`` (not a bare list) for symmetry with the
    existing deletion-log endpoint and to leave room for top-level
    metadata later (e.g. ``oldest_requested_at``)."""

    pending = AdminPendingDeletionSerializer(many=True)


class AdminDecidedDeletionSerializer(serializers.Serializer):
    """One decided-deletion row (REJECTED / EXECUTED / CANCELLED /
    EXPIRED). The list endpoint paginates via
    ``OptionalLimitOffsetPagination`` so this is the row schema; the
    paginator wraps in ``{count, results}`` at runtime."""

    id = serializers.CharField()
    state = serializers.CharField()
    requested_email = serializers.CharField(allow_blank=True)
    channel = serializers.CharField()
    requested_at = serializers.DateTimeField()
    # NULL for cancelled / expired (those rows were never reviewed
    # by an admin); set to ``executed_at`` for executions and
    # ``admin_confirmed_at`` for rejections.
    decided_at = serializers.DateTimeField(allow_null=True)
    decided_by_email = serializers.EmailField(allow_null=True)
    rejection_reason = serializers.CharField(allow_null=True)


class AdminFileDeletionRequestSerializer(serializers.Serializer):
    """Body of the office endpoints that erase a member or reseller: how the
    person asked."""

    channel = serializers.ChoiceField(choices=OFFICE_DELETION_CHANNELS)


class AdminFiledDeletionSerializer(serializers.Serializer):
    """The deletion request an office endpoint filed, and the state it
    reached: ``executed``, or ``pending_admin`` when retention obligations
    still block it (the response is then a 409 naming them)."""

    request_id = serializers.CharField()
    state = serializers.CharField()
    contact_kept_for_station = serializers.BooleanField(
        help_text=(
            "A delivery station runs on the reseller's contact: the erasure "
            "left it in place and cleared only its order email address."
        )
    )


class DeletionLogEntrySerializer(serializers.Serializer):
    """One ``apps.gdpr.models.DeletionLog`` row — the append-only
    record of executed personal-data deletions (kept so deletions
    can be replayed if a database backup is restored)."""

    id = serializers.CharField()
    user_email = serializers.CharField(allow_blank=True)
    deleted_at = serializers.DateTimeField()
    description = serializers.CharField(allow_blank=True, allow_null=True)


class DeletionLogListSerializer(serializers.Serializer):
    """Envelope for ``gdpr_deletion_log_view`` — ``{deletions: [...]}``,
    symmetric with the ``{pending: [...]}`` envelope above."""

    deletions = DeletionLogEntrySerializer(many=True)


class MyDeletionStatusSerializer(serializers.Serializer):
    """User-facing "what's the state of my deletion request?" payload.
    All fields nullable so the same shape works for "never lodged" and
    "has a decided/in-flight request"."""

    state = serializers.CharField(allow_null=True)
    requested_at = serializers.DateTimeField(allow_null=True)
    admin_confirmed_at = serializers.DateTimeField(allow_null=True)
    admin_rejection_reason = serializers.CharField(allow_null=True)


# ---------------------------------------------------------------------------
# Deletion preview (dry-run).
# ---------------------------------------------------------------------------


class PreviewFieldSerializer(serializers.Serializer):
    """One field a deletion would scrub, with its classification action
    (``pii_immediate`` / ``tombstone``) and a human "what it becomes"."""

    field = serializers.CharField()
    action = serializers.CharField()
    becomes = serializers.CharField()


class PreviewModelSerializer(serializers.Serializer):
    """One model a deletion would touch: its ``_meta.label``, how many rows
    change, and the field-level scrub list. Named ``scrubbed_fields`` (not
    ``fields``) to avoid shadowing DRF's internal ``Serializer.fields``."""

    model = serializers.CharField()
    row_count = serializers.IntegerField()
    scrubbed_fields = PreviewFieldSerializer(many=True)


class PreviewSideChannelSerializer(serializers.Serializer):
    """A non-field-classified scrub the deletion also performs (auditlog diffs,
    axes login records, on-disk SEPA / reseller-document exports)."""

    target = serializers.CharField()
    description = serializers.CharField()


class DeletionPreviewSerializer(serializers.Serializer):
    """Dry-run of what an Art-17 deletion would do to a subject — persona,
    retention blockers and the per-model field list — without writing.
    Built by :meth:`apps.gdpr.services.GDPRService.preview_subject_deletion`;
    ``user_id`` is empty for a member or reseller without a login."""

    user_id = serializers.CharField()
    user_email = serializers.CharField()
    persona = serializers.CharField()
    has_member = serializers.BooleanField()
    has_reseller = serializers.BooleanField()
    contact_kept_for_station = serializers.BooleanField(
        help_text=(
            "A delivery station runs on the reseller's contact: the erasure "
            "leaves it in place and clears only its order email address."
        )
    )
    can_anonymize_now = serializers.BooleanField()
    retention_blocks = serializers.ListField(
        child=serializers.CharField(), allow_empty=True
    )
    retention_block_codes = RetentionBlockerSerializer(many=True)
    model_count = serializers.IntegerField()
    field_count = serializers.IntegerField()
    models = PreviewModelSerializer(many=True)
    side_channels = PreviewSideChannelSerializer(many=True)
