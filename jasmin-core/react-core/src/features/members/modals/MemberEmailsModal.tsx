import type { FC } from "react";
import { useMemo } from "react";
import { Modal } from "antd";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import { ReadOnlyReportTable } from "@shared/tables";
import { useTranslation } from "react-i18next";
import { useCommissioningMembersEmailsList } from "@shared/api/generated/commissioning/commissioning";
import type { MemberEmailLog } from "@shared/api/generated/models";
import { useEmailLogColumns } from "../hooks/columns/useEmailLogColumns";

interface MemberEmailsModalProps {
  open: boolean;
  onClose: () => void;
  memberId: string | null;
  memberName?: string;
}

const MemberEmailsModal: FC<MemberEmailsModalProps> = ({
  open,
  onClose,
  memberId,
  memberName,
}) => {
  const { t } = useTranslation();

  // Skip the query until the modal opens. Once the office user opens
  // the modal we keep the result in cache so re-opens are instant.
  // Signature is ``(id, params, {query})``: positional 2 is reserved
  // for orval URL params (none here), positional 3 is the TanStack
  // Query options.
  const { data, isLoading, isError, refetch } =
    useCommissioningMembersEmailsList(memberId ?? "", undefined, {
      query: {
        enabled: !!memberId && open,
      },
    });

  const rows = useMemo<MemberEmailLog[]>(() => data ?? [], [data]);

  const columns = useEmailLogColumns<MemberEmailLog>();

  return (
    <Modal
      title={
        memberName
          ? `${t("members.sent_emails")} — ${memberName}`
          : t("members.sent_emails")
      }
      open={open}
      onCancel={onClose}
      footer={[<ModalCloseFooter key="close" onClose={onClose} />]}
      width={1000}
    >
      <ReadOnlyReportTable<MemberEmailLog>
        columns={columns}
        dataSource={rows}
        rowKey="id"
        loading={isLoading}
        loadError={isError}
        onRetry={() => void refetch()}
        pagination={{ pageSize: 20 }}
        emptyText={t("members.no_emails_sent")}
      />
    </Modal>
  );
};

export default MemberEmailsModal;
