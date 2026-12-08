import {
  SettingsCategory,
  SettingsRenderer,
} from "@features/configuration/components/SettingsRenderer";
import TenantFieldCard from "@features/configuration/components/TenantFieldCard";
import { useAutoSave, useCapability, useTenant } from "@hooks/index";
import type { Tenant } from "@shared/api/generated/models";
import { tenantsTenantsPartialUpdate } from "@shared/api/generated/tenants/tenants";
import type { Writable } from "@shared/api/typeHelpers";
import {
  AutoSaveIndicator,
  PictureUploadField,
  usePictureUpload,
  PageHeader,
} from "@shared/ui";
import { notify } from "@shared/utils";
import { checkBic, checkIban } from "@shared/utils/iban";
import {
  resolveMediaUrl,
  withoutTenantFileFields,
} from "./utils/tenantSettingsMapping";
import { Card, Col, Row, Space, Typography } from "antd";
import type { TFunction } from "i18next";
import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

const { Text } = Typography;

/**
 * Local draft of the tenant PATCH payload. Every writable ``Tenant``
 * column is allowed (so the seed + save paths are field-name checked
 * against the generated model); the two upload fields additionally
 * hold a ``File`` while an upload is pending — the API type only knows
 * the stored URL string.
 */
type TenantFormState = Partial<Writable<Omit<Tenant, "logo" | "bio_logo">>> & {
  logo?: File | string | null;
  bio_logo?: File | string | null;
};

/** The twelve months, numbered from 1, as the fiscal year's start. */
const monthOptions = (t: TFunction) => [
  { value: 1, label: t("settings.months.january") },
  { value: 2, label: t("settings.months.february") },
  { value: 3, label: t("settings.months.march") },
  { value: 4, label: t("settings.months.april") },
  { value: 5, label: t("settings.months.may") },
  { value: 6, label: t("settings.months.june") },
  { value: 7, label: t("settings.months.july") },
  { value: 8, label: t("settings.months.august") },
  { value: 9, label: t("settings.months.september") },
  { value: 10, label: t("settings.months.october") },
  { value: 11, label: t("settings.months.november") },
  { value: 12, label: t("settings.months.december") },
];

/** The farm's postal address, as its documents and legal pages print it. */
const addressFields = (t: TFunction): SettingsCategory["settings"] => [
  { key: "address", label: t("tenant.address.address"), type: "input", defaultValue: "" },
  { key: "zip_code", label: t("tenant.address.zip_code"), type: "input", defaultValue: "" },
  { key: "city", label: t("tenant.address.city"), type: "input", defaultValue: "" },
  { key: "country", label: t("tenant.address.country"), type: "input", defaultValue: "" },
];

export default function ConfigurationGeneral() {
  const [tenantData, setTenantData] = useState<TenantFormState>({});
  const [settings, setSettings] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);

  const { t } = useTranslation();
  const { tenant, refreshTenant, getSetting } = useTenant();
  // The reseller documents page holds the order email and the VAT ID.
  const sellsToResellers = Boolean(getSetting("sells_to_resellers", true));
  // The farm's address goes on the reseller documents, the legal notice and
  // the data-protection pages; a host that publishes the latter two itself
  // needs it for resellers alone.
  const offersLegalNotice = useCapability("legal_notice");
  const offersGdpr = useCapability("gdpr");
  const namesTheFarm = sellsToResellers || offersLegalNotice || offersGdpr;
  // A farm that imports its weekly share amounts keeps no members, so none of
  // the members' notices reach its office.
  const sharesImported = Boolean(
    getSetting("uploads_weekly_share_amount", false),
  );

  // The logo goes through the shared multipart picture-upload hook — a
  // separate, immediate PATCH decoupled from the JSON autosave of the scalar
  // fields below.
  const logoPreviewUrl = resolveMediaUrl(tenant?.logo);
  const { uploading: logoUploading, uploadPicture: uploadLogo } =
    usePictureUpload({
      endpoint: `/api/tenants/tenants/${tenant?.id ?? ""}/`,
      fieldName: "logo",
      invalidate: refreshTenant,
      successMessage: t("tenant.files.logo_saved"),
      errorMessage: t("common.error_saving_data"),
    });

  // Memoize configurations
  const tenantFieldsConfig = useMemo<SettingsCategory[]>(
    () => [
      {
        category: "basic_info",
        title: t("tenant.basic_info.title"),
        settings: [
          {
            key: "name",
            label: t("tenant.basic_info.name"),
            type: "input",
            required: true,
            defaultValue: "",
          },
          ...(namesTheFarm ? addressFields(t) : []),
          {
            key: "email",
            label: t("tenant.email"),
            description: [
              sellsToResellers
                ? t("tenant.email_desc")
                : t("tenant.email_desc_without_documents"),
              sharesImported
                ? t("tenant.email_notices_imported_desc")
                : t("tenant.email_notices_desc"),
            ].join(" "),
            type: "input",
            defaultValue: "",
          },
          {
            key: "phone_number",
            label: t("tenant.phone_number"),
            type: "input",
            defaultValue: "",
          },
        ],
      },
      {
        category: "organization",
        title: t("tenant.organization.title"),
        settings: [
          {
            key: "fiscal_year_start_month",
            label: t("tenant.organization.fiscal_year_start_month"),
            description: t("tenant.organization.fiscal_year_start_month_desc"),
            type: "select",
            options: monthOptions(t),
            defaultValue: 1,
          },
        ],
      },
      {
        // Public legal-notice ("Impressum") identity block. These columns
        // live on ``Tenant`` and save through the same autosave PATCH; the
        // public ``PublicLegalNotice`` page reads them (each section hides
        // when its field is blank, so eG-only rows can stay empty).
        category: "legal_notice",
        title: t("tenant.legal_notice.title"),
        description: t("tenant.legal_notice.description"),
        settings: [
          {
            key: "legal_form",
            label: t("tenant.legal_notice.legal_form"),
            description: t("tenant.legal_notice.legal_form_desc"),
            type: "input",
            defaultValue: "",
          },
          {
            key: "register_type",
            label: t("tenant.legal_notice.register_type"),
            description: t("tenant.legal_notice.register_type_desc"),
            type: "input",
            defaultValue: "",
          },
          {
            key: "register_number",
            label: t("tenant.legal_notice.register_number"),
            type: "input",
            defaultValue: "",
          },
          {
            key: "register_court",
            label: t("tenant.legal_notice.register_court"),
            type: "input",
            defaultValue: "",
          },
          {
            key: "legal_representatives",
            label: t("tenant.legal_notice.legal_representatives"),
            description: t("tenant.legal_notice.legal_representatives_desc"),
            type: "input",
            maxLength: 500,
            defaultValue: "",
          },
          {
            key: "supervisory_board",
            label: t("tenant.legal_notice.supervisory_board"),
            description: t("tenant.legal_notice.supervisory_board_desc"),
            type: "input",
            maxLength: 500,
            defaultValue: "",
          },
          {
            key: "content_responsible",
            label: t("tenant.legal_notice.content_responsible"),
            description: t("tenant.legal_notice.content_responsible_desc"),
            type: "input",
            defaultValue: "",
          },
          {
            key: "participates_in_dispute_resolution",
            label: t("tenant.legal_notice.participates_in_dispute_resolution"),
            description: t(
              "tenant.legal_notice.participates_in_dispute_resolution_desc",
            ),
            type: "checkbox",
            defaultValue: false,
          },
          {
            key: "auditing_association",
            label: t("tenant.legal_notice.auditing_association"),
            description: t("tenant.legal_notice.auditing_association_desc"),
            type: "textarea",
            rows: 4,
            defaultValue: "",
          },
          {
            key: "professional_association",
            label: t("tenant.legal_notice.professional_association"),
            description: t("tenant.legal_notice.professional_association_desc"),
            type: "textarea",
            rows: 4,
            defaultValue: "",
          },
          {
            key: "legal_notice_extra_html",
            label: t("tenant.legal_notice.extra_html"),
            description: t("tenant.legal_notice.extra_html_desc"),
            type: "textarea",
            rows: 4,
            defaultValue: "",
          },
        ],
      },
    ],
    [t, namesTheFarm, sellsToResellers, sharesImported],
  );
  // A host application publishes its own legal notice.
  const shownCategories = offersLegalNotice
    ? tenantFieldsConfig
    : tenantFieldsConfig.filter((c) => c.category !== "legal_notice");

  // Sync state from tenant data
  const tenantIdRef = useRef(tenant?.id);
  tenantIdRef.current = tenant?.id;

  useEffect(() => {
    if (!tenant?.id) {
      setLoading(false);
      return;
    }

    // Don't overwrite local changes
    if (hasChanges || saving) return;

    const currentSettings: Record<string, unknown> = {};
    // ``is_active`` is deliberately NOT seeded: it's a read-only column
    // and must not ride along on the PATCH payload.
    const currentTenantData: TenantFormState = {
      name: tenant.name || "",
      address: tenant.address || "",
      zip_code: tenant.zip_code || "",
      city: tenant.city || "",
      country: tenant.country || "",
      fiscal_year_start_month: tenant.fiscal_year_start_month || 1,
      iban: tenant.iban || "",
      sepa_creditor_id: tenant.sepa_creditor_id || "",
      sepa_creditor_name: tenant.sepa_creditor_name || "",
      sepa_creditor_bic: tenant.sepa_creditor_bic || "",
      sepa_remittance_template: tenant.sepa_remittance_template || "",
      phone_number: tenant.phone_number || "",
      email: tenant.email || "",
      website: tenant.website || "",
      // Public legal-notice ("Impressum") identity block
      legal_form: tenant.legal_form || "",
      register_type: tenant.register_type || "",
      register_number: tenant.register_number || "",
      register_court: tenant.register_court || "",
      legal_representatives: tenant.legal_representatives || "",
      supervisory_board: tenant.supervisory_board || "",
      content_responsible: tenant.content_responsible || "",
      participates_in_dispute_resolution:
        tenant.participates_in_dispute_resolution ?? false,
      auditing_association: tenant.auditing_association || "",
      professional_association: tenant.professional_association || "",
      legal_notice_extra_html: tenant.legal_notice_extra_html || "",
    };

    setSettings(currentSettings);
    setTenantData(currentTenantData);
    setLoading(false);
    // Re-seed whenever the tenant OBJECT changes — not just on a different
    // id — so fields that arrive via ``refreshTenantFull`` (auth-gated block)
    // or a sibling-tab save for the SAME tenant are picked up. The
    // ``hasChanges || saving`` guard above still protects in-progress edits.
    // (TenantContext memoizes the value, so this only re-fires on a real data
    // change.) ``hasChanges``/``saving`` are intentionally omitted so merely
    // toggling them never re-seeds over a fresh draft.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-seeds on tenant data, not on draft state
  }, [tenant]);

  // Stable refs for save handler
  const tenantDataRef = useRef(tenantData);
  tenantDataRef.current = tenantData;
  const settingsStateRef = useRef(settings);
  settingsStateRef.current = settings;

  // Save handler — uses refs to avoid depending on tenantData/settings.
  // ``useAutoSave`` owns the ``saving`` / ``hasChanges`` flags so this
  // body only does the actual PATCH; the hook flips the flags around
  // its own ``flush`` call.
  const handleSave = useCallback(async () => {
    const currentTenantId = tenantIdRef.current;
    if (!currentTenantId) return;

    // Don't autosave a half-typed IBAN: the backend IBANValidator 400s on every
    // keystroke (e.g. "DE"), spamming error toasts. The inline field validation
    // already flags it; once it's a valid IBAN (or cleared) the next change
    // triggers a save that succeeds.
    const ibanValue = tenantDataRef.current.iban;
    if (
      typeof ibanValue === "string" &&
      ibanValue.trim() !== "" &&
      !checkIban(ibanValue).valid
    ) {
      return;
    }

    // Same guard for a half-typed creditor BIC: the pain.008 XSD pattern
    // rejects partial input, so don't autosave (and 400) until it's a valid
    // BIC or cleared. The inline field validation already flags it.
    const bicValue = tenantDataRef.current.sepa_creditor_bic;
    if (
      typeof bicValue === "string" &&
      bicValue.trim() !== "" &&
      !checkBic(bicValue).valid
    ) {
      return;
    }

    try {
      const tenantId = String(currentTenantId);
      const currentTenantData = tenantDataRef.current;

      // The upload fields never ride on this JSON PATCH: they are FileFields
      // handled out-of-band by ``usePictureUpload`` (multipart), and a stored
      // URL string must not be re-sent to an ImageField — DRF answers "the
      // submitted data was not a file", so the user gets a 400 on whatever
      // unrelated field they were actually editing. The list is shared, so a
      // new file column can never be forgotten by only one save path.
      const tenantFields = withoutTenantFileFields(currentTenantData);

      await tenantsTenantsPartialUpdate(tenantId, tenantFields);

      // Pull the freshly-saved tenant row into TenantContext so the
      // form's next read of ``tenant.<field>`` reflects what's in the
      // DB. ``refreshTenant`` is wired (in TenantContext) to the
      // auth-gated full payload whenever a tenant id is known, so the
      // operational fields the anonymous slim endpoint omits flow through
      // correctly.
      await refreshTenant();
    } catch (error) {
      notify.error(t("common.error_saving_data"));
      // Re-throw so useAutoSave keeps the change dirty instead of flipping the
      // indicator to "saved" over a change that didn't persist.
      throw error;
    }
  }, [refreshTenant, t]);

  // Single source of truth for the autosave debounce + flags. Per-field
  // ``markChanged(field.type)`` calls drive the per-change delay
  // policy inside the hook (dropdown / checkbox → instant, text → 500 ms).
  const { hasChanges, saving, markChanged } = useAutoSave({
    enabled: !loading && Boolean(tenant?.id),
    save: handleSave,
  });

  // SettingsRenderer drives fields by string key, so this single write
  // path bridges the stringly-keyed plumbing back into the typed state.
  const handleTenantFieldChange = useCallback(
    (key: string, value: unknown, fieldType?: string) => {
      setTenantData(
        (prev) =>
          ({
            ...prev,
            [key]: value,
          }) as TenantFormState,
      );
      markChanged(fieldType);
    },
    [markChanged],
  );

  // Get values with fallback (widening read for the string-keyed
  // SettingsRenderer plumbing).
  const getTenantFieldValue = useCallback(
    (key: string, defaultValue?: unknown) => {
      const values: Record<string, unknown> = tenantData;
      return values[key] !== undefined ? values[key] : defaultValue;
    },
    [tenantData],
  );

  return (
    <div>
      <PageHeader title={t("configuration.general")} />

      <AutoSaveIndicator saving={saving} hasChanges={hasChanges} />

      <Space direction="vertical" size="middle" className="w-full">
        {/* Tenant Fields. The branding/upload card is rendered right after the
            "organization" (Sonstiges) card rather than at the very bottom. */}
        {shownCategories.map((category) => (
          <Fragment key={category.category}>
            <Card
              title={category.title}
              className="settings-card-header page-narrow"
              styles={{ body: { padding: "16px" } }}
            >
              {category.description && (
                <Text type="secondary" className="d-block mb-12">
                  {category.description}
                </Text>
              )}
              <Row gutter={[12, 12]}>
                {category.settings.map((field) => (
                  <Col
                    span={SettingsRenderer.getColumnSpan(field)}
                    key={field.key}
                  >
                    <div className="settings-item">
                      {SettingsRenderer.renderInput(
                        field,
                        getTenantFieldValue(field.key, field.defaultValue),
                        (value) =>
                          handleTenantFieldChange(field.key, value, field.type),
                      )}
                      {SettingsRenderer.renderDescription(field)}
                    </div>
                  </Col>
                ))}
              </Row>
            </Card>

            {/* Branding: the logo, below the organization card. */}
            {category.category === "organization" && (
              <Card
                title={t("tenant.files.title")}
                className="settings-card-header page-narrow"
                styles={{ body: { padding: "16px" } }}
              >
                <Row gutter={[12, 12]}>
                  <Col xs={24} md={8}>
                    <div className="settings-item">
                      <Text strong>{t("tenant.files.current_logo")}</Text>
                      <div className="mt-8">
                        <PictureUploadField
                          pictureUrl={logoPreviewUrl}
                          uploading={logoUploading}
                          onUpload={uploadLogo}
                          previewVariant="inline"
                          showDelete={false}
                        />
                      </div>
                    </div>
                  </Col>
                </Row>
              </Card>
            )}
          </Fragment>
        ))}
        {/* The reseller documents page holds it otherwise; without resellers
            that page is not offered, but the legal notice still prints it. */}
        {!sellsToResellers && (
          <TenantFieldCard
            field="uid"
            label={t("tenant.organization.uid")}
            description={t("tenant.organization.uid_desc")}
          />
        )}
      </Space>
    </div>
  );
}
