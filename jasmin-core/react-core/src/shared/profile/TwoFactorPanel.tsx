// The typed clients live in the em-dash-cased folder orval generates
// for each OpenAPI tag — the backend tag is ``Auth — Two-factor``,
// matching the existing convention used by ``payments-—-billing-runs``
// etc. Path looks weird but is byte-for-byte identical to the
// generated directory name.

import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  Space,
  Steps,
  Typography,
} from "antd";
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  authTwoFactorDisableCreate,
  authTwoFactorEnrollConfirmCreate,
  authTwoFactorEnrollStartCreate,
  authTwoFactorRecoveryCodesRegenerateCreate,
  useAuthTwoFactorStatusRetrieve,
} from "@shared/api/generated/auth-—-two-factor/auth-—-two-factor";
import { CopyIcon, SuccessIcon, TwoFactorIcon } from "@shared/icons";
import { LoadingState } from "@shared/ui";
import { notify } from "@shared/utils";
import { getServerErrorMessage } from "@shared/utils/apiError";
import "./TwoFactorPanel.css";

const { Paragraph, Text } = Typography;

type Mode = "off" | "enrolling" | "on";

export default function TwoFactorPanel() {
  const { t } = useTranslation();

  // Auto-fetches on mount; ``refetch`` reloads after enrol / disable /
  // regenerate so the panel always reflects the server's view.
  const {
    data: status,
    isFetching: statusLoading,
    refetch: refetchStatus,
  } = useAuthTwoFactorStatusRetrieve();

  // Enrolment-wizard state.
  const [enrolling, setEnrolling] = useState(false);
  const [enrolStep, setEnrolStep] = useState<0 | 1 | 2>(0);
  const [provisioningUri, setProvisioningUri] = useState<string>("");
  // The QR shows only for the URI it was rendered from.
  const [qrUri, setQrUri] = useState<string>("");
  const [renderedQr, setRenderedQr] = useState<string>("");
  const qrDataUrl = qrUri === provisioningUri ? renderedQr : "";
  const [secret, setSecret] = useState<string>("");
  const [confirmCode, setConfirmCode] = useState<string>("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);

  // "On" state — disable + regenerate.
  const [actionCode, setActionCode] = useState<string>("");

  // Render the QR client-side when the provisioning URI is set.
  useEffect(() => {
    if (!provisioningUri) return;
    QRCode.toDataURL(provisioningUri, { width: 256, margin: 2 })
      .then((dataUrl) => {
        setQrUri(provisioningUri);
        setRenderedQr(dataUrl);
      })
      .catch(() => notify.error(t("profile.two_factor.error_render_qr")));
  }, [provisioningUri, t]);

  // ----- Enrolment wizard ------------------------------------------------

  const startEnrolment = async () => {
    try {
      const data = await authTwoFactorEnrollStartCreate();
      setProvisioningUri(data.provisioning_uri);
      setSecret(data.secret);
      setEnrolling(true);
      setEnrolStep(0);
      setConfirmCode("");
      setRecoveryCodes(null);
    } catch (error) {
      notify.error(
        getServerErrorMessage(error) ?? t("profile.two_factor.error_enroll_start"),
      );
    }
  };

  const confirmEnrolment = async () => {
    if (!confirmCode.trim()) return;
    try {
      const data = await authTwoFactorEnrollConfirmCreate({
        code: confirmCode.trim(),
      });
      setRecoveryCodes(data.recovery_codes);
      setEnrolStep(2);
      await refetchStatus();
    } catch (error) {
      notify.error(
        getServerErrorMessage(error) ?? t("profile.two_factor.error_enroll_confirm"),
      );
    }
  };

  const finishEnrolment = () => {
    setProvisioningUri("");
    setSecret("");
    setConfirmCode("");
    setRecoveryCodes(null);
    setEnrolStep(0);
    setEnrolling(false);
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

  // The clipboard can refuse the write (no permission, an insecure context),
  // so "copied" is said only once it has succeeded.
  const copyToClipboard = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      notify.success(t("common.copied"));
    } catch {
      notify.error(t("common.copy_failed"));
    }
  };

  // ----- Render ---------------------------------------------------------

  if (statusLoading && !status) {
    return <LoadingState />;
  }

  const mode: Mode = enrolling ? "enrolling" : status?.enrolled ? "on" : "off";

  // ----- OFF: marketing + "Enable" CTA ----------------------------------
  if (mode === "off") {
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
  if (mode === "enrolling") {
    return (
      <Card>
        <Steps
          current={enrolStep}
          size="small"
          items={[
            { title: t("profile.two_factor.step_scan") },
            { title: t("profile.two_factor.step_confirm") },
            { title: t("profile.two_factor.step_recovery_codes") },
          ]}
          className="two-factor-panel__steps"
        />

        {enrolStep === 0 && (
          <Space orientation="vertical" size="medium" className="w-full">
            <Paragraph>{t("profile.two_factor.scan_instructions")}</Paragraph>
            {qrDataUrl && (
              <div className="two-factor-panel__qr">
                <img src={qrDataUrl} alt={t("profile.two_factor.qr_alt")} />
              </div>
            )}
            <Paragraph type="secondary" className="two-factor-panel__hint">
              {t("profile.two_factor.cant_scan")}
            </Paragraph>
            <Space.Compact block>
              <Input readOnly value={secret} />
              <Space.Addon>
                <Button
                  type="text"
                  size="small"
                  icon={<CopyIcon />}
                  aria-label={t("common.copy")}
                  onClick={() => copyToClipboard(secret)}
                />
              </Space.Addon>
            </Space.Compact>
            <Space>
              <Button onClick={finishEnrolment}>{t("common.cancel")}</Button>
              <Button type="primary" onClick={() => setEnrolStep(1)}>
                {t("profile.two_factor.added_continue")}
              </Button>
            </Space>
          </Space>
        )}

        {enrolStep === 1 && (
          <Space orientation="vertical" size="medium" className="w-full">
            <Paragraph>{t("profile.two_factor.confirm_instructions")}</Paragraph>
            <Form layout="vertical" onFinish={confirmEnrolment}>
              <Form.Item label={t("profile.two_factor.code_label")} required>
                <Input
                  size="large"
                  placeholder="123456"
                  maxLength={6}
                  inputMode="numeric"
                  autoFocus
                  aria-label={t("profile.two_factor.code_label")}
                  aria-required={true}
                  value={confirmCode}
                  onChange={(e) =>
                    setConfirmCode(e.target.value.replace(/\D/g, ""))
                  }
                />
              </Form.Item>
              <Space>
                <Button onClick={() => setEnrolStep(0)}>{t("common.back")}</Button>
                <Button
                  type="primary"
                  htmlType="submit"
                  disabled={confirmCode.length !== 6}
                >
                  {t("profile.two_factor.activate")}
                </Button>
              </Space>
            </Form>
          </Space>
        )}

        {enrolStep === 2 && recoveryCodes && (
          <Space orientation="vertical" size="medium" className="w-full">
            <Alert
              type="success"
              showIcon
              icon={<SuccessIcon />}
              title={t("profile.two_factor.activated")}
            />
            <Paragraph strong>
              {t("profile.two_factor.recovery_codes_title")}
            </Paragraph>
            <Paragraph>{t("profile.two_factor.recovery_codes_intro")}</Paragraph>
            <Card size="small" className="two-factor-panel__codes-card">
              <pre className="two-factor-panel__codes">
                {recoveryCodes.join("\n")}
              </pre>
            </Card>
            <Space>
              <Button
                icon={<CopyIcon />}
                onClick={() => copyToClipboard(recoveryCodes.join("\n"))}
              >
                {t("profile.two_factor.copy_codes")}
              </Button>
              <Button type="primary" onClick={finishEnrolment}>
                {t("profile.two_factor.codes_saved_done")}
              </Button>
            </Space>
          </Space>
        )}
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
