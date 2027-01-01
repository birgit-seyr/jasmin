import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Divider, Space, Typography } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  DataProtectionIcon,
  DeleteIcon,
  DownloadIcon,
} from "@shared/icons";
import { downloadBlob, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import {
  getCommissioningMembersRetrieveQueryKey,
  getCommissioningMyCustomerDataRetrieveQueryKey,
  getCommissioningMyMemberDataRetrieveQueryKey,
  getCommissioningResellersRetrieveQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import {
  gdprMyDataExportRetrieve,
  useGdprMyDeletionStatusRetrieve,
} from "@shared/api/generated/gdpr/gdpr";
import { useRoles } from "@shared/auth/useRoles";
import { useAuth } from "@shared/contexts/AuthContext";
import { useTimeFormat } from "@hooks/index";
import ConsentsSection from "./ConsentsSection";
import CustomerSection from "./CustomerSection";
import MemberSection from "./MemberSection";

const { Title, Paragraph } = Typography;

/**
 * "Meine Daten" tab content — role-aware editable surface.
 *
 *  * Member (incl. staff+member combo) → {@link MemberSection}
 *  * Customer-only → {@link CustomerSection}
 *  * Staff-only / no profile → friendly placeholder
 *
 * Below the role-specific form, every user sees their consent history
 * ({@link ConsentsSection}) and the GDPR footer with JSON-Export and
 * the deletion-request entry point.
 *
 * Sources of data (intentionally kept separate from the SAR bundle):
 *  * ``commissioning/my_member_data/`` and
 *    ``commissioning/my_customer_data/`` — the editable surface.
 *  * ``gdpr/my-data/`` — the bundle with the bank details masked, which the
 *    consents section reads its consents from.
 *  * ``gdpr/my-data/export/`` — the comprehensive SAR bundle with the bank
 *    details in full, fetched only for "Export as JSON". It asks for the
 *    password again (step-up).
 */
export type MyDataTabProps = {
  onRequestDeletion: () => void;
  /** Runs when a link in the tab leads to another page. */
  onLeave?: () => void;
};

export default function MyDataTab({
  onRequestDeletion,
  onLeave,
}: MyDataTabProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { hasMemberRole, hasCustomerRole, isStaff } = useRoles();
  const { user } = useAuth();

  // The member's or customer's own page stays mounted behind the dialog and
  // shows the same details from its own query, so a save refreshes that too.
  const memberId = user?.member_id;
  const resellerId = user?.reseller_id as string | null | undefined;

  // ``isStaff`` users who are ALSO members still get the member form
  // (their member identity is what's editable here). Staff-only users
  // have no editable self-profile.
  const showMember = hasMemberRole;
  const showCustomer = !showMember && hasCustomerRole;

  return (
    <Space
      orientation="vertical"
      className="w-full"
      size="large"
    >
      {showMember ? (
        <MemberSection
          onLeave={onLeave}
          onSaved={() => {
            void queryClient.invalidateQueries({
              queryKey: getCommissioningMyMemberDataRetrieveQueryKey(),
            });
            if (memberId) {
              void queryClient.invalidateQueries({
                queryKey: getCommissioningMembersRetrieveQueryKey(memberId),
              });
            }
          }}
        />
      ) : showCustomer ? (
        <CustomerSection
          onSaved={() => {
            void queryClient.invalidateQueries({
              queryKey: getCommissioningMyCustomerDataRetrieveQueryKey(),
            });
            if (resellerId) {
              void queryClient.invalidateQueries({
                queryKey: getCommissioningResellersRetrieveQueryKey(resellerId),
              });
            }
          }}
        />
      ) : isStaff ? (
        <Paragraph type="secondary">
          {t("profile.no_editable_profile_staff")}
        </Paragraph>
      ) : (
        <Paragraph type="secondary">
          {t("profile.no_editable_profile")}
        </Paragraph>
      )}

      <ConsentsSection />
      <Divider />
      <Title level={5} className="mb-0">
        {t("gdpr.data_protection")}
      </Title>
      <Alert
        title={t("gdpr.info_title")}
        description={t("gdpr.info_description")}
        type="info"
        showIcon
        icon={<DataProtectionIcon />}
      />

      <AdvancedRightsFooter onRequestDeletion={onRequestDeletion} />
    </Space>
  );
}

function AdvancedRightsFooter({
  onRequestDeletion,
}: {
  onRequestDeletion: () => void;
}) {
  const { t } = useTranslation();
  const { formatDateTimeWithFallback } = useTimeFormat();
  // Staff (office / admin / any internal role) must NOT self-request account
  // deletion: an accidental click would lock them out of their own tenant
  // mid-shift. They ask the administration directly instead.
  const { isStaff } = useRoles();
  const [exporting, setExporting] = useState(false);
  // Latest deletion-request status for THIS user. Surfaces above the
  // Request-Deletion button so a previously rejected request — and
  // the office's reason — is the first thing the user sees, instead
  // of silently re-submitting and waiting for a second rejection.
  const { data: deletionStatus } = useGdprMyDeletionStatusRetrieve();

  const handleExport = async () => {
    setExporting(true);
    try {
      const bundle = await gdprMyDataExportRetrieve();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: "application/json",
      });
      downloadBlob(blob, "my-personal-data.json");
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.action_failed")));
    } finally {
      setExporting(false);
    }
  };

  const status = deletionStatus as
    | {
        state: string | null;
        requested_at: string | null;
        admin_confirmed_at: string | null;
        admin_rejection_reason: string | null;
      }
    | undefined;

  const renderStatusBanner = () => {
    if (!status || !status.state) return null;
    const fmt = (iso: string | null) => formatDateTimeWithFallback(iso, "");
    switch (status.state) {
      case "pending_email":
        return (
          <Alert
            type="info"
            showIcon
            title={t("gdpr.status_pending_email")}
          />
        );
      case "pending_admin":
        return (
          <Alert
            type="info"
            showIcon
            title={t("gdpr.status_pending_admin")}
            description={t(
              "gdpr.status_pending_admin_detail",
              { date: fmt(status.requested_at) },
            )}
          />
        );
      case "rejected":
        return (
          <Alert
            type="warning"
            showIcon
            title={t("gdpr.status_rejected")}
            description={
              <>
                <div>
                  <strong>{t("gdpr.status_rejected_reason")}:</strong>{" "}
                  {status.admin_rejection_reason ||
                    t("gdpr.status_no_reason")}
                </div>
                {status.admin_confirmed_at && (
                  <div className="mt-4 text-12 color-text-muted">
                    {t("gdpr.status_rejected_at", {
                      date: fmt(status.admin_confirmed_at),
                    })}
                  </div>
                )}
              </>
            }
          />
        );
      default:
        return null;
    }
  };

  return (
    <Space orientation="vertical" size="medium" className="w-full">
      {renderStatusBanner()}
      <Space wrap>
        <Button
          size="small"
          icon={<DownloadIcon />}
          loading={exporting}
          onClick={handleExport}
        >
          {t("gdpr.export_json")}
        </Button>
        <Button
          size="small"
          danger
          icon={<DeleteIcon />}
          onClick={onRequestDeletion}
          disabled={isStaff || status?.state === "pending_admin"}
        >
          {t("gdpr.request_deletion")}
        </Button>
      </Space>
      {isStaff && (
        <Typography.Text type="secondary">
          {t("gdpr.deletion_staff_hint")}
        </Typography.Text>
      )}
    </Space>
  );
}
