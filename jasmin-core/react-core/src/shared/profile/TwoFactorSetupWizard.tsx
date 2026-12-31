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
import { authTwoFactorEnrollConfirmCreate } from "@shared/api/generated/auth-—-two-factor/auth-—-two-factor";
import type { TwoFactorEnrolStartResponse } from "@shared/api/generated/models";
import { CopyIcon, SuccessIcon } from "@shared/icons";
import { notify } from "@shared/utils";
import { getErrorCode, getServerErrorMessage } from "@shared/utils/apiError";
import { useCopyToClipboard } from "./useCopyToClipboard";
import "./TwoFactorPanel.css";

const { Paragraph } = Typography;

// Refusals no other code can get past: the enrolment token ran out, or the
// set-up was finished elsewhere.
const ENDED_CODES = [
  "auth.two_factor.challenge_invalid",
  "auth.two_factor.already_enrolled",
];

/** A set-up started from the login page, where nobody is signed in yet. */
interface LoginSetup {
  /** Stands in for the session; the refused login handed it out. */
  enrolmentToken: string;
  /** The set-up can't go on: the person has to sign in again. */
  onEnded: (message: string) => void;
}

interface TwoFactorSetupWizardProps {
  /** The answer of the started enrolment. */
  enrolment: TwoFactorEnrolStartResponse;
  login?: LoginSetup;
  /** The device is active; the recovery codes are still on screen. */
  onActivated?: () => void;
  /** Cancelled, or finished with the recovery codes. */
  onClose: () => void;
}

/** Scan the QR code, confirm it with a first code, keep the recovery codes. */
export default function TwoFactorSetupWizard({
  enrolment,
  login,
  onActivated,
  onClose,
}: TwoFactorSetupWizardProps) {
  const { t } = useTranslation();
  const copyToClipboard = useCopyToClipboard();
  const { provisioning_uri: provisioningUri, secret } = enrolment;

  const [step, setStep] = useState<0 | 1 | 2>(0);
  // The QR shows only for the URI it was rendered from.
  const [qrUri, setQrUri] = useState("");
  const [renderedQr, setRenderedQr] = useState("");
  const qrDataUrl = qrUri === provisioningUri ? renderedQr : "";
  const [confirmCode, setConfirmCode] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);

  useEffect(() => {
    QRCode.toDataURL(provisioningUri, { width: 256, margin: 2 })
      .then((dataUrl) => {
        setQrUri(provisioningUri);
        setRenderedQr(dataUrl);
      })
      .catch(() => notify.error(t("profile.two_factor.error_render_qr")));
  }, [provisioningUri, t]);

  const confirmEnrolment = async () => {
    if (!confirmCode.trim() || confirming) return;
    setConfirming(true);
    try {
      const { recovery_codes: codes } = await authTwoFactorEnrollConfirmCreate({
        code: confirmCode.trim(),
        enrolment_token: login?.enrolmentToken,
      });
      setRecoveryCodes(codes);
      setStep(2);
      onActivated?.();
    } catch (error) {
      const message =
        getServerErrorMessage(error) ??
        t("profile.two_factor.error_enroll_confirm");
      if (login && ENDED_CODES.includes(getErrorCode(error) ?? "")) {
        login.onEnded(message);
      } else {
        notify.error(message);
      }
    } finally {
      setConfirming(false);
    }
  };

  return (
    <>
      <Steps
        current={step}
        size="small"
        orientation={login ? "vertical" : "horizontal"}
        items={[
          { title: t("profile.two_factor.step_scan") },
          { title: t("profile.two_factor.step_confirm") },
          { title: t("profile.two_factor.step_recovery_codes") },
        ]}
        className="two-factor-panel__steps"
      />

      {step === 0 && (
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
            <Input
              readOnly
              aria-label={t("profile.two_factor.setup_key_label")}
              value={secret}
            />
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
          <Space wrap>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button type="primary" onClick={() => setStep(1)}>
              {t("profile.two_factor.added_continue")}
            </Button>
          </Space>
        </Space>
      )}

      {step === 1 && (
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
            <Space wrap>
              <Button onClick={() => setStep(0)}>{t("common.back")}</Button>
              <Button
                type="primary"
                htmlType="submit"
                loading={confirming}
                disabled={confirmCode.length !== 6}
              >
                {t("profile.two_factor.activate")}
              </Button>
            </Space>
          </Form>
        </Space>
      )}

      {step === 2 && (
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
          {login && (
            <Paragraph>{t("auth.two_factor.setup_sign_in_again")}</Paragraph>
          )}
          <Space wrap>
            <Button
              icon={<CopyIcon />}
              onClick={() => copyToClipboard(recoveryCodes.join("\n"))}
            >
              {t("profile.two_factor.copy_codes")}
            </Button>
            <Button type="primary" onClick={onClose}>
              {login
                ? t("auth.two_factor.setup_go_to_sign_in")
                : t("profile.two_factor.codes_saved_done")}
            </Button>
          </Space>
        </Space>
      )}
    </>
  );
}
