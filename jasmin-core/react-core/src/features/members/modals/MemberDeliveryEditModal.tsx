import { Button, Checkbox, Form, Modal, Select, Space, Typography } from "antd";
import { mondayOfIsoWeek, toApiDate } from "@shared/utils";
import { FC, useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  useDateFormat,
  useDeliveryStationDays,
  useTenant,
} from "@hooks/index";
import { useEnterToSubmit } from "@shared/modals/shared";
import type {
  ShareDelivery,
  Subscription,
} from "@shared/api/generated/models";
import { useMemberDeliveryEditModal } from "../hooks/modals/useMemberDeliveryEditModal";
import { useMemberDeliveryChangeRules } from "../hooks/useMemberDeliveryChangeRules";

interface MemberDeliveryEditModalProps {
  visible: boolean;
  onCancel: () => void;
  onSuccess: () => void;
  delivery: ShareDelivery | null;
  /** The member on their own page: only what they may change, with what is
   *  left of their jokers, saved through their own endpoint. */
  selfService?: boolean;
  /** The delivery's subscription, whose jokers the member draws on. */
  subscription?: Subscription;
}

// A type, not an interface: it is handed to `t()` as interpolation values,
// which take only types that admit an index signature.
type JokersLeft = { left: number; total: number };

/** The jokers and donation jokers a subscription has left, for a member. */
function jokersLeft(subscription: Subscription | undefined): {
  jokers?: JokersLeft;
  donationJokers?: JokersLeft;
} {
  if (!subscription) return {};
  const left = (taken: number, total: number) => ({
    left: Math.max(total - taken, 0),
    total,
  });
  return {
    jokers: left(subscription.jokers_taken, subscription.amount_of_jokers),
    donationJokers: left(
      subscription.donation_jokers_taken,
      subscription.amount_of_donation_jokers,
    ),
  };
}

/** Which fields the dialog shows: the office every one its tenant uses, a
 *  member only what they may change on this delivery. */
function useShownFields(delivery: ShareDelivery | null, selfService: boolean) {
  const { getSetting } = useTenant();
  const memberRules = useMemberDeliveryChangeRules();
  if (selfService) {
    return {
      station: memberRules.allowsStationChange,
      joker: !!delivery && memberRules.offersJokers(delivery),
      donationJoker: !!delivery && memberRules.offersDonationJokers(delivery),
    };
  }
  return {
    station: true,
    joker:
      Boolean(getSetting("uses_jokers", true)) &&
      (delivery?.amount_of_jokers ?? 0) > 0,
    donationJoker:
      Boolean(getSetting("uses_donation_jokers", false)) &&
      (delivery?.amount_of_donation_jokers ?? 0) > 0,
  };
}

/** A joker checkbox; for a member with what is left, and disabled once none
 *  is left unless this delivery holds one. */
function JokerField({
  name,
  label,
  left,
  leftText,
  takenHere,
}: {
  name: "joker_taken" | "donation_joker_taken";
  label: string;
  left?: JokersLeft;
  leftText?: string;
  takenHere: boolean;
}) {
  return (
    <Form.Item name={name} valuePropName="checked" extra={leftText}>
      <Checkbox disabled={left?.left === 0 && !takenHere}>{label}</Checkbox>
    </Form.Item>
  );
}

/** The last day a member may change the delivery. */
function MemberChangeDeadline({ deadline }: { deadline?: string | null }) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  if (!deadline) return null;
  return (
    <Typography.Paragraph type="secondary">
      {t("members.changes_possible_until", { date: formatDate(deadline) })}
    </Typography.Paragraph>
  );
}

const MemberDeliveryEditModal: FC<MemberDeliveryEditModalProps> = ({
  visible,
  onCancel,
  onSuccess,
  delivery,
  selfService = false,
  subscription,
}) => {
  const { t } = useTranslation();
  const {
    form,
    isVisible,
    loading,
    currentDelivery,
    openModal,
    closeModal,
    saveDelivery,
  } = useMemberDeliveryEditModal({ selfService });
  const shown = useShownFields(delivery, selfService);
  const { jokers, donationJokers } = jokersLeft(
    selfService ? subscription : undefined,
  );

  const deliveryYear = delivery?.year;
  const deliveryWeek = delivery?.delivery_week;
  const deliveryDayNumber = delivery?.delivery_day_number;
  const currentStationDay = delivery?.delivery_station_day;
  const currentStationName = delivery?.delivery_station_name;

  // Compute the delivery date from year + week + day_number to filter the
  // active delivery station days
  const deliveryDate = useMemo(() => {
    if (!deliveryYear || !deliveryWeek) return undefined;
    const d = mondayOfIsoWeek(deliveryYear, deliveryWeek).add(
      deliveryDayNumber ?? 0,
      "day",
    );
    return toApiDate(d)!;
  }, [deliveryYear, deliveryWeek, deliveryDayNumber]);

  // Pass the delivery's own year/week so ``capacity_by_week`` is keyed for
  // exactly the week we look up below (``num_weeks: 1``). Without this the
  // window defaults to the current week and the lookup misses → capacity
  // filtering silently no-ops.
  const deliveryStationDayParams = useMemo<{
    active_at_date?: string;
    year?: number;
    delivery_week?: number;
    num_weeks?: number;
  }>(() => {
    const params: {
      active_at_date?: string;
      year?: number;
      delivery_week?: number;
      num_weeks?: number;
    } = {};
    if (deliveryDate) params.active_at_date = deliveryDate;
    if (deliveryYear && deliveryWeek) {
      params.year = deliveryYear;
      params.delivery_week = deliveryWeek;
      params.num_weeks = 1;
    }
    return params;
  }, [deliveryDate, deliveryYear, deliveryWeek]);

  const { deliveryStationDays, loading: deliveryStationDaysLoading } =
    useDeliveryStationDays(deliveryStationDayParams);

  // Build week key for capacity lookup
  const weekKey =
    deliveryYear && deliveryWeek ? `${deliveryYear}-${deliveryWeek}` : undefined;

  // Every station-day running that week — across ALL weekdays, not just the
  // delivery's current day — so a delivery can be moved to a different day
  // (the backend re-points its Share to that day). Each label carries the
  // weekday, and full ones are greyed out (disabled) below rather than hidden.
  // A member sees only those they may move to; the assigned one always stays.
  const { mayPickStationDay } = useMemberDeliveryChangeRules();
  const filteredOptions = useMemo(
    () =>
      selfService && delivery
        ? deliveryStationDays.filter(
            (stationDay) =>
              stationDay.value === delivery.delivery_station_day ||
              mayPickStationDay(stationDay, delivery),
          )
        : deliveryStationDays,
    [selfService, delivery, deliveryStationDays, mayPickStationDay],
  );

  // Build select options, with a fallback for the current value while loading
  const selectOptions = useMemo(() => {
    const mapped = filteredOptions.map((stationDay) => {
      const cap = weekKey ? stationDay.capacity_by_week?.[weekKey] : undefined;
      const isFull = cap != null && cap.free <= 0;
      return {
        value: stationDay.value,
        label: stationDay.label,
        free: cap?.free,
        // Grey out full station-days — but never the one already assigned.
        disabled: isFull && stationDay.value !== currentStationDay,
      };
    });
    // If loading and current value isn't in options yet, add a placeholder option
    if (
      deliveryStationDaysLoading &&
      currentStationDay &&
      !mapped.some((o) => o.value === currentStationDay)
    ) {
      mapped.unshift({
        value: currentStationDay,
        label: currentStationName ?? t("common.loading"),
        free: undefined,
        disabled: false,
      });
    }
    return mapped;
  }, [
    filteredOptions,
    deliveryStationDaysLoading,
    currentStationDay,
    currentStationName,
    weekKey,
    t,
  ]);

  const stationChanged =
    Form.useWatch("delivery_station_day", form) !==
    currentDelivery?.delivery_station_day;

  useEffect(() => {
    if (visible && delivery && !isVisible) {
      openModal(delivery);
    } else if (!visible && isVisible) {
      closeModal();
    }
  }, [visible, delivery, isVisible, openModal, closeModal]);

  const handleSave = () =>
    saveDelivery(() => {
      onSuccess();
      onCancel();
    });

  const handleCancel = () => {
    closeModal();
    onCancel();
  };

  const handleKeyDown = useEnterToSubmit(handleSave);

  return (
    <Modal
      title={t("members.edit_delivery")}
      open={isVisible}
      onCancel={handleCancel}
      footer={
        <Space>
          <Button onClick={handleCancel}>{t("common.cancel")}</Button>
          <Button type="primary" onClick={handleSave} loading={loading}>
            {t("common.save")}
          </Button>
        </Space>
      }
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        onKeyDown={handleKeyDown}
        onValuesChange={(changed) => {
          // A delivery is either skipped (joker) or donated (donation
          // joker), never both — checking one clears the other.
          if (changed.joker_taken === true) {
            form.setFieldValue("donation_joker_taken", false);
          }
          if (changed.donation_joker_taken === true) {
            form.setFieldValue("joker_taken", false);
          }
        }}
      >
        {selfService && (
          <MemberChangeDeadline deadline={delivery?.member_change_deadline} />
        )}
        {shown.station && (
          <Form.Item name="delivery_station_day" label={t("delivery.station")}>
            <Select
              loading={deliveryStationDaysLoading}
              options={selectOptions}
              optionRender={(option) => (
                <div>
                  <div>{option.label}</div>
                  {option.data.free != null && (
                    <div className="text-2xs color-primary">
                      {t("delivery.free_spots_remaining", {
                        count: option.data.free as number,
                      })}
                    </div>
                  )}
                </div>
              )}
              placeholder={t("delivery.select_station")}
            />
          </Form.Item>
        )}
        {shown.station && stationChanged && (
          <Form.Item name="apply_to_future" valuePropName="checked">
            <Checkbox>{t("members.apply_station_to_future")}</Checkbox>
          </Form.Item>
        )}
        {shown.joker && (
          <JokerField
            name="joker_taken"
            label={t("delivery.joker_taken")}
            left={jokers}
            leftText={jokers && t("members.jokers_left", jokers)}
            takenHere={Boolean(currentDelivery?.joker_taken)}
          />
        )}
        {shown.donationJoker && (
          <JokerField
            name="donation_joker_taken"
            label={t("delivery.donation_joker_taken")}
            left={donationJokers}
            leftText={
              donationJokers && t("members.donation_jokers_left", donationJokers)
            }
            takenHere={Boolean(currentDelivery?.donation_joker_taken)}
          />
        )}
      </Form>
    </Modal>
  );
};

export default MemberDeliveryEditModal;
