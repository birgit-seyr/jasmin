"""Super-admin view layer.

Submodules:
  - ``auth_views``          — JWT login / refresh / logout flow.
  - ``authentication``      — ``SuperAdminJWTAuthentication`` DRF auth class
                              (used as ``authentication_classes = [...]`` on
                              viewsets; not a "view" despite living here, so
                              it keeps no ``_views`` suffix).

The DRF viewsets live at the super_admin top level: ``viewsets.py``
(TenantManagementViewSet) and ``ops_checklist_viewsets.py``
(OpsChecklistViewSet).

Public re-exports below keep ``from apps.shared.super_admin.views
import <symbol>`` working from outside the package without callers
needing to know the submodule split.
"""

from .auth_views import (
    SuperAdminRefreshToken,
    super_admin_login_view,
    super_admin_logout_view,
    super_admin_token_refresh_view,
)
from .authentication import SuperAdminJWTAuthentication
