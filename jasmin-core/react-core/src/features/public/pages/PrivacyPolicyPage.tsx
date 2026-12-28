import { Button, Card } from "antd";
import { toDisplayHtml } from "@shared/richText/storedHtml";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { useTenant } from "@hooks/index";
import { BackIcon } from "@shared/icons";
import DefaultPrivacyPolicyTemplate from "./DefaultPrivacyPolicyTemplate";

export default function PrivacyPolicyPage() {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { tenant } = useTenant();

  // Per-tenant override wins. When ``Tenant.privacy_policy_html`` is
  // set, the tenant has authored its own policy via the
  // ConfigurationGDPR editor and we render that verbatim. Empty /
  // missing → fall back to the shared ``DefaultPrivacyPolicyTemplate``
  // (which still pulls the tenant's address + contact from ``tenant.*``).
  // The override is HTML because the editor on ConfigurationGDPR is a
  // rich-text editor; the static template is a structured React tree.
  const tenantPolicyHtml = (
    tenant as { privacy_policy_html?: string } | null | undefined
  )?.privacy_policy_html?.trim();

  return (
    <div className="public-legal-page">
      <Card className="public-legal-card">
        <Button
          type="link"
          icon={<BackIcon />}
          onClick={() => navigate(-1)}
          className="p-0 mb-16"
        >
          {t("common.back")}
        </Button>

        {tenantPolicyHtml ? (
          // The source is the tenant's OWN privacy policy, authored by
          // the tenant's admin via the rich-text editor on
          // ConfigurationGDPR. Sanitised anyway: this page is public and
          // the stored HTML could be set through other channels than the
          // editor (API, DB), so don't rely on the editor being
          // script-free.
          <div
            className="tenant-privacy-policy"
            dangerouslySetInnerHTML={{
              __html: toDisplayHtml(tenantPolicyHtml),
            }}
          />
        ) : (
          <DefaultPrivacyPolicyTemplate tenant={tenant} />
        )}
      </Card>
    </div>
  );
}
