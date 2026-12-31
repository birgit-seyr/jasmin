import { useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Card,
  Col,
  Input,
  Row,
  Select,
  Space,
  Typography,
} from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type {
  TenantEmailConfig,
  TenantEmailConfigRequest,
} from "@shared/api/generated/models";
import {
  getTenantsEmailConfigListQueryKey,
  useTenantsEmailConfigList,
  useTenantsEmailConfigSavePartialUpdate,
  useTenantsEmailConfigTestCreate,
} from "@shared/api/generated/tenants/tenants";
import {
  HiddenIcon,
  PasswordIcon,
  SendIcon,
  SuccessIcon,
  WarningIcon,
} from "@shared/icons";
import {
  AutoSaveIndicator,
  ExplainerText,
  LabeledSwitch,
  LoadFailedAlert,
  PageHeader,
  StatusTag,
  LoadingState,
} from "@shared/ui";
import { useAuth } from "@shared/contexts/AuthContext";
import { useAutoSave, useCapability, useTenant } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import {
  SettingConfig,
  SettingsCategory,
  SettingsRenderer,
} from "@features/configuration/components/SettingsRenderer";
import TestEmailModal from "@features/configuration/modals/TestEmailModal";

const { Text } = Typography;

/** What the page edits: the settings it saves, plus what it shows about the
 * stored ones — whether a password is stored and whether they are verified. */
type EmailConfigForm = TenantEmailConfigRequest &
  Pick<TenantEmailConfig, "has_smtp_password" | "is_verified">;

const EMPTY_CONFIG: EmailConfigForm = {
  smtp_host: "",
  smtp_port: 587,
  smtp_username: "",
  smtp_use_tls: true,
  smtp_use_ssl: false,
  from_email: "",
  from_name: "",
  reply_to_email: "",
  accounting_email: "",
  max_emails_per_hour: 1000,
  is_active: true,
  has_smtp_password: false,
  is_verified: false,
};

function VerificationStatus({ isVerified }: { isVerified: boolean }) {
  const { t } = useTranslation();
  return (
    <Alert
      className="page-narrow mb-16"
      type={isVerified ? "success" : "warning"}
      showIcon
      icon={isVerified ? <SuccessIcon /> : <WarningIcon />}
      title={
        isVerified ? t("email_config.verified") : t("email_config.not_verified")
      }
    />
  );
}

export default function ConfigurationEmail() {
  const [config, setConfig] = useState<EmailConfigForm>(EMPTY_CONFIG);
  const [testModalOpen, setTestModalOpen] = useState(false);
  const [credentialFields, setCredentialFields] = useState<{
    smtp_password?: string;
  }>({});

  const { t } = useTranslation();
  const { tenant } = useTenant();
  // The hourly limit counts the logged emails, so without a log it limits
  // nothing.
  const countsEmails = useCapability("email_templates");
  const { user } = useAuth();
  const queryClient = useQueryClient();

  // The backend only accepts test sends to the requesting user's own
  // email or the tenant contact address — the sender / reply-to set on
  // this page are deliberately not allowed (no spam relay through a
  // hijacked session). Offer exactly those two.
  const allowedTestRecipients = useMemo(() => {
    const candidates = [
      (user as { email?: string } | null)?.email,
      tenant?.email as string | undefined,
    ];
    return [
      ...new Set(
        candidates
          .filter((address): address is string => Boolean(address))
          .map((address) => address.trim())
          .filter(Boolean),
      ),
    ];
  }, [user, tenant]);

  // Fetch config via generated query hook
  const {
    data: configData,
    isError,
    refetch,
  } = useTenantsEmailConfigList({
    query: {
      select: (data) => {
        // Backend returns a single object, orval types it as array
        const raw = data as unknown;
        return (Array.isArray(raw) ? raw[0] : raw) as TenantEmailConfig;
      },
    },
  });

  // Save mutation via generated hook. No success toast — the
  // AutoSaveIndicator carries the "saving/saved" feedback (a toast on every
  // debounced keystroke-save would be noise). ``hasChanges`` is owned by
  // ``useAutoSave``, so it isn't cleared here.
  const { mutateAsync: saveConfig } = useTenantsEmailConfigSavePartialUpdate({
    mutation: {
      meta: { silent: true },
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getTenantsEmailConfigListQueryKey(),
        });
      },
      onError: (error) => {
        notify.error(getErrorMessage(error, t("email_config.save_error")));
      },
    },
  });

  // The autosave save callback. Re-throws on failure so ``useAutoSave`` keeps
  // the change dirty instead of flipping the indicator to "saved" over a
  // change that didn't persist.
  const handleSave = useCallback(async () => {
    const payload: TenantEmailConfigRequest = {
      smtp_host: config.smtp_host,
      smtp_port: config.smtp_port,
      smtp_username: config.smtp_username,
      smtp_use_tls: config.smtp_use_tls,
      smtp_use_ssl: config.smtp_use_ssl,
      from_email: config.from_email!,
      from_name: config.from_name!,
      reply_to_email: config.reply_to_email || "",
      accounting_email: config.accounting_email || "",
      max_emails_per_hour: config.max_emails_per_hour,
      is_active: config.is_active,
    };

    // Only send the password when one was actually typed — an empty
    // field must never blank the stored (encrypted) credential.
    if (credentialFields.smtp_password) {
      payload.smtp_password = credentialFields.smtp_password;
    }

    await saveConfig({ data: payload });
  }, [config, credentialFields, saveConfig]);

  // Single source of truth for the autosave debounce + flags. Per-field
  // ``markChanged(fieldType)`` drives the per-change delay (switch → instant,
  // text → 500 ms).
  const { hasChanges, saving, markChanged } = useAutoSave({
    enabled: Boolean(configData) && Boolean(tenant?.id),
    save: handleSave,
  });

  // Sync query data into local state — but never clobber an in-progress edit.
  // With the global staleTime:0 + refetchOnWindowFocus, a focus-refetch
  // returning changed server data would otherwise overwrite unsaved fields.
  // Only a change of ``configData`` re-seeds, so merely toggling
  // ``hasChanges``/``saving`` never re-seeds over a fresh draft (matches the
  // ConfigurationGeneral sibling).
  const [seededConfigData, setSeededConfigData] = useState<TenantEmailConfig>();
  if (configData !== seededConfigData) {
    setSeededConfigData(configData);
    setConfig((prev) =>
      configData && !hasChanges && !saving ? configData : prev,
    );
  }

  // Track changes → mark the form dirty (fieldType tunes the debounce window).
  const updateField = useCallback(
    (field: string, value: unknown, fieldType?: string) => {
      setConfig((prev) => ({ ...prev, [field]: value }));
      markChanged(fieldType);
    },
    [markChanged],
  );

  // The port is the ONLY encryption choice this page offers — the connection
  // security follows from it automatically (kept as two backward-compatible
  // booleans on the wire): 465 → implicit SSL, everything else → STARTTLS.
  const handlePortChange = useCallback(
    (port: number) => {
      setConfig((prev) => {
        const useSsl = port === 465;
        return {
          ...prev,
          smtp_port: port,
          smtp_use_ssl: useSsl,
          smtp_use_tls: !useSsl,
        };
      });
      markChanged("select");
    },
    [markChanged],
  );

  // Two standard submission ports. A legacy config whose stored port is neither
  // (older free-number field) is preserved as an extra option so it still
  // displays and can be re-saved unchanged.
  const portOptions = useMemo(() => {
    const opts = [
      { value: 587, label: t("email_config.port_starttls") },
      { value: 465, label: t("email_config.port_ssl") },
    ];
    const current = config.smtp_port;
    if (current != null && current !== 587 && current !== 465) {
      // Label the legacy port with its ACTUAL stored security so an old
      // plaintext/SSL config isn't misrepresented until it's re-picked.
      const mode = config.smtp_use_ssl
        ? "SSL"
        : config.smtp_use_tls
          ? "STARTTLS"
          : "None";
      opts.push({ value: current, label: `${current} – ${mode}` });
    }
    return opts;
  }, [config.smtp_port, config.smtp_use_ssl, config.smtp_use_tls, t]);

  const updateCredential = useCallback(
    (field: "smtp_password", value: string) => {
      setCredentialFields((prev) => ({ ...prev, [field]: value }));
      // Debounced (default) — the full password autosaves once typing pauses.
      markChanged();
    },
    [markChanged],
  );

  // Test email mutation via generated hook
  const { mutateAsync: sendTestEmail, isPending: sendingTest } =
    useTenantsEmailConfigTestCreate({
      mutation: {
        meta: { silent: true },
        onSuccess: () => {
          notify.success(t("email_config.test_sent"));
          setTestModalOpen(false);
          void queryClient.invalidateQueries({
            queryKey: getTenantsEmailConfigListQueryKey(),
          });
        },
        onError: (error) => {
          notify.error(getErrorMessage(error, t("email_config.test_error")));
        },
      },
    });

  // Test email
  const handleTestEmail = useCallback(
    async (toEmail: string) => {
      await sendTestEmail({ data: { to_email: toEmail } });
    },
    [sendTestEmail],
  );

  // Declarative config for the simple sections (mirrors ConfigurationMembers.tsx).
  // Status and SMTP Credentials remain bespoke below — they need
  // encrypted write-only fields and custom switch labels.
  const settingsConfig = useMemo<
    Record<"sender" | "rateLimit" | "invoice", SettingsCategory>
  >(
    () => ({
      sender: {
        category: "sender",
        title: t("email_config.sender_title"),
        settings: [
          {
            key: "from_email",
            label: t("email_config.from_email"),
            type: "input",
            required: true,
            defaultValue: "noreply@yourfarm.com",
          },
          {
            key: "from_name",
            label: t("email_config.from_name"),
            type: "input",
            required: true,
            defaultValue: tenant?.name || "Your Farm",
          },
          {
            key: "reply_to_email",
            label: t("email_config.reply_to"),
            type: "input",
            defaultValue: t("email_config.reply_to_placeholder"),
          },
        ],
      },
      rateLimit: {
        category: "rate_limit",
        title: t("email_config.rate_limit_title"),
        settings: [
          {
            key: "max_emails_per_hour",
            label: t("email_config.max_per_hour"),
            description: t("email_config.max_per_hour_description"),
            type: "number",
            min: 1,
            max: 100000,
          },
        ],
      },
      invoice: {
        category: "invoice",
        title: t("email_config.invoice_settings_title"),
        settings: [
          {
            key: "accounting_email",
            label: t("email_config.accounting_email"),
            description: t("email_config.accounting_email_desc"),
            type: "input",
            defaultValue: t("email_config.accounting_email_placeholder"),
          },
        ],
      },
    }),
    [t, tenant?.name],
  );

  const renderDeclarativeCategory = useCallback(
    (category: SettingsCategory) => (
      <Card
        key={category.category}
        title={category.title}
        className="settings-card-header page-narrow"
        styles={{ body: { padding: "16px" } }}
      >
        <Row gutter={[16, 16]}>
          {category.settings.map((setting: SettingConfig) => (
            <Col
              span={SettingsRenderer.getColumnSpan(setting)}
              key={setting.key}
            >
              <div>
                {SettingsRenderer.renderInput(
                  setting,
                  (config as unknown as Record<string, unknown>)[setting.key],
                  (newValue) =>
                    updateField(setting.key, newValue, setting.type),
                )}
                {SettingsRenderer.renderDescription(setting)}
              </div>
            </Col>
          ))}
        </Row>
      </Card>
    ),
    [config, updateField],
  );

  // Never the empty form: it saves itself as a whole, over the stored settings.
  if (!configData) {
    return isError ? (
      <LoadFailedAlert onRetry={() => void refetch()} />
    ) : (
      <LoadingState />
    );
  }

  return (
    <div>
      <PageHeader title={t("configuration.email")} />
      <AutoSaveIndicator saving={saving} hasChanges={hasChanges} />

      {/* Verification status */}
      {config.from_email && (
        <VerificationStatus isVerified={Boolean(config.is_verified)} />
      )}

      <Space orientation="vertical" size="medium" className="w-full">
        {/* Status */}
        <Card
          title={t("email_config.status_title")}
          className="settings-card-header page-narrow"
          styles={{ body: { padding: "16px" } }}
        >
          <LabeledSwitch
            value={config.is_active ?? true}
            onChange={(v: boolean) => updateField("is_active", v, "switch")}
            label={
              <>
                {config.is_active ? t("common.active") : t("common.inactive")}
                {config.is_verified && (
                  <StatusTag state="success" className="email-verified-tag">
                    {t("email_config.verified_tag")}
                  </StatusTag>
                )}
              </>
            }
          />
          <Text type="secondary" className="text-12 d-block mt-4">
            {t("email_config.status_description")}
          </Text>
        </Card>
        {/* Test email — disabled until the config is saved (autosave settled), so
          the test always runs against what's actually persisted. */}
        <Card className="page-narrow text-center mb-1em">
          <Button
            icon={<SendIcon />}
            onClick={() => setTestModalOpen(true)}
            disabled={!config.from_email || hasChanges || saving}
          >
            {t("email_config.send_test")}
          </Button>
        </Card>

        {/* Sender Identity (declarative) */}
        {renderDeclarativeCategory(settingsConfig.sender)}

        {/* SMTP Credentials */}
        <Card
          title={
            <Space>
              <PasswordIcon />
              {t("email_config.smtp_credentials_title")}
            </Space>
          }
          className="settings-card-header page-narrow"
          styles={{ body: { padding: "16px" } }}
        >
          <Alert
            type="info"
            showIcon
            icon={<HiddenIcon />}
            title={t("email_config.credentials_info")}
            className="mb-16"
          />

          <Row gutter={[16, 16]}>
            <Col span={16}>
              <Text strong>{t("email_config.smtp_host")}</Text>
              <Input
                value={config.smtp_host ?? ""}
                onChange={(e) =>
                  updateField("smtp_host", e.target.value, "input")
                }
                placeholder="smtp.gmail.com"
                className="mt-4"
              />
            </Col>
            <Col span={8}>
              <Text strong>{t("email_config.smtp_port")}</Text>
              <Select
                value={config.smtp_port ?? 587}
                onChange={handlePortChange}
                className="w-full mt-4"
                aria-label={t("email_config.smtp_port")}
                options={portOptions}
              />
            </Col>
            <Col span={12}>
              <Text strong>{t("email_config.smtp_username")}</Text>
              <Input
                value={config.smtp_username ?? ""}
                onChange={(e) =>
                  updateField("smtp_username", e.target.value, "input")
                }
                placeholder="user@gmail.com"
                className="mt-4"
              />
            </Col>
            <Col span={12}>
              <Text strong>{t("email_config.smtp_password")}</Text>
              <Input.Password
                value={credentialFields.smtp_password ?? ""}
                onChange={(e) =>
                  updateCredential("smtp_password", e.target.value)
                }
                placeholder={
                  config.has_smtp_password
                    ? "••••••••  (saved)"
                    : t("email_config.enter_password")
                }
                className="mt-4"
              />
              {config.has_smtp_password && !credentialFields.smtp_password && (
                <Text type="secondary" className="text-12">
                  {t("email_config.password_set")}
                </Text>
              )}
            </Col>
          </Row>
        </Card>

        {/* Rate Limiting (declarative) */}
        {countsEmails && renderDeclarativeCategory(settingsConfig.rateLimit)}

        {/* Invoice Settings (declarative) */}
        {renderDeclarativeCategory(settingsConfig.invoice)}
      </Space>

      {/* Test Email Modal */}
      <TestEmailModal
        open={testModalOpen}
        onCancel={() => setTestModalOpen(false)}
        onSend={handleTestEmail}
        sending={sendingTest}
        allowedEmails={allowedTestRecipients}
        defaultEmail={(tenant?.email as string) || allowedTestRecipients[0]}
      />
      <ExplainerText>
        {t("explainers.configuration_email")}
      </ExplainerText>
    </div>
  );
}
