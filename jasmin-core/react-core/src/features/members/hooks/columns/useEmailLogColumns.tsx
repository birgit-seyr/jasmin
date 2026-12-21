import type { TableColumnsType } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useTimeFormat } from "@hooks/index";
import EmailStatusTag from "../../components/EmailStatusTag";
import { useEmailPurposeLabel } from "../useEmailPurposeLabel";

/** The fields of a logged email that every email list shows. */
interface LoggedEmail {
  created_at: string;
  subject: string;
  purpose: string;
  status: string;
  sent_at: string | null;
}

interface EmailLogColumnsOptions {
  /** Adds the recipient, for a list of everyone's emails. */
  showRecipient?: boolean;
}

/** The columns of a list of logged emails, newest first. */
export function useEmailLogColumns<Row extends LoggedEmail>({
  showRecipient = false,
}: EmailLogColumnsOptions = {}): TableColumnsType<Row> {
  const { t } = useTranslation();
  const { formatDateTime } = useTimeFormat();
  const purposeLabel = useEmailPurposeLabel();

  return useMemo<TableColumnsType<Row>>(
    () => [
      {
        title: t("logging.created"),
        dataIndex: "created_at",
        key: "created_at",
        width: "11em",
        defaultSortOrder: "descend",
        sorter: (a, b) => a.created_at.localeCompare(b.created_at),
        render: (value: string) => formatDateTime(value),
      },
      ...(showRecipient
        ? [
            {
              title: t("email_matrix.recipient"),
              dataIndex: "recipient",
              key: "recipient",
              ellipsis: true,
            },
          ]
        : []),
      {
        title: t("email_matrix.subject"),
        dataIndex: "subject",
        key: "subject",
        ellipsis: true,
      },
      {
        title: t("email_matrix.purpose"),
        dataIndex: "purpose",
        key: "purpose",
        sorter: (a, b) =>
          purposeLabel(a.purpose).localeCompare(purposeLabel(b.purpose)),
        render: (value: string) => purposeLabel(value),
      },
      {
        title: t("email_matrix.status_col"),
        dataIndex: "status",
        key: "status",
        width: "9em",
        render: (value: string) => <EmailStatusTag status={value} />,
      },
      {
        title: t("email_matrix.sent_at"),
        dataIndex: "sent_at",
        key: "sent_at",
        width: "11em",
        render: (value: string | null) => (value ? formatDateTime(value) : "—"),
      },
    ],
    [t, formatDateTime, purposeLabel, showRecipient],
  );
}
