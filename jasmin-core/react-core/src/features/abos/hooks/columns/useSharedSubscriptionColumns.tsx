/**
 * Column shapes shared between the Subscriptions table (``useSubscriptionListColumns``) and the
 * WaitingListSubscriptions page: display-id, member, share-type-variation, quantity
 * and default-delivery-station-day. One source so the two tables can't
 * drift apart; each page supplies its own data sources, per-row lock rule
 * and layout tweaks (widths / alignment) and keeps its page-specific
 * columns (admin status, waiting-list position, ...) local.
 */

import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  SelectOption,
} from "@shared/tables/BasicEditableTable/types";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import OpenDeliveryStationButton from "@features/commissioning/components/OpenDeliveryStationButton";
import OpenShareTypeVariationsButton from "@features/commissioning/components/OpenShareTypeVariationsButton";
import OpenMemberButton from "@features/members/components/OpenMemberButton";
import type { TFunction } from "i18next";
import { useTenant, useVariationLabel } from "@hooks/index";
import type { ShareTypeVariationOption } from "@hooks/useAllShareTypeVariations";
import { StatusTag } from "@shared/ui";
import { widthForNames, withSizeName } from "@shared/utils/nameColumnWidth";
import { DELIVERY_DAY_SHORT_KEYS } from "@shared/utils/weekdayNames";

type SubscriptionColumn = EditableColumnConfig<SubscriptionRecord>;

/** The pinned variation column's widest: it leaves the other columns room to
 *  scroll, and a longer name wraps. */
export const MAX_VARIATION_WIDTH = "27em";

/** The weekday and station of a subscription's default station day. */
function stationDayLabel(
  value: unknown,
  record: SubscriptionRecord,
  t: TFunction,
): string {
  // Explicit null check: the wire sends day_number as a NUMBER and Monday is 0.
  if (record.delivery_day_number == null || record.delivery_station_name == null) {
    return value as string;
  }
  const dayKey = DELIVERY_DAY_SHORT_KEYS[record.delivery_day_number];
  const translatedDay = dayKey ? t(dayKey) : undefined;
  return translatedDay && record.delivery_station_name
    ? `${translatedDay} - ${record.delivery_station_name}`
    : (value as string);
}

interface SharedSubscriptionColumnOptions {
  /** Per-row lock rule — Subscriptions: admin-confirmed; the waiting list is read-only. */
  disabled: SubscriptionColumn["disabled"];
  memberOptions: SubscriptionColumn["options"];
  memberWidth: string;
  shareTypeVariationOptions: SubscriptionColumn["options"];
  /** The variation column's width, more where a size's name in one of the
   *  ``subscriptions`` or the ``shareTypeVariations`` needs it. */
  shareTypeVariationWidth: string;
  subscriptions: readonly SubscriptionRecord[];
  shareTypeVariations: readonly Pick<
    ShareTypeVariationOption,
    "label" | "size_name" | "capacity"
  >[];
  onShareTypeVariationChange?: SubscriptionColumn["onFieldChange"];
  /** Optional custom cell renderer (Subscriptions chips on-off variations). */
  shareTypeVariationRender?: SubscriptionColumn["render"];
  deliveryStationDayOptions: SubscriptionColumn["options"];
  deliveryStationDayAlign: SubscriptionColumn["align"];
}

export function useSharedSubscriptionColumns({
  disabled,
  memberOptions,
  memberWidth,
  shareTypeVariationOptions,
  shareTypeVariationWidth,
  subscriptions,
  shareTypeVariations,
  onShareTypeVariationChange,
  shareTypeVariationRender,
  deliveryStationDayOptions,
  deliveryStationDayAlign,
}: SharedSubscriptionColumnOptions) {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  // Waiting list off → a full/sold-out option must NOT be re-enabled or
  // relabeled "waiting list"; it stays greyed and unselectable.
  const allowsWaitingList = Boolean(
    getSetting("allows_waiting_list_for_subscriptions", true),
  );
  // Localize the raw size baked into ``share_type_variation_string`` so the
  // read cell matches the (localized) edit dropdown options.
  const variationLabel = useVariationLabel();

  // Quick-text capacity hints in the dropdowns (the colour tag lives in the
  // member modal). A sold-out variation / full station stays SELECTABLE — saving
  // it routes to the waiting list (the abos table catches the over-capacity 409
  // and retries as a waiting-list entry). Both rely on the option's ``disabled``
  // flag, which the per-row option builders set term-aware; here we un-grey it
  // and append the text tag.
  const soldOutLabel = t("abos.sold_out");
  const variationOptions = useMemo(() => {
    const decorate = (opts: SelectOption[]): SelectOption[] =>
      opts.map((opt) =>
        opt.disabled && allowsWaitingList
          ? { ...opt, disabled: false, label: `${opt.label} — ${soldOutLabel}` }
          : opt,
      );
    if (typeof shareTypeVariationOptions === "function") {
      const fn = shareTypeVariationOptions;
      return (record: SubscriptionRecord) => decorate(fn(record));
    }
    return decorate(shareTypeVariationOptions ?? []);
  }, [shareTypeVariationOptions, soldOutLabel, allowsWaitingList]);

  // Full station-days are already flagged ``disabled`` (term-aware, per row) by
  // ``getDeliveryStationDaysForRow``. Instead of greying them out, keep them
  // SELECTABLE and tag them "full – waiting list" — picking one routes the save
  // to the waiting list (via the abos table's over-capacity 409 retry).
  // One at an inactive station stays selectable as well, with that word on it.
  const fullLabel = t("abos.station_full_waiting_list");
  const inactiveLabel = t("abos.station_inactive_tag");
  const stationOptions = useMemo(() => {
    const markInactive = (
      opt: SelectOption & { delivery_station_is_active?: boolean },
    ): SelectOption =>
      opt.delivery_station_is_active === false
        ? { ...opt, label: `${opt.label} — ${inactiveLabel}` }
        : opt;
    const decorate = (opts: SelectOption[]): SelectOption[] =>
      opts
        .map(markInactive)
        .map((opt) =>
          opt.disabled && allowsWaitingList
            ? { ...opt, disabled: false, label: `${opt.label} — ${fullLabel}` }
            : opt,
        );
    if (typeof deliveryStationDayOptions === "function") {
      const fn = deliveryStationDayOptions;
      return (record: SubscriptionRecord) => decorate(fn(record));
    }
    return decorate(deliveryStationDayOptions ?? []);
  }, [deliveryStationDayOptions, fullLabel, inactiveLabel, allowsWaitingList]);

  const displayIdColumn = useMemo<SubscriptionColumn>(
    () => ({
      title: <>ID</>,
      dataIndex: "display_id",
      key: "display_id",
      inputType: "select",
      required: false,
      disabled: true,
      readOnly: true,
      align: "center",
      width: "9em",
      sortable: true,
      render: (value: unknown) => (
        <span className="subscription-display-id">{value as string}</span>
      ),
    }),
    [],
  );

  const memberColumn = useMemo<SubscriptionColumn>(
    () => ({
      title: <>{t("members.member")}</>,
      dataIndex: "member_string",
      key: "member_string",
      inputType: "select",
      required: true,
      fixed: true,
      align: "left",
      width: memberWidth,
      options: memberOptions,
      foreignKey: {
        valueField: "member",
        displayField: "member_string",
      },
      sortable: true,
      disabled,
      render: (value: unknown, record: SubscriptionRecord) => (
        <>
          {value as string}
          <OpenMemberButton memberId={record.member as string | undefined} />
        </>
      ),
    }),
    [t, memberWidth, memberOptions, disabled],
  );

  // Beside a name stand the button to the size and, where its deliveries are
  // opted into, the on-off chip; in the select the taken places and the arrow.
  const variationColumnWidth = useMemo(() => {
    const onOffTag = t("abos.on_off_tag");
    const shown = subscriptions.flatMap((subscription) =>
      withSizeName([subscription.share_type_variation_string]).map((text) =>
        subscription.requires_optin ? `${text} ${onOffTag}` : text,
      ),
    );
    const offered = shareTypeVariations
      .filter((variation) => variation.size_name)
      .map(({ label, capacity }) =>
        capacity == null ? label : `${label} (${capacity}/${capacity})`,
      );
    return widthForNames(shareTypeVariationWidth, [...shown, ...offered], {
      besideName: 4,
      maxWidth: MAX_VARIATION_WIDTH,
    });
  }, [subscriptions, shareTypeVariations, shareTypeVariationWidth, t]);

  const shareTypeVariationColumn = useMemo<SubscriptionColumn>(
    () => ({
      title: <>{t("members.share_type_variation")}</>,
      dataIndex: "share_type_variation_string",
      key: "share_type_variation_string",
      inputType: "select",
      required: true,
      fixed: true,
      align: "left",
      width: variationColumnWidth,
      options: variationOptions,
      foreignKey: {
        valueField: "share_type_variation",
        displayField: "share_type_variation_string",
      },
      sortable: true,
      disabled,
      onFieldChange: onShareTypeVariationChange,
      render: (value: unknown, record: SubscriptionRecord, index: number) => (
        <>
          {shareTypeVariationRender
            ? shareTypeVariationRender(value, record, index)
            : variationLabel(value as string)}
          <OpenShareTypeVariationsButton
            shareTypeId={record.share_type_id as string | undefined}
            shareTypeName={(record.share_type_name as string | undefined) ?? ""}
          />
        </>
      ),
    }),
    [
      t,
      variationColumnWidth,
      variationOptions,
      disabled,
      onShareTypeVariationChange,
      shareTypeVariationRender,
      variationLabel,
    ],
  );

  const quantityColumn = useMemo<SubscriptionColumn>(
    () => ({
      title: <>{t("members.quantity")}</>,
      dataIndex: "quantity",
      key: "quantity",
      inputType: "positive_integer",
      required: true,
      align: "center",
      width: "5em",
      disabled,
    }),
    [t, disabled],
  );

  const deliveryStationDayColumn = useMemo<SubscriptionColumn>(
    () => ({
      title: <>{t("members.default_delivery_station")}</>,
      dataIndex: "default_delivery_station_day_string",
      key: "default_delivery_station_day",
      inputType: "select",
      required: true,
      align: deliveryStationDayAlign,
      width: "16em",
      options: stationOptions,
      foreignKey: {
        valueField: "default_delivery_station_day",
        displayField: "default_delivery_station_day_string",
      },
      disabled,
      render: (value: unknown, record: SubscriptionRecord) => (
        <>
          {stationDayLabel(value, record, t)}
          {record.delivery_station_is_active === false && (
            <StatusTag state="warning" className="ml-8">
              {inactiveLabel}
            </StatusTag>
          )}
          <OpenDeliveryStationButton
            deliveryStationId={
              record.delivery_station_id as string | null | undefined
            }
          />
        </>
      ),
    }),
    [t, deliveryStationDayAlign, stationOptions, disabled, inactiveLabel],
  );

  return {
    displayIdColumn,
    memberColumn,
    shareTypeVariationColumn,
    quantityColumn,
    deliveryStationDayColumn,
  };
}
