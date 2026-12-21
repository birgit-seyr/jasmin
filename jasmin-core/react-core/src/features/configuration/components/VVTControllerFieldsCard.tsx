import { Card, Form, Input } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useTenantsTenantsPartialUpdate } from "@shared/api/generated/tenants/tenants";
import { useTenant } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

type ControllerFields = {
  legal_form: string;
  data_protection_contact: string;
  dpo: string;
  supervisory_authority: string;
};

function controllerFieldsOf(
  tenant: ReturnType<typeof useTenant>["tenant"],
): ControllerFields {
  return {
    legal_form: (tenant?.legal_form as string) ?? "",
    data_protection_contact: (tenant?.data_protection_contact as string) ?? "",
    dpo: (tenant?.dpo as string) ?? "",
    supervisory_authority: (tenant?.supervisory_authority as string) ?? "",
  };
}

function takeOverUnedited(
  shown: ControllerFields,
  before: ControllerFields,
  after: ControllerFields,
): ControllerFields {
  const keys = Object.keys(shown) as Array<keyof ControllerFields>;
  return Object.fromEntries(
    keys.map((key) => [key, shown[key] === before[key] ? after[key] : shown[key]]),
  ) as ControllerFields;
}

/**
 * Art. 30 GDPR record-of-processing (VVT) controller-identity fields. They ride
 * on the ``Tenant`` row and feed the structured ``gdpr_processing_activities``
 * export (VVTExportCard) — an auditor expects them populated. Empty until the
 * office fills them in. Each field saves on its own once it is left, and only
 * when it changed, as the other settings save themselves.
 */
export default function VVTControllerFieldsCard() {
  const { t } = useTranslation();
  const { tenant, refreshTenant } = useTenant();
  const tenantId = tenant?.id as string | undefined;

  const [values, setValues] = useState(() => controllerFieldsOf(tenant));
  const [syncedTenant, setSyncedTenant] = useState(tenant);
  if (tenant !== syncedTenant) {
    setSyncedTenant(tenant);
    // A save reloads the tenant while the next field may be half typed: only
    // a field still showing the value it had before takes the new one.
    if (tenant) {
      setValues(
        takeOverUnedited(values, controllerFieldsOf(syncedTenant), controllerFieldsOf(tenant)),
      );
    }
  }

  const { mutate } = useTenantsTenantsPartialUpdate({
    mutation: {
      meta: { silent: true },
      onSuccess: async () => {
        await refreshTenant();
      },
      onError: (error) =>
        notify.error(
          getErrorMessage(error, t("gdpr.vvt_controller_save_failed")),
        ),
    },
  });

  const commit = (key: keyof ControllerFields) => {
    const value = values[key].trim();
    if (!tenantId || value === controllerFieldsOf(tenant)[key]) return;
    mutate({ id: tenantId, data: { [key]: value } });
  };

  const fields: Array<{ key: keyof ControllerFields; label: string }> = [
    { key: "legal_form", label: t("gdpr.vvt_legal_form") },
    {
      key: "data_protection_contact",
      label: t("gdpr.vvt_data_protection_contact"),
    },
    { key: "dpo", label: t("gdpr.vvt_dpo") },
    { key: "supervisory_authority", label: t("gdpr.vvt_supervisory_authority") },
  ];

  return (
    <Card
      className="settings-card-header"
      title={t("gdpr.vvt_controller_card_title")}
    >
      <Form layout="vertical">
        {fields.map((f) => (
          <Form.Item key={f.key} label={f.label}>
            <Input
              value={values[f.key]}
              onChange={(event) =>
                setValues((v) => ({ ...v, [f.key]: event.target.value }))
              }
              onBlur={() => commit(f.key)}
              onPressEnter={() => commit(f.key)}
              aria-label={f.label}
              disabled={!tenantId}
            />
          </Form.Item>
        ))}
      </Form>
    </Card>
  );
}
