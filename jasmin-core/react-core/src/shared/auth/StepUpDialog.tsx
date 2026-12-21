/**
 * The step-up dialog: it asks for the password, and for the authenticator
 * code when the backend wants one. ``StepUpProvider`` loads it with the first
 * prompt, so its form, inputs and modal stay out of the bundle every visit
 * loads.
 */

import { Alert, Form, Input, Modal, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { TwoFactorIcon } from "@shared/icons";

const { Text } = Typography;

export interface StepUpFormValues {
  password: string;
  totpCode?: string;
}

/** What a failed attempt clears: the code only, everything, or nothing. */
export type StepUpFieldsToReset = "code" | "all" | null;

export interface StepUpDialogProps {
  open: boolean;
  ttlSeconds: number;
  needsCode: boolean;
  submitting: boolean;
  errorMessage: string | null;
  onSubmit: (values: StepUpFormValues) => Promise<StepUpFieldsToReset>;
  onCancel: () => void;
}

export default function StepUpDialog({
  open,
  ttlSeconds,
  needsCode,
  submitting,
  errorMessage,
  onSubmit,
  onCancel,
}: StepUpDialogProps) {
  const { t } = useTranslation();
  const [form] = Form.useForm<StepUpFormValues>();

  const handleFinish = async (values: StepUpFormValues) => {
    const fieldsToReset = await onSubmit(values);
    if (fieldsToReset) {
      form.resetFields(fieldsToReset === "code" ? ["totpCode"] : undefined);
    }
  };

  return (
    <Modal
      title={<span className="icon-title-row">{t("auth.step_up.title")}</span>}
      open={open}
      onCancel={onCancel}
      okText={t("auth.step_up.submit")}
      cancelText={t("common.cancel")}
      onOk={() => form.submit()}
      confirmLoading={submitting}
      wrapClassName="step-up-modal"
      destroyOnHidden
    >
      <Text type="secondary">{t("auth.step_up.description")}</Text>

      {errorMessage && (
        <Alert
          type="error"
          showIcon
          title={errorMessage}
          className="step-up-modal__error"
        />
      )}

      <Form
        form={form}
        layout="vertical"
        onFinish={handleFinish}
        className="step-up-modal__form"
      >
        <Form.Item
          name="password"
          label={t("auth.step_up.password")}
          rules={[
            {
              required: true,
              message: t("auth.step_up.password_required"),
            },
          ]}
        >
          <Input.Password autoFocus autoComplete="current-password" />
        </Form.Item>
        {needsCode && (
          <>
            <Text type="secondary" className="step-up-modal__code-prompt">
              {t("auth.two_factor.prompt_subtitle")}
            </Text>
            <Form.Item
              name="totpCode"
              label={t("auth.two_factor.code_label")}
              rules={[
                {
                  required: true,
                  message: t("auth.two_factor.please_enter_code"),
                },
              ]}
              extra={t("auth.two_factor.recovery_hint")}
            >
              <Input
                prefix={<TwoFactorIcon />}
                placeholder="123456"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
                maxLength={20}
              />
            </Form.Item>
          </>
        )}
        <Text type="secondary" className="step-up-modal__hint">
          {t("auth.step_up.ttl_hint", {
            minutes: Math.round(ttlSeconds / 60),
          })}
        </Text>
      </Form>
    </Modal>
  );
}
