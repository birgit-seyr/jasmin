import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useTenantsTenantsPartialUpdate } from "@shared/api/generated/tenants/tenants";
import { useTenant } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

/** The tenant's text columns a settings page edits one by one. */
export type TenantTextField =
  | "uid"
  | "email_for_orders"
  | "iban"
  | "sepa_creditor_id"
  | "sepa_creditor_name"
  | "sepa_creditor_bic"
  | "sepa_remittance_template";

/** The text as it is sent and compared: an IBAN or a BIC typed with spaces or
 *  in lower case is the same one, and sending it would ask for the password. */
function normalize(field: TenantTextField, text: string): string {
  return field === "iban" || field === "sepa_creditor_bic"
    ? text.replace(/\s/g, "").toUpperCase()
    : text.trim();
}

/**
 * One text column of the tenant, which the settings endpoint doesn't store.
 * ``save`` sends it alone and only when it changed. Call it once the field is
 * left, never while typing: a changed bank detail asks for the password and is
 * reported to the platform's operator.
 */
export function useTenantTextField(field: TenantTextField) {
  const { t } = useTranslation();
  const { tenant, refreshTenant } = useTenant();
  const stored = tenant?.[field] ?? "";
  const [draft, setDraft] = useState(stored);
  const [refused, setRefused] = useState(false);
  // The value last sent, so Enter and then leaving the field save it once.
  const committed = useRef(normalize(field, stored));
  useEffect(() => {
    const sent = committed.current;
    // Text typed again while the save was on its way stays.
    setDraft((current) =>
      normalize(field, current) === sent ? stored : current,
    );
    committed.current = normalize(field, stored);
  }, [field, stored]);

  const { mutate: patchTenant } = useTenantsTenantsPartialUpdate({
    mutation: {
      meta: { silent: true },
      onSuccess: () => {
        notify.success(t("common.saved_successfully"));
        void refreshTenant();
      },
      onError: (error) => {
        committed.current = normalize(field, stored);
        setRefused(true);
        notify.error(getErrorMessage(error, t("common.error_saving_data")));
      },
    },
  });

  const save = (text: string) => {
    setRefused(false);
    const value = normalize(field, text);
    if (tenant?.id && value !== committed.current) {
      committed.current = value;
      const data: Partial<Record<TenantTextField, string>> = { [field]: value };
      patchTenant({ id: String(tenant.id), data });
    }
  };

  return {
    draft,
    setDraft,
    save,
    /** The last save was refused and the field still holds unsaved text. */
    failed: refused && normalize(field, draft) !== normalize(field, stored),
  };
}
