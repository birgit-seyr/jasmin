import { Card, Col, Row, Typography } from "antd";
import type { TFunction } from "i18next";
import { type ReactNode, useMemo } from "react";
import { useTranslation } from "react-i18next";

import PaymentCyclesCard from "@features/configuration/components/PaymentCyclesCard";
import SettingsPage from "@features/configuration/components/SettingsPage";
import { SettingsCategory } from "@features/configuration/components/SettingsRenderer";
import TenantSettingField, {
  type TenantFieldSetting,
} from "@features/configuration/components/TenantSettingField";
import { useTenant } from "@hooks/index";
import { checkBic, checkIban, formatIbanError } from "@shared/utils/iban";

/** The farm's IBAN, for the direct debits and the resellers' invoices, or for
 *  the invoices alone where there are no members to collect from. */
const ibanSetting = (
  t: TFunction,
  invoicesOnly: boolean,
): TenantFieldSetting => ({
  key: "iban",
  label: t("tenant.organization.iban"),
  description: invoicesOnly
    ? t("tenant.bank_account.iban_desc")
    : t("tenant.organization.iban_desc"),
  type: "input",
  // ISO 13616 mod-97 + country-length check. Mirrors the backend
  // ``IBANValidator`` so the office gets immediate feedback instead of seeing
  // a save failure later. Empty values pass through (the field is
  // ``blank=True`` on the model; "must be present" only applies at SEPA-export
  // time and is checked there).
  validate: (value: string) => {
    const result = checkIban(value);
    if (result.valid) return null;
    return formatIbanError(result.reasons, t);
  },
});

/** The BIC of the farm's bank (not the members'). The ``sepaxml`` library
 *  requires it in its config even though pain.008.001.02 marks the field as
 *  optional; the resellers' invoices print it with the IBAN. */
const bicSetting = (
  t: TFunction,
  invoicesOnly: boolean,
): TenantFieldSetting => ({
  key: "sepa_creditor_bic",
  label: t("tenant.organization.sepa_creditor_bic"),
  description: invoicesOnly
    ? t("tenant.bank_account.bic_desc")
    : t("tenant.organization.sepa_creditor_bic_desc"),
  type: "input",
  maxLength: 11,
  // Same XSD pattern the pain.008 export enforces — flags an invalid BIC at
  // entry instead of failing the whole batch export later. Empty passes
  // (checked at export, like IBAN).
  validate: (value: string) =>
    checkBic(value).valid
      ? null
      : t("tenant.organization.sepa_creditor_bic_invalid"),
});

const sepaSettings = (t: TFunction): TenantFieldSetting[] => [
  ibanSetting(t, false),
  {
    // Creditor identifier issued to the organization by the
    // member bank (one per Genossenschaft). Format is
    // country-code + 2 check digits + 3-char business code +
    // identifier, e.g. ``DE98ZZZ09999999999``. Stamped into
    // every pain.008 file's ``CdtrSchmeId`` block — without
    // it the bank rejects the entire batch.
    key: "sepa_creditor_id",
    label: t("tenant.organization.sepa_creditor_id"),
    description: t("tenant.organization.sepa_creditor_id_desc"),
    type: "input",
    maxLength: 35,
  },
  {
    // Stamped into ``InitgPty/Nm`` and the creditor block of
    // every pain.008 file. ISO 20022 caps the field at 70
    // chars; longer names get truncated by the export.
    key: "sepa_creditor_name",
    label: t("tenant.organization.sepa_creditor_name"),
    description: t("tenant.organization.sepa_creditor_name_desc"),
    type: "input",
    maxLength: 70,
  },
  bicSetting(t, false),
  {
    // Rendered into every pain.008 file's ``Ustrd`` — the text the
    // member sees on their bank statement. The custom editor
    // surfaces placeholder chips + a live preview.
    key: "sepa_remittance_template",
    label: t("tenant.organization.sepa_remittance_template"),
    description: t("tenant.organization.sepa_remittance_template_desc"),
    type: "remittance_template",
    maxLength: 140,
  },
];

/** A card of the page for fields kept on the tenant, which save themselves;
 *  ``children`` follow them as further rows. */
function TenantFieldsCard({
  title,
  description,
  settings,
  children,
}: {
  title: string;
  description?: string;
  settings: TenantFieldSetting[];
  children?: ReactNode;
}) {
  return (
    <Card
      title={title}
      className="settings-card-header page-narrow"
      styles={{ body: { padding: "16px" } }}
    >
      {description && (
        <div className="mb-12">
          <Typography.Text type="secondary">{description}</Typography.Text>
        </div>
      )}
      <Row gutter={[12, 12]}>
        {settings.map((setting) => (
          <Col span={24} key={setting.key}>
            <TenantSettingField setting={setting} />
          </Col>
        ))}
        {children}
      </Row>
    </Card>
  );
}

export default function ConfigurationPayments() {
  const { t } = useTranslation();
  // A farm that imports its weekly share amounts collects nothing from
  // members; it reaches this page only for the bank account its resellers'
  // invoices print.
  const { getSetting } = useTenant();
  const weeklyUpload = Boolean(getSetting("uploads_weekly_share_amount", false));

  const settingsConfig = useMemo<SettingsCategory[]>(
    () =>
      weeklyUpload
        ? []
        : [
            {
              category: "billing_strategy",
              title: t("settings.payments.strategy.title"),
              description: t("settings.payments.strategy.description"),
              settings: [
                {
                  key: "billing_strategy",
                  label: t("settings.payments.billing_strategy"),
                  description: t("settings.payments.billing_strategy_desc"),
                  type: "select",
                  options: [
                    {
                      value: "EXACT_PER_PERIOD",
                      label: t("settings.payments.strategy_exact"),
                    },
                    {
                      // SMOOTHED is temporarily withdrawn: when a cancellation / joker
                      // / opt-out shrinks a term total below already-locked charges it
                      // over-collects, and there is no refund/credit model to settle
                      // the money owed back yet. Kept visible (greyed) so the option
                      // isn't silently lost, but unselectable until that lands.
                      value: "SMOOTHED",
                      label: t("settings.payments.strategy_smoothed_disabled"),
                      disabled: true,
                    },
                  ],
                  defaultValue: "EXACT_PER_PERIOD",
                },

                {
                  key: "allows_solidarity_pricing",
                  label: t("settings.payments.allows_solidarity_pricing"),
                  description: t(
                    "settings.payments.allows_solidarity_pricing_desc",
                  ),
                  type: "checkbox",
                  defaultValue: false,
                },
                {
                  key: "requires_paper_signature_for_sepa_mandate",
                  label: t(
                    "settings.payments.requires_paper_signature_for_sepa_mandate",
                  ),
                  description: t(
                    "settings.payments.requires_paper_signature_for_sepa_mandate_desc",
                  ),
                  type: "checkbox",
                  defaultValue: false,
                },
              ],
            },

            {
              category: "billing_due",
              title: t("settings.payments.due.title"),
              settings: [
                {
                  key: "billing_due_day_of_month",
                  label: t("settings.payments.due_day"),
                  description: t("settings.payments.due_day_desc"),
                  type: "number",
                  defaultValue: 1,
                  min: 1,
                  max: 28,
                },
              ],
            },
          ],
    [t, weeklyUpload],
  );

  return (
    <SettingsPage
      title={t("configuration.payments")}
      settingsConfig={settingsConfig}
      extraAfter={({ renderSetting }) =>
        weeklyUpload ? (
          <TenantFieldsCard
            title={t("tenant.bank_account.title")}
            settings={[ibanSetting(t, true), bicSetting(t, true)]}
          />
        ) : (
          <>
            <TenantFieldsCard
              title={t("tenant.sepa.title")}
              description={t("tenant.sepa.description")}
              settings={sepaSettings(t)}
            >
              <Col span={24}>
                <div className="settings-item">
                  {renderSetting({
                    key: "sepa_collection_day_of_month",
                    label: t("settings.payments.sepa_collection_day"),
                    description: t("settings.payments.sepa_collection_day_desc"),
                    type: "number",
                    defaultValue: 5,
                    min: 1,
                    max: 28,
                  })}
                </div>
              </Col>
            </TenantFieldsCard>
            <PaymentCyclesCard />
          </>
        )
      }
    />
  );
}
