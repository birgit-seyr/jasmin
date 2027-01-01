import { Form } from "antd";
import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareDeliveryMemberChangeCreate,
  commissioningShareDeliveryPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  ShareDelivery,
  ShareDeliveryMemberChangeRequest,
} from "@shared/api/generated/models";
import { useDateFormat } from "@hooks/index";
import { useModalMutation } from "@shared/modals/shared/useModalMutation";
import { notify } from "@shared/utils";
import { formatStationDayLabel } from "@shared/utils/stationDayLabel";

type DeliveryRecord = ShareDelivery;

/**
 * The delivery dialog's form and save. `selfService` saves through the
 * member's own `member_change` endpoint, which holds the member's deadline and
 * joker allowance; the office saves through the plain PATCH.
 */
export const useMemberDeliveryEditModal = ({
  selfService = false,
}: { selfService?: boolean } = {}) => {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const [form] = Form.useForm();
  const [isVisible, setIsVisible] = useState(false);
  const { saving: loading, run } = useModalMutation();
  const [deliveryId, setDeliveryId] = useState<string | null>(null);
  const [currentDelivery, setCurrentDelivery] = useState<DeliveryRecord | null>(null);

  const openModal = useCallback(
    (delivery: DeliveryRecord) => {
      setDeliveryId(delivery.id ?? null);
      setCurrentDelivery(delivery);
      form.setFieldsValue({
        delivery_station_day: delivery.delivery_station_day || undefined,
        joker_taken: delivery.joker_taken || false,
        donation_joker_taken: delivery.donation_joker_taken || false,
        apply_to_future: false,
      });
      setIsVisible(true);
    },
    [form]
  );

  const closeModal = useCallback(() => {
    setIsVisible(false);
    form.resetFields();
    setDeliveryId(null);
    setCurrentDelivery(null);
  }, [form]);

  const saveDelivery = useCallback(
    async (onSuccess?: (values: Record<string, unknown>) => void) => {
      let values: Record<string, unknown>;
      try {
        values = await form.validateFields();
      } catch {
        // The form shows its own field errors.
        return;
      }
      // A field the dialog doesn't render is undefined here (jokers off, no
      // station change for a member). Dropping it from the payload preserves
      // whatever the row currently has, instead of silently clearing it.
      const payload: ShareDeliveryMemberChangeRequest =
        selfService && values.delivery_station_day === undefined
          ? {}
          : {
              delivery_station_day: values.delivery_station_day as
                | string
                | undefined,
              apply_to_future: Boolean(values.apply_to_future),
            };
      if (values.joker_taken !== undefined) {
        payload.joker_taken = Boolean(values.joker_taken);
      }
      if (values.donation_joker_taken !== undefined) {
        payload.donation_joker_taken = Boolean(values.donation_joker_taken);
      }
      await run(
        () =>
          selfService
            ? commissioningShareDeliveryMemberChangeCreate(deliveryId!, payload)
            : commissioningShareDeliveryPartialUpdate(deliveryId!, payload),
        {
          successMessage: t("members.delivery_updated_successfully"),
          errorMessage: t("members.delivery_update_failed"),
          onSuccess: ({ renewal_kept_station: kept }) => {
            if (kept) {
              notify.warning(
                t("members.renewal_keeps_station", {
                  date: formatDate(kept.valid_from),
                  station: formatStationDayLabel(t, {
                    delivery_station_short_name: kept.delivery_station_name,
                    delivery_day_number: kept.delivery_day_number,
                  }),
                }),
              );
            }
            onSuccess?.(values);
            closeModal();
          },
        },
      );
    },
    [form, run, deliveryId, closeModal, selfService, formatDate, t]
  );

  return {
    isVisible,
    loading,
    form,
    currentDelivery,
    openModal,
    closeModal,
    saveDelivery,
    t,
  };
};
