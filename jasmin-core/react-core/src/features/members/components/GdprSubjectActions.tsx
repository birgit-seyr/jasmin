import { useQueryClient } from "@tanstack/react-query";
import { Button, Card, Divider, Space, Typography } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { getCommissioningMembersRetrieveQueryKey } from "@shared/api/generated/commissioning/commissioning";
import {
  gdprAdminMembersSubjectAccessRetrieve,
  gdprAdminResellersSubjectAccessRetrieve,
  gdprAdminUsersSubjectAccessRetrieve,
} from "@shared/api/generated/gdpr/gdpr";
import { useRoles } from "@shared/auth";
import { useAuth } from "@shared/contexts/AuthContext";
import { DeleteIcon, DownloadIcon } from "@shared/icons";
import { useCapability } from "@hooks/index";
import { downloadBlob, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

import EraseSubjectModal from "../modals/EraseSubjectModal";

const { Paragraph, Text } = Typography;

/** Whom the office's data-protection actions are about. */
export interface GdprSubject {
  kind: "member" | "reseller" | "user";
  id: string;
}

function retrievePersonalData({ kind, id }: GdprSubject) {
  switch (kind) {
    case "member":
      return gdprAdminMembersSubjectAccessRetrieve(id);
    case "reseller":
      return gdprAdminResellersSubjectAccessRetrieve(id);
    case "user":
      return gdprAdminUsersSubjectAccessRetrieve(id);
  }
}

interface GdprSubjectActionsProps {
  subject: GdprSubject;
  /** Called after the subject's personal data has been erased. */
  onErased?: () => void;
}

/**
 * The office answers a data-protection request the person made by email,
 * letter, phone or in person — also for someone without a login: export
 * their personal data (Art. 15) or erase it (Art. 17). Both ask for the
 * password again (step-up).
 */
export default function GdprSubjectActions({
  subject,
  onErased,
}: GdprSubjectActionsProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const [exporting, setExporting] = useState(false);
  const [eraseOpen, setEraseOpen] = useState(false);

  if (!isOffice) return null;

  const handleExport = async () => {
    setExporting(true);
    try {
      const bundle = await retrievePersonalData(subject);
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: "application/json",
      });
      downloadBlob(blob, `personal-data-${subject.kind}-${subject.id}.json`);
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.action_failed")));
    } finally {
      setExporting(false);
    }
  };

  return (
    <>
      <Space wrap>
        <Button
          icon={<DownloadIcon />}
          loading={exporting}
          onClick={handleExport}
        >
          {t("gdpr.office_actions.export")}
        </Button>
        <Button
          danger
          icon={<DeleteIcon />}
          onClick={() => setEraseOpen(true)}
        >
          {t("gdpr.office_actions.erase")}
        </Button>
      </Space>
      <EraseSubjectModal
        open={eraseOpen}
        subject={subject}
        onClose={() => setEraseOpen(false)}
        onErased={onErased}
      />
    </>
  );
}

/** The office's data-protection actions on a member's page. */
export function MemberDataProtectionCard({ memberId }: { memberId: string }) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  const offersGdpr = useCapability("gdpr");
  if (!isOffice || !offersGdpr) return null;

  return (
    <Card title={t("gdpr.office_actions.title")} className="section-card mt-24">
      <Paragraph type="secondary">
        {t("gdpr.office_actions.description")}
      </Paragraph>
      <GdprSubjectActions
        subject={{ kind: "member", id: memberId }}
        onErased={() =>
          queryClient.invalidateQueries({
            queryKey: getCommissioningMembersRetrieveQueryKey(memberId),
          })
        }
      />
    </Card>
  );
}

/** The office's data-protection actions in a reseller's account dialog. */
export function ResellerDataProtection({
  reseller,
}: {
  reseller: { id?: unknown } | null;
}) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const offersGdpr = useCapability("gdpr");
  if (!isOffice || !offersGdpr || !reseller?.id) return null;

  return (
    <>
      <Divider />
      <Text strong>{t("gdpr.office_actions.title")}</Text>
      <Paragraph type="secondary">
        {t("gdpr.office_actions.description")}
      </Paragraph>
      <GdprSubjectActions
        subject={{ kind: "reseller", id: String(reseller.id) }}
      />
    </>
  );
}

interface LoginDataProtectionProps {
  user: {
    id: string;
    member_id?: string | null;
    reseller_id?: string | null;
  } | null;
  onErased?: () => void;
}

/**
 * An admin's data-protection actions for a login that belongs to no member
 * or reseller. One that does has them on the member's page or in the
 * reseller's dialog, and the admin's own data is under "My data".
 */
export function LoginDataProtection({
  user,
  onErased,
}: LoginDataProtectionProps) {
  const { t } = useTranslation();
  const { isAdmin } = useRoles();
  const { user: signedIn } = useAuth();
  const offersGdpr = useCapability("gdpr");
  if (!isAdmin || !offersGdpr || !user) return null;
  if (user.member_id || user.reseller_id || user.id === signedIn?.id) {
    return null;
  }

  return (
    <>
      <Divider />
      <Text strong>{t("gdpr.office_actions.title")}</Text>
      <Paragraph type="secondary">
        {t("gdpr.office_actions.login_description")}
      </Paragraph>
      <GdprSubjectActions
        subject={{ kind: "user", id: user.id }}
        onErased={onErased}
      />
    </>
  );
}
