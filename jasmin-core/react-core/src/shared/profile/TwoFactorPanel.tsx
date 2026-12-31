// The typed clients live in the em-dash-cased folder orval generates
// for each OpenAPI tag — the backend tag is ``Auth — Two-factor``,
// matching the existing convention used by ``payments-—-billing-runs``
// etc. Path looks weird but is byte-for-byte identical to the
// generated directory name.

import { Alert, Button, Card, Form, Input, Space, Typography } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  authTwoFactorDisableCreate,
  authTwoFactorEnrollStartCreate,
  authTwoFactorRecoveryCodesRegenerateCreate,
  useAuthTwoFactorStatusRetrieve,
} from "@shared/api/generated/auth-—-two-factor/auth-—-two-factor";
import type { TwoFactorEnrolStartResponse } from "@shared/api/generated/models";
import { CopyIcon, TwoFactorIcon } from "@shared/icons";
import { LoadingState } from "@shared/ui";
import { notify } from "@shared/utils";
import { getServerErrorMessage } from "@shared/utils/apiError";
import TwoFactorSetupWizard from "./TwoFactorSetupWizard";
import { useCopyToClipboard } from "./useCopyToClipboard";
import "./TwoFactorPanel.css";

const { Paragraph, Text } = Typography;

export default function TwoFactorPanel() {
  const { t } = useTranslation();

  // Auto-fetches on mount; ``refetch`` reloads after enrol / disable /
  // regenerate so the panel always reflects the server's view.
  const {
    data: status,
    isFetching: statusLoading,
    refetch: refetchStatus,
  } = useAuthTwoFactorStatusRetrieve();

  // The started enrolment while its wizard is open.
  const [enrolment, setEnrolment] = useState<TwoFactorEnrolStartResponse | null>(
    null,
  );

  // "On" state — disable + regenerate.
  const [actionCode, setActionCode] = useState<string>("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const copyToClipboard = useCopyToClipboard();

  const startEnrolment = async () => {
    try {
      setEnrolment(await authTwoFactorEnrollStartCreate());
    } catch (error) {
      notify.error(
        getServerErrorMessage(error) ?? t("profile.two_factor.error_enroll_start"),
      );
    }
  };

  // ----- Disable / regenerate -------------------------------------------

  const disable = async () => {
    if (!actionCode.trim()) return;
    try {
      await authTwoFactorDisableCreate({ code: actionCode.trim() });
      setActionCode("");
      setRecoveryCodes(null);
      await refetchStatus();
      notify.success(t("profile.two_factor.disabled"));
    } catch (error) {
      notify.error(
        getServerErrorMessage(error) ?? t("profile.two_factor.error_disable"),
      );
    }
  };

  const regenerate = async () => {
    if (!actionCode.trim()) return;
    try {
      const data = await authTwoFactorRecoveryCodesRegenerateCreate({
        code: actionCode.trim(),
      });
      setRecoveryCodes(data.recovery_codes);
      setActionCode("");
      await refetchStatus();
    } catch (error) {
      notify.error(
        getServerErrorMessage(error) ?? t("profile.two_factor.error_regenerate"),
      );
    }
  };

  // ----- Render ---------------------------------------------------------

  // Never in place of the open wizard: it holds the recovery codes.
  if (statusLoading && !status && !enrolment) {
    return <LoadingState />;
  }

  // ----- OFF: marketing + "Enable" CTA ----------------------------------
  if (!enrolment && !status?.enrolled) {
    return (
      <Card>
        <Space orientation="vertical" size="medium" className="w-full">
          <Space>
            <TwoFactorIcon className="two-factor-panel__status-icon" />
            <Text strong>{t("profile.two_factor.status_off")}</Text>
          </Space>
          <Paragraph>{t("profile.two_factor.intro")}</Paragraph>
          <Paragraph type="secondary" className="two-factor-panel__hint">
            {t("profile.two_factor.recommended_apps")}
          </Paragraph>
          <Button type="primary" icon={<TwoFactorIcon />} onClick={startEnrolment}>
            {t("profile.two_factor.enable")}
          </Button>
        </Space>
      </Card>
    );
  }

  // ----- ENROLLING: 3-step wizard ---------------------------------------
  if (enrolment) {
    return (
      <Card>
        <TwoFactorSetupWizard
          enrolment={enrolment}
          onActivated={() => void refetchStatus()}
          onClose={() => setEnrolment(null)}
        />
      </Card>
    );
  }

  // ----- ON: status + manage --------------------------------------------
  const remaining = status?.recovery_codes_remaining ?? 0;
  const lowRecovery = remaining > 0 && remaining <= 3;

  return (
    <Space orientation="vertical" size="medium" className="w-full">
      <Alert
        type="success"
        showIcon
        title={t("profile.two_factor.status_on")}
        description={t("profile.two_factor.status_on_description", {
          count: remaining,
        })}
      />

      {lowRecovery && (
        <Alert
          type="warning"
          showIcon
          title={t("profile.two_factor.low_recovery_codes")}
        />
      )}

      {recoveryCodes && (
        <Card size="small" className="two-factor-panel__codes-card">
          <Paragraph strong>
            {t("profile.two_factor.new_recovery_codes")}
          </Paragraph>
          <pre className="two-factor-panel__codes">
            {recoveryCodes.join("\n")}
          </pre>
          <Button
            className="two-factor-panel__copy-codes"
            icon={<CopyIcon />}
            onClick={() => copyToClipboard(recoveryCodes.join("\n"))}
          >
            {t("profile.two_factor.copy_codes")}
          </Button>
        </Card>
      )}

      <Card title={t("profile.two_factor.manage")} size="small">
        <Form layout="vertical">
          <Form.Item label={t("profile.two_factor.current_code_label")}>
            <Input
              placeholder="123456"
              maxLength={20}
              aria-label={t("profile.two_factor.current_code_label")}
              value={actionCode}
              onChange={(e) => setActionCode(e.target.value)}
            />
          </Form.Item>
          <Space>
            <Button onClick={regenerate} disabled={!actionCode.trim()}>
              {t("profile.two_factor.regenerate_codes")}
            </Button>
            <Button danger onClick={disable} disabled={!actionCode.trim()}>
              {t("profile.two_factor.disable")}
            </Button>
          </Space>
        </Form>
      </Card>
    </Space>
  );
}
