import { useCurrency, useDateFormat } from "@hooks/index";
import { useCommissioningMyMemberDataRetrieve } from "@shared/api/generated/commissioning/commissioning";
import type { Member } from "@shared/api/generated/models";
import { useMemberSelfService } from "@shared/auth";
import { LoadFailedAlert, LoadingState } from "@shared/ui";
import { Alert, Badge, Button, Card, Typography } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { loadStateOf } from "../utils/loadState";

const { Text } = Typography;

interface CoopSharesCardProps {
  member: Member;
  /** Opens the CoopSharesModal to view / subscribe ("zeichnen") shares. */
  onManage: () => void;
}

/**
 * Member-detail summary of the member's cooperative equity (Genossenschafts-
 * anteile). Office viewers see the live total + a manage button. The member's
 * own self-view splits confirmed (owned) shares from pending ones they just
 * subscribed and that still await office confirmation.
 */
export default function CoopSharesCard({
  member,
  onManage,
}: CoopSharesCardProps) {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  // The member's own view of their equity, or the office's.
  const selfService = useMemberSelfService(member.id);
  const { formatDate } = useDateFormat();

  // Member self-view: fetch the per-share data so we can split confirmed
  // (owned equity) from pending (subscribed, awaiting office confirmation).
  // Office viewers use the server-computed ``coop_shares_total`` on the member.
  const myDataQuery = useCommissioningMyMemberDataRetrieve({
    query: { enabled: selfService },
  });
  const myData = myDataQuery.data;
  const sharesState = selfService ? loadStateOf(myDataQuery) : "loaded";

  const { confirmedShares, confirmedValue, pendingShares, liveShares } =
    useMemo(() => {
      const live = (myData?.coop_shares ?? []).filter((s) => !s.cancelled_at);
      const confirmed = live.filter((s) => s.admin_confirmed);
      const shares = (rows: typeof live) =>
        rows.reduce((acc, s) => acc + Number(s.amount_of_coop_shares ?? 0), 0);
      return {
        confirmedShares: shares(confirmed),
        // Each share at the value it was subscribed at.
        confirmedValue: confirmed.reduce(
          (acc, s) =>
            acc +
            Number(s.amount_of_coop_shares ?? 0) *
              Number(s.value_one_coop_share ?? 0),
          0,
        ),
        pendingShares: shares(live.filter((s) => !s.admin_confirmed)),
        liveShares: live,
      };
    }, [myData]);

  // Coop shares still awaiting office confirmation for this member (annotated
  // on the member row). Drives the gold pending badge on the manage button so
  // the sidebar's "N pending" count is traceable to the members who own them.
  const pendingCoopSharesCount = Number(member.coop_shares_pending_count ?? 0);

  // For the member, the headline figure is their CONFIRMED equity; the office
  // figure (``coop_shares_total``) already nets out cancelled shares.
  const totalShares = selfService
    ? confirmedShares
    : Number(member.coop_shares_total ?? 0);
  const pending = selfService ? pendingShares : 0;
  // Every share at the value it was subscribed at; the office figure
  // (``coop_shares_value``) is computed the same way on the server.
  const totalValue = selfService
    ? confirmedValue
    : Number(member.coop_shares_value ?? 0);

  // Membership lifecycle: entry date (GenG §30 Eintrittsdatum) and, once the
  // member has left, the exit date. (Per-share payback due / paid-back dates
  // are not in the member self-view bundle — they're shown in the manage modal;
  // surface them here later by adding the two fields to MyDataCoopShare.)
  const entryDate = member.entry_date ?? null;
  const cancelledEffectiveAt = member.cancelled_effective_at ?? null;
  const paybackDueDate = member.payback_due_date;

  return (
    <Card
      className="section-card"
      title={t("members.my_membership")}
      extra={
        // A member who has left the co-op can't subscribe new shares (the
        // backend rejects with MemberAlreadyCancelled) — hide the entry point
        // in their self-view. The office keeps it: their modal gates adding.
        selfService && cancelledEffectiveAt ? null : (
          <Badge
            count={pendingCoopSharesCount}
            color="gold"
            title={t("members.coop_shares_awaiting_confirmation", {
              count: pendingCoopSharesCount,
            })}
          >
            <Button onClick={onManage} size="small">
              {t("members.subscribe_coop_shares")}
            </Button>
          </Badge>
        )
      }
    >
      {sharesState === "loading" && <LoadingState />}
      {sharesState === "failed" && (
        <LoadFailedAlert onRetry={() => void myDataQuery.refetch()} />
      )}
      {sharesState === "loaded" && (
        <div className="coop-shares-headline">
          {t("members.coop_shares_headline", {
            count: totalShares,
            value: formatCurrency(totalValue),
          })}
        </div>
      )}
      {entryDate && member.admin_confirmed && (
        <Text type="secondary" className="d-block">
          {t("members.entered_on", { date: formatDate(entryDate) })}
        </Text>
      )}

      {/* Per-purchase payment status (member self-view): paid shares show their
          paid-on date in grey; unpaid ones show the due date in amber. */}
      {selfService && liveShares.length > 0 && (
        <div className="coop-share-purchases">
          {liveShares.map((s) => {
            const amount = Number(s.amount_of_coop_shares ?? 0);
            return (
              <div key={s.id} className="coop-share-purchase-row">
                <Text type="secondary" className="text-sm">
                  {t("members.coop_share_purchase", { n: amount })}
                </Text>
                {s.paid_at ? (
                  <Text type="secondary" className="text-sm">
                    {t("members.coop_share_paid_on", {
                      date: formatDate(s.paid_at),
                    })}
                  </Text>
                ) : (
                  <Text type="warning" className="text-sm">
                    {s.due_date
                      ? t("members.coop_share_due_by", {
                          date: formatDate(s.due_date),
                        })
                      : t("members.coop_share_not_paid")}
                  </Text>
                )}
              </div>
            );
          })}
        </div>
      )}

      {cancelledEffectiveAt && (
        <Alert
          className="mt-16"
          type="warning"
          showIcon
          title={
            <>
              <span>
                {t("members.cancelled_effective_at")}:{" "}
                <strong>{formatDate(cancelledEffectiveAt)}</strong>
                {paybackDueDate && (
                  <>
                    <br />
                    {t("members.payback_due_date")}:{" "}
                    <strong>{formatDate(paybackDueDate)}</strong>
                  </>
                )}
              </span>
            </>
          }
        />
      )}

      {pending > 0 && (
        <Alert
          className="mt-16"
          type="info"
          showIcon
          title={t("members.coop_pending_banner", { count: pending })}
        />
      )}
    </Card>
  );
}
