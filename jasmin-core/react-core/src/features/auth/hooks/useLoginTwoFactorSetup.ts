import { useState } from "react";
import { useTranslation } from "react-i18next";

import { authTwoFactorEnrollStartCreate } from "@shared/api/generated/auth-—-two-factor/auth-—-two-factor";
import { getErrorMessage } from "@shared/utils/apiError";

import type { StartedTwoFactorSetup } from "../components/LoginTwoFactorSetup";

/** Starts the two-factor set-up with the token the refused login handed out.
 *  `setup` is `null` until the server has answered. */
export function useLoginTwoFactorSetup(onFailed: (message: string) => void) {
  const { t } = useTranslation();
  const [setup, setSetup] = useState<StartedTwoFactorSetup | null>(null);

  const start = async (enrolmentToken: string) => {
    setSetup(null);
    try {
      const enrolment = await authTwoFactorEnrollStartCreate({
        enrolment_token: enrolmentToken,
      });
      setSetup({ enrolment, enrolmentToken });
    } catch (err: unknown) {
      onFailed(getErrorMessage(err, t("profile.two_factor.error_enroll_start")));
    }
  };

  return { setup, start };
}
