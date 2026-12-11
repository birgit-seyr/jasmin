import { useTranslation } from "react-i18next";
import { PaymentMethodEnum } from "@shared/api/generated/models";
import StatusTag from "./StatusTag";

export interface SepaMandateStatusTagProps {
  /** ``BillingProfile.payment_method`` — SEPA_DD vs. a fallback method. */
  paymentMethod?: string | null;
  /** ``BillingProfile.is_active``. */
  isActive?: boolean | null;
  /** ``BillingProfile.is_sepa_ready`` (== ``SepaMandateStatus.has_active_sepa_mandate``). */
  isSepaReady?: boolean | null;
}

/**
 * Single source of truth for the SEPA-mandate status badge.
 *
 * Both the SEPA-mandates register (rendered from ``BillingProfile`` rows) and
 * the Subscriptions SEPA details modal (rendered from ``mandate_status`` rows) use this,
 * so the same underlying state always shows the same tag. States, in priority
 * order:
 *
 *  - **revoked** (cancelled): a mandate exists but the profile is no longer on
 *    SEPA (Art. 7(3) consent withdrawal switched it to BANK_TRANSFER).
 *  - **inactive** (neutral): the SEPA profile was explicitly deactivated.
 *  - **ready** (success): a complete, usable SEPA mandate.
 *  - **incomplete** (warning): on SEPA + active but missing mandate fields.
 */
export default function SepaMandateStatusTag({
  paymentMethod,
  isActive,
  isSepaReady,
}: SepaMandateStatusTagProps) {
  const { t } = useTranslation();

  if (paymentMethod !== PaymentMethodEnum.SEPA_DD) {
    return <StatusTag state="cancelled">{t("sepa.status_revoked")}</StatusTag>;
  }
  if (!isActive) {
    return <StatusTag state="neutral">{t("sepa.status_inactive")}</StatusTag>;
  }
  if (isSepaReady) {
    return <StatusTag state="success">{t("sepa.status_ready")}</StatusTag>;
  }
  return <StatusTag state="warning">{t("sepa.status_incomplete")}</StatusTag>;
}
