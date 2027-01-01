import { Button } from "antd";
import type { ReactNode } from "react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { subscriptionTermEnd } from "@features/abos/utils/subscriptionTerm";
import { useCommissioningDeliveryStationsDaysList } from "@shared/api/generated/commissioning/commissioning";
import type {
  DeliveryStationDay,
  ShareDelivery,
  Subscription,
} from "@shared/api/generated/models";
import { usePaymentsChargeSchedulesList } from "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule";
import { nextIsoWeek } from "@shared/utils";
import {
  formatStationDayLabel,
  weekdayLabel,
} from "@shared/utils/stationDayLabel";
import {
  useCurrency,
  useDateFormat,
  useShareTypeVariationSizeOptions,
} from "@hooks/index";
import DeliveryStationMemberModal from "../modals/DeliveryStationMemberModal";
import { loadStateOf, type LoadState } from "../utils/loadState";
import { deliveryDate, nextDelivery } from "../utils/memberDeliveries";
import { bucketSubscriptions } from "../utils/memberSubscriptions";
import type { PaymentGroup } from "../utils/paymentGroups";
import {
  groupChargesByDueDate,
  nextPaymentGroup,
} from "../utils/paymentGroups";

interface MemberAtAGlanceProps {
  memberId: string;
  subscriptions: Subscription[];
  subscriptionsLoadState: LoadState;
  /** The member's deliveries of confirmed subscriptions. */
  deliveries: ShareDelivery[];
  deliveriesLoadState: LoadState;
  currentYear: number;
  currentWeek: number;
}

// Prefer the currently-open row (valid_until null); otherwise the later-starting
// one. Used to collapse succeeded/duplicate rows for the same station+weekday.
const isMoreCurrent = (a: DeliveryStationDay, b: DeliveryStationDay) => {
  const aOpen = a.valid_until == null;
  const bOpen = b.valid_until == null;
  if (aOpen !== bOpen) return aOpen;
  return a.valid_from > b.valid_from;
};

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="member-glance__tile">
      <dt className="member-glance__label">{label}</dt>
      {children}
    </div>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <dd className="member-glance__muted">{children}</dd>;
}

/** The line of a tile without a value: `none` once it is known that there is
 *  nothing, until then that it is loading or couldn't be loaded. */
function WithoutValue({ loadState, none }: { loadState: LoadState; none: string }) {
  const { t } = useTranslation();
  if (loadState === "loading") return <Muted>{t("common.loading")}</Muted>;
  if (loadState === "failed") {
    return <Muted>{t("table.load_failed_title")}</Muted>;
  }
  return <Muted>{none}</Muted>;
}

function SubscriptionTile({
  subscriptions,
  loadState,
}: {
  subscriptions: Subscription[];
  loadState: LoadState;
}) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const { active, coming } = useMemo(
    () => bucketSubscriptions(subscriptions),
    [subscriptions],
  );
  // The running subscriptions; without one, those still to start.
  const started = active.length > 0;
  const shown = started ? active : coming;

  return (
    <Tile label={t("members.at_a_glance.subscription")}>
      {shown.length === 0 && (
        <WithoutValue
          loadState={loadState}
          none={t("members.no_active_subscriptions")}
        />
      )}
      {shown.map((subscription) => {
        const name = [
          subscription.share_type_name,
          getShareTypeVariationSizeLabel(
            subscription.share_type_variation_size ?? "",
            subscription.share_type_variation_size_name,
          ),
        ]
          .filter(Boolean)
          .join(" ");
        const quantity =
          subscription.quantity > 1 ? ` · ${subscription.quantity}×` : "";
        const termEnd = subscriptionTermEnd(subscription);
        let term: string | null = null;
        if (!started) {
          term = t("members.from_date", {
            date: formatDate(subscription.valid_from),
          });
        } else if (termEnd) {
          term = t("members.until_date", { date: formatDate(termEnd) });
        }
        return (
          <dd key={subscription.id}>
            <span className="member-glance__value">
              {name}
              {quantity}
            </span>
            {term && <span className="member-glance__sub">{term}</span>}
          </dd>
        );
      })}
    </Tile>
  );
}

function PickupTile({ memberId }: { memberId: string }) {
  const { t } = useTranslation();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  // The station-days of the member's confirmed subscriptions, resolved on the
  // server from each subscription's default station-day.
  const stationDaysQuery = useCommissioningDeliveryStationsDaysList(
    { member: memberId },
    { query: { enabled: !!memberId } },
  );
  const stationDays = stationDaysQuery.data;

  // A subscription may reference an older (succeeded) station-day row while an
  // upcoming delivery uses the current one for the SAME station + weekday:
  // both carry the same label, so keep one row per station and weekday.
  const pickupDays = useMemo(() => {
    const byStationWeekday = new Map<string, DeliveryStationDay>();
    for (const stationDay of stationDays ?? []) {
      const key = `${stationDay.delivery_station}|${stationDay.delivery_day_number}`;
      const existing = byStationWeekday.get(key);
      if (!existing || isMoreCurrent(stationDay, existing)) {
        byStationWeekday.set(key, stationDay);
      }
    }
    return [...byStationWeekday.values()];
  }, [stationDays]);

  return (
    <Tile label={t("members.at_a_glance.pickup")}>
      {pickupDays.length === 0 && (
        <WithoutValue
          loadState={loadStateOf(stationDaysQuery)}
          none={t("members.no_delivery_stations")}
        />
      )}
      {pickupDays.map((stationDay) => (
        <dd key={stationDay.id}>
          <Button
            type="link"
            className="member-glance__link"
            onClick={() => setSelectedId(stationDay.id ?? null)}
          >
            {formatStationDayLabel(t, stationDay)}
          </Button>
        </dd>
      ))}
      <DeliveryStationMemberModal
        stationDayId={selectedId}
        onClose={() => setSelectedId(null)}
      />
    </Tile>
  );
}

function NextDeliveryTile({
  delivery,
  loadState,
  currentYear,
  currentWeek,
}: {
  delivery: ShareDelivery | null;
  loadState: LoadState;
  currentYear: number;
  currentWeek: number;
}) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();

  // While one of the two years is missing, the next delivery may be in it.
  if (!delivery || loadState !== "loaded") {
    return (
      <Tile label={t("members.at_a_glance.next_delivery")}>
        <WithoutValue
          loadState={loadState}
          none={t("members.at_a_glance.no_delivery")}
        />
      </Tile>
    );
  }

  const next = nextIsoWeek(currentYear, currentWeek);
  const isWeek = (year: number, week: number) =>
    delivery.year === year && delivery.delivery_week === week;
  let when = `${t("commissioning.KW")} ${delivery.delivery_week}`;
  if (isWeek(currentYear, currentWeek)) {
    when += ` · ${t("members.at_a_glance.this_week")}`;
  } else if (isWeek(next.year, next.week)) {
    when += ` · ${t("members.at_a_glance.next_week")}`;
  }

  return (
    <Tile label={t("members.at_a_glance.next_delivery")}>
      <dd>
        <span className="member-glance__value">
          {weekdayLabel(t, delivery.delivery_day_number)},{" "}
          {formatDate(deliveryDate(delivery))}
        </span>
        <span className="member-glance__sub">{when}</span>
      </dd>
    </Tile>
  );
}

function NextPaymentTile({
  payment,
  loadState,
}: {
  payment: PaymentGroup | null;
  loadState: LoadState;
}) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { formatCurrency } = useCurrency();

  return (
    <Tile label={t("members.next_payment")}>
      {payment ? (
        <dd>
          <span className="member-glance__value">
            {formatCurrency(payment.total)}
          </span>
          <span className="member-glance__sub">
            {t("members.due_on", { date: formatDate(payment.date) })}
          </span>
        </dd>
      ) : (
        <WithoutValue loadState={loadState} none={t("members.no_payment_due")} />
      )}
    </Tile>
  );
}

/**
 * The four things a member looks up first: what they get, where they pick it
 * up, when the next delivery comes and what they pay next.
 */
export default function MemberAtAGlance({
  memberId,
  subscriptions,
  subscriptionsLoadState,
  deliveries,
  deliveriesLoadState,
  currentYear,
  currentWeek,
}: MemberAtAGlanceProps) {
  const { t } = useTranslation();
  // The same query as the payments card's, so the two share one request.
  const chargesQuery = usePaymentsChargeSchedulesList(
    { member: memberId },
    { query: { enabled: !!memberId } },
  );
  const charges = chargesQuery.data;
  const payment = useMemo(
    () => nextPaymentGroup(groupChargesByDueDate(charges ?? [])),
    [charges],
  );
  const upcoming = useMemo(() => nextDelivery(deliveries), [deliveries]);

  return (
    <section aria-label={t("members.at_a_glance.label")}>
      <dl className="member-glance">
        <SubscriptionTile
          subscriptions={subscriptions}
          loadState={subscriptionsLoadState}
        />
        <PickupTile memberId={memberId} />
        <NextDeliveryTile
          delivery={upcoming}
          loadState={deliveriesLoadState}
          currentYear={currentYear}
          currentWeek={currentWeek}
        />
        <NextPaymentTile
          payment={payment}
          loadState={loadStateOf(chargesQuery)}
        />
      </dl>
    </section>
  );
}
