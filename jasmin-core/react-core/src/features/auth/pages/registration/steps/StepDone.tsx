import { Button, Result, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { StepProps } from "../types";

const { Paragraph } = Typography;

/**
 * Step 6 — done. The account exists (pending) and a set-password link was
 * emailed; the office will review the membership. Explains both next steps.
 */
export default function StepDone({ data }: StepProps) {
  const { t } = useTranslation();

  return (
    <Result
      status="success"
      title={t("auth.registration.done.title")}
      subTitle={t("auth.registration.done.subtitle", { email: data.email })}
      extra={
        <>
          <Paragraph type="secondary" className="text-left">
            {t("auth.registration.done.set_password")}
          </Paragraph>
          <Paragraph type="secondary" className="text-left">
            {t("auth.registration.done.office_review")}
          </Paragraph>
          {data.share_type_variation_id && (
            <Paragraph type="secondary" className="text-left">
              {t(
                data.subscription_on_waiting_list
                  ? "auth.registration.done.subscription_waiting_listed"
                  : "auth.registration.done.subscription_requested",
              )}
            </Paragraph>
          )}
          <Link to="/login">
            <Button type="primary">
              {t("auth.registration.done.to_login")}
            </Button>
          </Link>
        </>
      }
    />
  );
}
