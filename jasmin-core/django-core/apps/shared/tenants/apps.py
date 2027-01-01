from django.apps import AppConfig
from django.core import checks


class TenantsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.shared.tenants"
    verbose_name = "Tenants App"

    # Auditlog is NOT wired for Tenant / TenantSettings / Domain /
    # TenantEmailConfig. Putting ``auditlog`` into
    # SHARED_APPS as well as TENANT_APPS (to ``register()``
    # public-schema models here) fails because
    # ``auditlog.LogEntry`` has a hard FK to
    # ``settings.AUTH_USER_MODEL`` (= ``accounts.JasminUser``, which
    # lives in tenant schemas). Creating ``public.auditlog_logentry``
    # therefore breaks with "relation accounts_jasminuser does not
    # exist". A single global ``AUTH_USER_MODEL`` cannot point at
    # both ``JasminUser`` (tenant) and ``SuperAdmin`` (public), so the
    # gap cannot be closed without forking django-auditlog or
    # building a separate audit table for the public schema.
    #
    # Tenant-lifecycle changes are covered by the structured event log
    # instead: the super-admin's ``tenant.created`` / ``tenant.updated`` /
    # ``tenant.admin_created`` / ``user.roles_changed`` lines (``super_admin``
    # logger), a tenant admin's ``tenant.updated`` (``apps.shared.tenants``),
    # and ``email_config.updated`` and ``tenant_settings.sensitive_changed``
    # (``authz``). In a container they go to
    # stdout like every logger, and in production also to the day's log file
    # the backup container copies off-host; on bare metal to auth.log, app.log
    # and security.log respectively.

    def ready(self):
        # Registered here because a host application that embeds jasmin
        # installs this app as well, so the check runs on both.
        from apps.shared.host_capabilities import check_jasmin_host

        checks.register(check_jasmin_host)
