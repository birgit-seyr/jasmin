import { useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Space, Statistic, Typography } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getCommissioningMembersRetrieveQueryKey,
  getCommissioningMyMemberDataRetrieveQueryKey,
  useCommissioningMyCoopSharesSubscribeCreate,
  useCommissioningMyMemberDataRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import ConsentBlock, { ConsentDocumentKind } from "@shared/consent/ConsentBlock";
import { useCurrentConsentDoc } from "@shared/consent/useCurrentConsentDoc";
import LoadFailedAlert from "@shared/ui/LoadFailedAlert";
import NumberInput from "@shared/ui/NumberInput";
import { getErrorMessage } from "@shared/utils/apiError";
import { blockNonNumericKeys } from "@shared/utils/numberFormat";
import { useCurrency, useNumberFormat, useTenant } from "@hooks/index";
import { loadStateOf } from "../utils/loadState";

const { Text } = Typography;

interface MemberCoopSharesModalProps {
  open: boolean;
  onClose: () => void;
  memberId: string;
  /** Exit date if the membership is cancelled — blocks subscribing new shares. */
  memberCancelledEffectiveAt?: string | null;
}

/**
 * Member self-service cooperative-share subscription ("Zeichnung"). The member
 * picks how many shares to subscribe; the share is created pending office
 * confirmation (admin_confirmed=False) via the member-scoped endpoint. When the
 * tenant has uploaded a Zeichnungsvertrag, the member must acknowledge it
 * before submitting. Office users use the richer (editable) CoopSharesModal.
 */
export default function MemberCoopSharesModal({
  open,
  onClose,
  memberId,
  memberCancelledEffectiveAt = null,
}: MemberCoopSharesModalProps) {
  const { t, i18n } = useTranslation();
  const { getSetting } = useTenant();
  const { formatCurrency } = useCurrency();
  const { format } = useNumberFormat();
  const formatShares = (shares: number) =>
    format(shares, shares % 1 === 0 ? 0 : 2);
  const queryClient = useQueryClient();
  const locale = i18n.language || "de";

  const [amount, setAmount] = useState<number | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const valueOneRaw = getSetting("value_one_coop_share");
  const valueOne = valueOneRaw == null ? 0 : Number(valueOneRaw);

  // Current CONFIRMED holdings (owned equity) — same authoritative source as
  // the member card, so the "you currently hold X" figure is always correct
  // and consistent. Pending shares aren't owned yet, so they're not counted
  // here; the shares being subscribed now are themselves pending until the
  // office confirms them (see the note below). Until they are known the dialog
  // names no total; subscribing works without them.
  const myDataQuery = useCommissioningMyMemberDataRetrieve({
    query: { enabled: open },
  });
  const myData = myDataQuery.data;
  const holdingsState = loadStateOf(myDataQuery);
  // Held shares count at the value each was subscribed at; the shares being
  // subscribed now take the tenant's current value.
  const { currentTotal, currentValue } = useMemo(() => {
    const held = (myData?.coop_shares ?? []).filter(
      (s) => s.admin_confirmed && !s.cancelled_at,
    );
    return {
      currentTotal: held.reduce(
        (acc, s) => acc + Number(s.amount_of_coop_shares ?? 0),
        0,
      ),
      currentValue: held.reduce(
        (acc, s) =>
          acc +
          Number(s.amount_of_coop_shares ?? 0) *
            Number(s.value_one_coop_share ?? 0),
        0,
      ),
    };
  }, [myData]);

  const reset = () => {
    setAmount(null);
    setAgreed(false);
    setSubmitError(null);
  };

  const { mutate, isPending } = useCommissioningMyCoopSharesSubscribeCreate({
    mutation: {
      // The dialog shows the error itself, so the app-wide toast stays silent.
      meta: { silent: true },
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getCommissioningMembersRetrieveQueryKey(memberId),
        });
        // The member self-view card splits confirmed/pending from my_member_data.
        void queryClient.invalidateQueries({
          queryKey: getCommissioningMyMemberDataRetrieveQueryKey(),
        });
        reset();
        onClose();
      },
      onError: (err) => {
        setSubmitError(getErrorMessage(err, t("members.coop_subscribe_error")));
      },
    },
  });

  // A published coop-share contract (ConsentKind.coop_contract) is a
  // first-class consent document: while one is in force, in any language, the
  // member must agree, and the backend records a ConsentRecord as proof. No
  // document → no gate.
  const { doc: contractDoc, isLoading: contractLoading } =
    useCurrentConsentDoc("coop_contract");
  const contractRequired = Boolean(contractDoc);
  // A member who has left the co-op cannot subscribe new shares (the backend
  // rejects with MemberAlreadyCancelled) — block submit + explain why.
  const memberCancelled = !!memberCancelledEffectiveAt;
  const canSubmit =
    !!amount &&
    amount > 0 &&
    !contractLoading &&
    (!contractRequired || agreed) &&
    !isPending &&
    !memberCancelled;
  const newTotal = currentTotal + (amount ?? 0);

  const handleSubmit = () => {
    if (!amount || amount <= 0) return;
    setSubmitError(null);
    mutate({
      data: { amount_of_coop_shares: String(amount), agreed_to_contract: agreed },
    });
  };

  return (
    <Modal
      open={open}
      onCancel={() => {
        reset();
        onClose();
      }}
      title={t("members.subscribe_coop_shares")}
      okText={t("members.subscribe_coop_shares")}
      onOk={handleSubmit}
      okButtonProps={{ disabled: !canSubmit, loading: isPending }}
    >
      <Space orientation="vertical" size="medium" className="w-full">
        {memberCancelled && (
          <Alert
            type="warning"
            showIcon
            title={t("members.coop_subscribe_member_cancelled")}
          />
        )}
        {holdingsState === "failed" ? (
          <LoadFailedAlert onRetry={() => void myDataQuery.refetch()} />
        ) : (
          <Space size="large">
            <Statistic
              title={t("members.shares_current_total")}
              value={formatShares(currentTotal)}
              loading={holdingsState === "loading"}
            />
            {valueOne > 0 && (
              <Statistic
                title={t("members.coop_shares_total_value")}
                value={formatCurrency(currentValue)}
                loading={holdingsState === "loading"}
              />
            )}
          </Space>
        )}

        <div>
          <Text>{t("members.coop_subscribe_amount_label")}</Text>
          <NumberInput
            aria-label={t("members.coop_subscribe_amount_label")}
            min={1}
            step={1}
            precision={0}
            value={amount}
            onChange={setAmount}
            className="w-full"
            // Integer-only: hard-block non-digit keystrokes (the field
            // otherwise only coerces on blur).
            onKeyDown={blockNonNumericKeys({ allowDecimal: false })}
          />
        </div>

        {holdingsState === "loaded" && !!amount && amount > 0 && valueOne > 0 && (
          <Text type="secondary">
            {t("members.coop_subscribe_new_total", {
              total: formatShares(newTotal),
            })}{" "}
            —{" "}
            {formatCurrency(currentValue + amount * valueOne)}
          </Text>
        )}

        {contractRequired && (
          <ConsentBlock
            kind={ConsentDocumentKind.coop_contract}
            locale={locale}
            // The contract in force may be in neither the member's language
            // nor the farm's, after the farm changed its own.
            fallbackLocale={contractDoc?.locale}
            checked={agreed}
            onChange={(checked) => setAgreed(checked)}
          />
        )}

        <Alert
          type="info"
          showIcon
          title={t("members.coop_subscribe_pending_note")}
        />

        {submitError && <Alert type="error" showIcon title={submitError} />}
      </Space>
    </Modal>
  );
}
