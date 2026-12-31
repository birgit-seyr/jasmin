import { CancelMembershipModal } from "@features/members/modals";
import CorrectExitDateModal from "@features/members/modals/CorrectExitDateModal";
import type { MemberRecord } from "@features/members/pages/types";
import type { Member } from "@shared/api/generated/models";

interface MembershipExitModalsProps {
  /** The member whose exit the office works on; `null` closes both dialogs. */
  record: MemberRecord | null;
  onClose: () => void;
  onCancelled: (memberId: string | undefined) => void;
  onCorrected: (member: Member) => void;
}

/** The members list's exit dialogs: cancel a running membership, or correct
 *  the exit date of a cancelled one. */
export default function MembershipExitModals({
  record,
  onClose,
  onCancelled,
  onCorrected,
}: MembershipExitModalsProps) {
  const isCancelled = !!record?.cancelled_at;
  const memberName = record
    ? `${record.first_name || ""} ${record.last_name || ""}`.trim()
    : undefined;

  return (
    <>
      <CancelMembershipModal
        open={record !== null && !isCancelled}
        onClose={onClose}
        memberId={record?.id}
        memberName={memberName}
        onCancelled={() => onCancelled(record?.id)}
      />
      <CorrectExitDateModal
        open={isCancelled}
        onClose={onClose}
        memberId={record?.id}
        memberName={memberName}
        exitDate={record?.cancelled_effective_at}
        onCorrected={onCorrected}
      />
    </>
  );
}
