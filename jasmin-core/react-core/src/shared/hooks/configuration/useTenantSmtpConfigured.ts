import { useTenantsEmailConfigList } from "@shared/api/generated/tenants/tenants";

/**
 * Whether the tenant has an SMTP host of its own. Without one the server sends
 * no tenant email and refuses the office actions whose only purpose is one (an
 * invitation, a waiting-list spot offer), so pages disable those actions and
 * say why. ``undefined`` until the email settings have loaded.
 */
export function useTenantSmtpConfigured(): boolean | undefined {
  const { data: emailConfig, isSuccess } = useTenantsEmailConfigList();
  if (!isSuccess) return undefined;
  return Boolean(emailConfig.smtp_host?.trim());
}
