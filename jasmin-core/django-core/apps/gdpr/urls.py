from django.urls import path

from . import office_request_views, views

urlpatterns = [
    path("my-data/", views.gdpr_my_data_view, name="gdpr-my-data"),
    path(
        "my-data/export/",
        views.gdpr_my_data_export_view,
        name="gdpr-my-data-export",
    ),
    path(
        "my-deletion-status/",
        views.gdpr_my_deletion_status_view,
        name="gdpr-my-deletion-status",
    ),
    # Deletion flow. The request endpoint creates a PENDING request +
    # sends the confirmation email; the confirm endpoint is the link the
    # user clicks; the admin endpoints approve or reject every request.
    path(
        "request-deletion/",
        views.gdpr_request_deletion_view,
        name="gdpr-request-deletion",
    ),
    path(
        "confirm-deletion/<str:token>/",
        views.gdpr_confirm_deletion_view,
        name="gdpr-confirm-deletion",
    ),
    path(
        "admin/pending-deletions/",
        views.gdpr_admin_pending_deletions_view,
        name="gdpr-admin-pending-deletions",
    ),
    path(
        "admin/decided-deletions/",
        views.gdpr_admin_decided_deletions_view,
        name="gdpr-admin-decided-deletions",
    ),
    path(
        "admin/approve-deletion/<str:request_id>/",
        views.gdpr_admin_approve_deletion_view,
        name="gdpr-admin-approve-deletion",
    ),
    path(
        "admin/reject-deletion/<str:request_id>/",
        views.gdpr_admin_reject_deletion_view,
        name="gdpr-admin-reject-deletion",
    ),
    # Dry-run: what would a deletion anonymize for this user (persona +
    # retention blockers + per-model field list), writing nothing.
    path(
        "admin/preview-deletion/<str:user_id>/",
        views.gdpr_admin_preview_deletion_view,
        name="gdpr-admin-preview-deletion",
    ),
    # The same dry-run for the subject of a request waiting for approval,
    # which may be a member or reseller without a login.
    path(
        "admin/pending-deletions/<str:request_id>/preview/",
        views.gdpr_admin_preview_pending_deletion_view,
        name="gdpr-admin-preview-pending-deletion",
    ),
    # Requests handled for a member or reseller (e.g. one without a login, or
    # who wrote a letter), or for a login that belongs to neither. Office +
    # step-up; for a login admin + step-up.
    path(
        "admin/members/<str:member_id>/erase/",
        office_request_views.gdpr_admin_erase_member_view,
        name="gdpr-admin-erase-member",
    ),
    path(
        "admin/resellers/<str:reseller_id>/erase/",
        office_request_views.gdpr_admin_erase_reseller_view,
        name="gdpr-admin-erase-reseller",
    ),
    path(
        "admin/users/<str:user_id>/erase/",
        office_request_views.gdpr_admin_erase_user_view,
        name="gdpr-admin-erase-user",
    ),
    path(
        "admin/members/<str:member_id>/subject-access/",
        office_request_views.gdpr_admin_member_subject_access_view,
        name="gdpr-admin-member-subject-access",
    ),
    path(
        "admin/resellers/<str:reseller_id>/subject-access/",
        office_request_views.gdpr_admin_reseller_subject_access_view,
        name="gdpr-admin-reseller-subject-access",
    ),
    path(
        "admin/users/<str:user_id>/subject-access/",
        office_request_views.gdpr_admin_user_subject_access_view,
        name="gdpr-admin-user-subject-access",
    ),
    path("deletion-log/", views.gdpr_deletion_log_view, name="gdpr-deletion-log"),
    # Art. 30 Record of Processing Activities (VVT) — structured
    # export. See ``apps/gdpr/vvt.py`` for the code-level facts
    # that back it.
    path(
        "processing-activities/",
        views.gdpr_processing_activities_view,
        name="gdpr-processing-activities",
    ),
]
