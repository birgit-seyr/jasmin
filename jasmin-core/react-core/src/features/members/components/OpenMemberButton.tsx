import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { useRoles } from "@shared/auth";
import { OpenRecordIcon } from "@shared/icons";
import { IconActionButton } from "@shared/ui";

interface OpenMemberButtonProps {
  memberId: string | null | undefined;
}

function MemberPageArrow({ memberId }: { memberId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  return (
    <span className="open-record">
      <IconActionButton
        icon={<OpenRecordIcon />}
        label={t("members.view_details")}
        onClick={() => navigate(`/members/members/${memberId}`)}
      />
    </span>
  );
}

/**
 * The arrow after a member's name that opens the member's page, for the
 * office. A member has too much for a dialog, so it leads to the page.
 */
export default function OpenMemberButton({ memberId }: OpenMemberButtonProps) {
  const { isOffice } = useRoles();
  if (!isOffice || !memberId) return null;
  return <MemberPageArrow memberId={memberId} />;
}
