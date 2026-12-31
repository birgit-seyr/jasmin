import { Alert } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { TwoFactorEnrolStartResponse } from "@shared/api/generated/models";
import TwoFactorSetupWizard from "@shared/profile/TwoFactorSetupWizard";
import { LoadingState } from "@shared/ui";

/** A set-up the login started for someone whose role needs two-factor. */
export interface StartedTwoFactorSetup {
  enrolment: TwoFactorEnrolStartResponse;
  enrolmentToken: string;
}

interface LoginTwoFactorSetupProps {
  /** `null` until the server has answered the start. */
  setup: StartedTwoFactorSetup | null;
  /** Back to the password form; `message` says why the set-up ended early. */
  onLeave: (message?: string) => void;
}

/** The login's step for a role that needs two-factor and has none yet. */
export function LoginTwoFactorSetup({
  setup,
  onLeave,
}: LoginTwoFactorSetupProps) {
  const { t } = useTranslation();
  const [activated, setActivated] = useState(false);
  if (!setup) return <LoadingState />;

  return (
    <>
      {!activated && (
        <Alert
          type="info"
          showIcon
          className="mb-16"
          title={t("auth.two_factor.setup_title")}
          description={
            <>
              <p>{t("auth.two_factor.setup_intro")}</p>
              <p>{t("profile.two_factor.recommended_apps")}</p>
              <p className="m-0">{t("auth.two_factor.setup_reload_hint")}</p>
            </>
          }
        />
      )}
      <TwoFactorSetupWizard
        enrolment={setup.enrolment}
        login={{ enrolmentToken: setup.enrolmentToken, onEnded: onLeave }}
        onActivated={() => setActivated(true)}
        onClose={() => onLeave()}
      />
    </>
  );
}
