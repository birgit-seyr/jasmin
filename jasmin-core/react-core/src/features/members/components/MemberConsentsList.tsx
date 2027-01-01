import { useTimeFormat } from "@hooks/index";
import {
  getCommissioningConsentsListQueryKey,
  getCommissioningMembersRetrieveQueryKey,
  useCommissioningConsentsList,
  useCommissioningConsentsRevokeCreate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  ConsentDocumentSummary,
  ConsentRecord,
  ConsentRecordRevokeRequest,
} from "@shared/api/generated/models";
import { downloadConsentPdf } from "@shared/consent/downloadConsentPdf";
import { isSupersededConsent } from "@shared/consent/supersededConsent";
import {
  CancelIcon,
  CancelledIcon,
  DownloadIcon,
  HistoryIcon,
  SuccessIcon,
} from "@shared/icons";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Input,
  Modal,
  Space,
  Tag,
  Typography,
} from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { LoadFailedAlert, LoadingState } from "@shared/ui";

const { Text } = Typography;

interface MemberConsentsListProps {
  memberId: string;
}

/**
 * Lists every ConsentRecord for the member, with a revoke action on
 * each row the server says can be revoked: an active one that isn't a
 * contract's signature.
 *
 * The server narrows the list to ``memberId`` (``?member=``); a member
 * viewer is scoped to their own consents there whatever the parameter
 * says (``scope_to_member`` in the viewset).
 */
const MemberConsentsList = ({ memberId }: MemberConsentsListProps) => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { formatDateTimeWithFallback } = useTimeFormat();
  const [revokeTarget, setRevokeTarget] = useState<ConsentRecord | null>(null);
  const [revokeReason, setRevokeReason] = useState("");

  const { data, isLoading, refetch } = useCommissioningConsentsList({
    member: memberId,
  });

  const revokeMutation = useCommissioningConsentsRevokeCreate({
    mutation: {
      meta: { silent: true },
      onSuccess: () => {
        // The key without params prefix-matches this member's list.
        void queryClient.invalidateQueries({
          queryKey: getCommissioningConsentsListQueryKey(),
        });
        // Member cache fields (sepa_consent etc.) change server-side
        // when a record is revoked — refresh the member detail too.
        void queryClient.invalidateQueries({
          queryKey: getCommissioningMembersRetrieveQueryKey(memberId),
        });
        setRevokeTarget(null);
        setRevokeReason("");
      },
      // The modal stays open until a revoke succeeds; a failure says why.
      onError: (err) => notify.error(getErrorMessage(err, t("common.action_failed"))),
    },
  });

  const renderKindTag = (kind: ConsentDocumentSummary["kind"] | undefined) => {
    if (!kind) return null;
    const colour: Record<string, string> = {
      privacy: "blue",
      sepa: "geekblue",
      withdrawal: "orange",
      terms: "purple",
    };
    return (
      <Tag color={colour[kind] || "default"}>{t(`consent.kind.${kind}`)}</Tag>
    );
  };

  if (isLoading) {
    return <LoadingState />;
  }

  if (!data) {
    return (
      <LoadFailedAlert
        title={t("consent.load_error")}
        onRetry={() => void refetch()}
      />
    );
  }

  return (
    <>
      {data.length === 0 ? (
        // Just the explanatory text — no big placeholder icon.
        <Text type="secondary">{t("consent.empty")}</Text>
      ) : (
        <ul className="plain-list plain-list--divided">
          {data.map((record) => {
            const active = record.is_active;
            const superseded = isSupersededConsent(record);
            // An inactive consent's state is in the text beside its icon.
            const InactiveIcon = superseded ? HistoryIcon : CancelledIcon;
            return (
              <li key={record.id} className="consent-item">
                {active ? (
                  <SuccessIcon
                    className="consent-status-icon"
                    role="img"
                    aria-label={t("common.active")}
                  />
                ) : (
                  <InactiveIcon className="consent-status-icon consent-status-icon--inactive" />
                )}
                <div className="consent-item__text">
                  <Space wrap>
                    {renderKindTag(record.document?.kind)}
                    <Text strong>
                      {record.document?.title ||
                        `${record.document?.version ?? ""}`}
                    </Text>
                    <Text type="secondary">v{record.document?.version}</Text>
                  </Space>
                  <Space orientation="vertical" size={0}>
                    <Text>
                      {t("consent.consented_at")}:{" "}
                      {formatDateTimeWithFallback(record.consented_at, "—")}
                    </Text>
                    {!active &&
                      record.revoked_at &&
                      (superseded ? (
                        // Closed by a newer consent of the same kind, not
                        // withdrawn.
                        <Text type="secondary">
                          {t("consent.superseded_at")}:{" "}
                          {formatDateTimeWithFallback(record.revoked_at, "—")}
                        </Text>
                      ) : (
                        <Text type="danger">
                          {t("consent.revoked_at")}:{" "}
                          {formatDateTimeWithFallback(record.revoked_at, "—")}
                          {record.revoked_reason
                            ? ` — ${record.revoked_reason}`
                            : ""}
                        </Text>
                      ))}
                  </Space>
                </div>
                <Space wrap>
                  <Button
                    size="small"
                    icon={<DownloadIcon />}
                    onClick={() => downloadConsentPdf(record.document?.id)}
                    disabled={!record.document?.id}
                  >
                    {t("consent.download")}
                  </Button>
                  {record.can_be_revoked && (
                    <Button
                      danger
                      size="small"
                      icon={<CancelIcon />}
                      onClick={() => setRevokeTarget(record)}
                    >
                      {t("consent.revoke")}
                    </Button>
                  )}
                </Space>
              </li>
            );
          })}
        </ul>
      )}

      <Modal
        open={!!revokeTarget}
        title={t("consent.revoke_title")}
        onCancel={() => {
          setRevokeTarget(null);
          setRevokeReason("");
        }}
        onOk={() => {
          if (revokeTarget?.id) {
            revokeMutation.mutate({
              id: revokeTarget.id,
              data: { reason: revokeReason } satisfies ConsentRecordRevokeRequest,
            });
          }
        }}
        okButtonProps={{
          danger: true,
          loading: revokeMutation.isPending,
        }}
        okText={t("consent.revoke")}
      >
        <Space orientation="vertical" className="w-full">
          <Alert
            type="warning"
            showIcon
            title={t("consent.revoke_warning")}
          />
          <Input.TextArea
            rows={3}
            value={revokeReason}
            onChange={(e) => setRevokeReason(e.target.value)}
            placeholder={t("consent.revoke_reason_placeholder")}
            maxLength={200}
            showCount
          />
        </Space>
      </Modal>
    </>
  );
};

export default MemberConsentsList;
