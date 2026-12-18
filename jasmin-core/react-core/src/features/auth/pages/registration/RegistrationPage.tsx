import { useMemo, useState } from "react";
import { Card, Steps, Typography } from "antd";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { LanguageSwitcher } from "@shared/ui";
import StepCoopShares from "./steps/StepCoopShares";
import StepShareTypeVariation from "./steps/StepShareTypeVariation";
import StepConsents from "./steps/StepConsents";
import StepYourDetails from "./steps/StepYourDetails";
import StepConfirmEmail from "./steps/StepConfirmEmail";
import StepDone from "./steps/StepDone";
import type { RegistrationData } from "./types";

const { Title, Text } = Typography;

// Order: coop shares → variation → consents → your details →
// confirm email → done. The account is created (+ set-password link emailed)
// only at the confirm-email step, once the address is verified.
const MEMBER_STEPS = [
  {
    titleKey: "auth.registration.steps.coop_shares",
    Component: StepCoopShares,
  },
  {
    titleKey: "auth.registration.steps.share_type_variation",
    Component: StepShareTypeVariation,
  },
  { titleKey: "auth.registration.steps.consents", Component: StepConsents },
  {
    titleKey: "auth.registration.steps.your_details",
    Component: StepYourDetails,
  },
  {
    titleKey: "auth.registration.steps.verify_email",
    Component: StepConfirmEmail,
  },
  { titleKey: "auth.registration.steps.done", Component: StepDone },
];

// Trial (Probe-Abo): same flow WITHOUT the coop-shares step — a trial member
// isn't a Genosse yet, so no shares are subscribed. The share step forces
// is_trial (from ``data.is_trial``) so ``valid_until`` is the trial end.
const TRIAL_STEPS = MEMBER_STEPS.filter(
  (s) => s.titleKey !== "auth.registration.steps.coop_shares",
);

export default function RegistrationPage() {
  const { t } = useTranslation();
  const [searchParams] = useSearchParams();
  const isTrial = searchParams.get("trial") === "1";

  const steps = useMemo(
    () => (isTrial ? TRIAL_STEPS : MEMBER_STEPS),
    [isTrial],
  );

  const [current, setCurrent] = useState(0);
  const [data, setData] = useState<RegistrationData>(
    isTrial ? { is_trial: true } : {},
  );

  const update = (partial: Partial<RegistrationData>) =>
    setData((prev) => ({ ...prev, ...partial }));

  const next = () => setCurrent((c) => Math.min(c + 1, steps.length - 1));
  const back = () => setCurrent((c) => Math.max(c - 1, 0));

  const Component = steps[current]?.Component;

  return (
    // The language the wizard is filled in becomes the new member's
    // ``user_language``, which the set-password email and every email after
    // it are written in, so a visitor must be able to correct the language
    // taken from their browser before they register.
    <div className="auth-page auth-page--top auth-page--with-language">
      <div className="auth-language-switcher">
        <LanguageSwitcher />
      </div>
      <Card className="registration-card">
        <Title level={3} className="text-center">
          {t(
            isTrial
              ? "auth.registration.card_title_trial"
              : "auth.registration.card_title",
          )}
        </Title>

        <Steps
          current={current}
          items={steps.map((s) => ({ title: t(s.titleKey) }))}
          size="small"
          className="mb-24"
        />

        {Component && (
          <Component data={data} update={update} next={next} back={back} />
        )}

        <div className="text-center mt-16">
          <Text type="secondary" className="text-12">
            {t("auth.registration.already_member")}{" "}
            <Link to="/login">{t("auth.registration.sign_in")}</Link>
          </Text>
        </div>
      </Card>
    </div>
  );
}
