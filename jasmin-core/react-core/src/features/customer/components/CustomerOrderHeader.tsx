import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import type { Reseller } from "@shared/api/generated/models";
import { useAuth } from "@shared/contexts/AuthContext";
import { useLogoShape, useTenant } from "@hooks/index";
import { ProfileHeader, TenantHeaderLogo } from "@shared/ui";
import type { ProfileHeaderFact } from "@shared/ui";

interface Props {
  reseller: Reseller | undefined;
  logoUrl: string | null | undefined;
}

/** The customer number, while one is set. */
function customerNumberFact(
  reseller: Reseller | undefined,
  t: TFunction,
): ProfileHeaderFact[] {
  if (reseller?.customer_number == null) return [];
  return [
    { label: t("customer.customer_number"), value: reseller.customer_number },
  ];
}

/**
 * The customer page's header, laid out like a letterhead: the farm's logo and
 * name on the left, the customer's name, address and how to reach them line
 * by line on the right, their customer number under it. While the farm's name
 * is still loading, the customer's name stands in for it.
 *
 * The customer's name falls back to the authenticated ``JasminUser`` fields
 * when the linked ``ContactEntity`` hasn't been filled in yet (true for
 * seed-fixture customers and self-service onboardings that go through
 * ``MyCustomerDataView`` lazy provisioning). Editing happens exclusively in
 * the top-right ``UserMenu`` → "Meine Daten" — no page-local edit button.
 */
export default function CustomerOrderHeader({ reseller, logoUrl }: Props) {
  const { t } = useTranslation();
  const { logoShape, logoAspectRatio } = useLogoShape(logoUrl);
  const { tenantName } = useTenant();
  const { user } = useAuth();
  const currentUser = user as {
    first_name?: string;
    last_name?: string;
    email?: string;
  } | null;

  const personName = [reseller?.first_name, reseller?.last_name]
    .filter(Boolean)
    .join(" ");
  const displayName =
    reseller?.company_name ||
    personName ||
    [currentUser?.first_name, currentUser?.last_name]
      .filter(Boolean)
      .join(" ") ||
    currentUser?.email ||
    "";

  // The CUSTOMER's email — the reseller's own contact email, else its linked
  // user's. Never the logged-in user's (an office viewer must not see their own
  // email on a customer's page); no email at all when the customer has none.
  const linkedUserEmail = reseller?.linked_user_info?.email;
  const displayEmail = reseller?.email || linkedUserEmail || undefined;

  return (
    <ProfileHeader
      logo={
        <TenantHeaderLogo
          logoUrl={logoUrl}
          logoShape={logoShape}
          logoAspectRatio={logoAspectRatio}
        />
      }
      title={tenantName || displayName}
      // The contact person follows the company's name.
      addressLines={[
        tenantName ? displayName : null,
        reseller?.company_name ? personName : null,
        reseller?.address,
        [reseller?.zip_code, reseller?.city].filter(Boolean).join(" "),
        displayEmail,
        reseller?.phone,
      ]}
      facts={customerNumberFact(reseller, t)}
    />
  );
}
