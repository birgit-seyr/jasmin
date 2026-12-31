/**
 * Column factory for the Subscriptions page — every column shape plus the
 * field-change handlers that auto-fill ``valid_until`` (trial /
 * season / one-year term math) and ``price_per_delivery``. The page
 * supplies the data sources (from ``useSubscriptionListData``) and the modal
 * openers; everything else lives here.
 */

import { Tag } from "antd";
import dayjs from "dayjs";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { adminConfirmationColumn, isNewRow } from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { LinkButton, StatusButton, ToolTipIcon } from "@shared/ui";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { paymentCycleLabel } from "@shared/utils/cycleLabels";
import { parseDateLoose } from "@shared/utils/endOfTerm";
import { getNextSunday } from "@shared/utils/nextSunday";
import { variationAllowsTrial as variationRecordAllowsTrial } from "@shared/utils/trialVariations";
import { toApiDate } from "@shared/utils";
import { useCurrency } from "@hooks/configuration/useCurrency";
import { useDateFormat } from "@hooks/configuration/useDateFormat";
import { useTenant } from "@hooks/configuration/useTenant";
import type { useAdminConfirmationModalSubscriptions } from "../modals/useAdminConfirmationModalSubscriptions";
import type { useSubscriptionListData } from "../useSubscriptionListData";
import { useNumberFormat } from "@hooks/useNumberFormat";
import { useSubscriptionTerm } from "@hooks/useSubscriptionTerm";
import { useActiveStatusColumn } from "@hooks/columns/useActiveStatusColumn";
import { useSepaMandateColumn } from "@hooks/columns/useSepaMandateColumn";
import { useTimeBoundColumns } from "@hooks/columns/useTimeBoundColumns";
import type { SepaMandateStatus } from "@shared/api/generated/models";
import { useSharedSubscriptionColumns } from "./useSharedSubscriptionColumns";
import { useVariationReferencePrices } from "../useVariationReferencePrices";
import {
  endWithinWindow,
  outsideWindow,
  type ValidityWindow,
} from "@shared/utils/validityRange";

type SubscriptionsData = ReturnType<typeof useSubscriptionListData>;
type AdminConfirmation = ReturnType<
  typeof useAdminConfirmationModalSubscriptions
>;
/** The edit form of a row, as a field-change handler gets it. */
type RowForm = {
  setFieldsValue: (values: Record<string, unknown>) => void;
  getFieldValue?: (name: string) => unknown;
};

// Subscriptions run side by side, so their periods may overlap.
const SUBSCRIPTION_PERIOD_OPTIONS = {
  overlapGroup: null,
  width: "9em",
  validUntilRequired: true,
};

// Parse a price-ish value to a number, tolerant of BOTH the canonical
// dot-decimal (backend strings like "14.00", or a raw number) AND a
// locale-formatted string the AntD input may hold (German "14,00", or
// thousand-separated "1.234,50"). Plain ``Number("14,00")`` is ``NaN``, which
// is exactly what made the abos price guard misfire on de-locale tenants.
function parsePriceLoose(value: unknown): number {
  if (typeof value === "number") return value;
  if (value == null || value === "") return NaN;
  const direct = Number(value); // canonical "14.00" / "14"
  if (Number.isFinite(direct)) return direct;
  const s = String(value).trim();
  const hasComma = s.includes(",");
  const hasDot = s.includes(".");
  let normalized = s;
  if (hasComma && hasDot) {
    // The LAST separator is the decimal one (de: "1.234,50", en: "1,234.50").
    normalized =
      s.lastIndexOf(",") > s.lastIndexOf(".")
        ? s.replace(/\./g, "").replace(",", ".")
        : s.replace(/,/g, "");
  } else if (hasComma) {
    normalized = s.replace(",", ".");
  }
  return Number(normalized);
}

/** True when ``a`` and ``b`` are the same 2dp price (tolerant of float noise
 *  and the mixed number/locale-string formats above). */
function pricesEqual(a: unknown, b: unknown): boolean {
  const na = parsePriceLoose(a);
  const nb = parsePriceLoose(b);
  return (
    Number.isFinite(na) && Number.isFinite(nb) && Math.abs(na - nb) < 0.005
  );
}

/** The size the row has now: the one just picked, else the one in the edit form,
 *  else the saved one. The select keeps the picked id under the column's
 *  dataIndex (``share_type_variation_string``), not under
 *  ``share_type_variation``. */
function currentVariationId(
  record: SubscriptionRecord,
  form: RowForm,
  justPicked?: string,
): string | undefined {
  return (
    justPicked ??
    (form.getFieldValue?.("share_type_variation_string") as
      | string
      | undefined) ??
    (record.share_type_variation as string | undefined)
  );
}

/**
 * The payment-cycle column's ``disabled``: read-only on a confirmed abo, and on
 * a saved one when only one cycle is allowed — there is nothing to choose, so
 * the cell shows it fixed instead of a one-option select. The new row still
 * picks it: a disabled cell saves the cycle id stored on its record, and the
 * new row has none yet.
 */
function paymentCycleLock(
  isConfirmed: (record: SubscriptionRecord) => boolean,
  cycleCount: number,
): (record: SubscriptionRecord) => boolean {
  return (record) =>
    isConfirmed(record) || (!isNewRow(record) && cycleCount <= 1);
}

/**
 * The date pickers' rules for keeping a subscription within the variation it's
 * for: no start before it starts or after it ends, no end after it ends. Only
 * NARROWS the other rules (never widens them).
 */
function useVariationWindowRules(
  allShareTypeVariations: SubscriptionsData["allShareTypeVariations"],
  disabledValidFromDate: (current: unknown) => boolean,
  disabledValidUntilDate: EditableColumnConfig<SubscriptionRecord>["disabledDate"],
) {
  const windowById = useMemo(
    () =>
      new Map<string, ValidityWindow>(
        allShareTypeVariations.map((variation) => [
          String(variation.value),
          variation,
        ]),
      ),
    [allShareTypeVariations],
  );
  const disabledValidFromForRow = useCallback(
    (current: unknown, record?: SubscriptionRecord): boolean =>
      // Base rule (Monday + today + waiting period) first.
      disabledValidFromDate(current) ||
      outsideWindow(
        current as dayjs.Dayjs,
        windowById.get(String(record?.share_type_variation)),
      ),
    [disabledValidFromDate, windowById],
  );
  const disabledValidUntilForRow = useCallback(
    (current: unknown, record?: SubscriptionRecord): boolean =>
      Boolean(disabledValidUntilDate?.(current as dayjs.Dayjs, record)) ||
      outsideWindow(current as dayjs.Dayjs, {
        valid_until: windowById.get(String(record?.share_type_variation))
          ?.valid_until,
      }),
    [disabledValidUntilDate, windowById],
  );
  return { windowById, disabledValidFromForRow, disabledValidUntilForRow };
}

export function useSubscriptionListColumns({
  subscriptions,
  members,
  paymentCycles,
  allShareTypeVariations,
  variationDeliveryCycleById,
  getDeliveryStationDaysForRow,
  getShareTypeVariationsForRow,
  getAdminStatus,
  onOpenAdminConfirmation,
  adminStatusSorter,
  recentlyAddedIds,
  onCancel,
  onShowLog,
  getMandateForMember,
  onShowSepaDetails,
}: {
  subscriptions: SubscriptionsData["data"];
  members: SubscriptionsData["members"];
  paymentCycles: SubscriptionsData["paymentCycles"];
  allShareTypeVariations: SubscriptionsData["allShareTypeVariations"];
  variationDeliveryCycleById: SubscriptionsData["variationDeliveryCycleById"];
  getDeliveryStationDaysForRow: SubscriptionsData["getDeliveryStationDaysForRow"];
  getShareTypeVariationsForRow: SubscriptionsData["getShareTypeVariationsForRow"];
  getAdminStatus: AdminConfirmation["getAdminStatus"];
  onOpenAdminConfirmation: AdminConfirmation["handleOpenAdminConfirmationModal"];
  /** Pinned wrapper around ``getAdminStatusSorter`` — the page owns it
   *  because the pin set (``recentlyAddedIds``) comes from the table
   *  mutation hook. */
  adminStatusSorter: (
    a: TableRecord,
    b: TableRecord,
    sortOrder?: "ascend" | "descend",
  ) => number;
  /** Freshly-added row ids, pinned to the top of the status sort. */
  recentlyAddedIds: ReadonlySet<string>;
  onCancel: (record: SubscriptionRecord) => void;
  onShowLog: (record: SubscriptionRecord) => void;
  /** Resolve a member's SEPA mandate status (from ``useSepaMandateStatus``). */
  getMandateForMember: (
    memberId?: string | null,
  ) => SepaMandateStatus | undefined;
  /** Open the SEPA mandate-details modal for a clicked row. */
  onShowSepaDetails: (
    status: SepaMandateStatus | undefined,
    record: SubscriptionRecord,
  ) => void;
}) {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const { currencySymbol } = useCurrency();
  const { format } = useNumberFormat();
  const { dateFormat, formatDate } = useDateFormat();
  const { referencePricesOn, allReferencePrices } =
    useVariationReferencePrices();

  const subscriptions_are_auto_renewed = getSetting(
    "subscriptions_are_auto_renewed",
    true,
  );
  // End-of-term rules (which tenant flags drive ``valid_until``, the trial
  // span, season/one-year math) live in one shared hook so the abos table
  // and the NewSubscriptionModal can't drift apart. ``min_weeks_to_cancel_
  // before_ending`` is consumed server-side; the auto-renewal column shows
  // the backend-computed deadline directly. Rows are edited by the office
  // only, so in onboarding mode any Monday may be the start date.
  const onboardingMode = getSetting("onboarding_mode", false) === true;
  const {
    allowsTrial: allows_trial_subscriptions,
    computeValidUntil,
    disabledValidFromDate,
  } = useSubscriptionTerm({ allowPastStart: onboardingMode });

  // future → active → past (blue-green-grey), consistent with the other
  // status-column tables. ``pinnedIds`` keeps a freshly-added row on TOP despite
  // the sort — without it the column sort overrides EditableTable's data-order
  // pin and yanks the new row into the middle / onto page 2.
  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
    pinnedIds: recentlyAddedIds,
  });
  // "Does this subscription's member have a SEPA mandate active during its
  // term?" — green/red square, click-through to the mandate details.
  const sepaMandateColumn = useSepaMandateColumn({
    getMandateForMember,
    onShowDetails: (status, record) =>
      onShowSepaDetails(status, record as SubscriptionRecord),
  });
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns(
    SUBSCRIPTION_PERIOD_OPTIONS,
  );
  const { windowById, disabledValidFromForRow, disabledValidUntilForRow } =
    useVariationWindowRules(
      allShareTypeVariations,
      disabledValidFromDate,
      validUntilColumn.disabledDate,
    );

  // Lock the subscription's editable columns once the office has
  // admin-confirmed it. From that moment on, the only way to alter the
  // term is to ``cancel`` through the per-row Cancel button (which
  // routes through ``SubscriptionService.cancel_subscription`` so
  // ShareDeliveries get cleaned up + PLANNED charges get dropped). The
  // placeholder "add new row" (``key === -1``) is always editable.
  const subscriptionIsConfirmed = useCallback((record: SubscriptionRecord) => {
    if (isNewRow(record)) return false;
    return Boolean(record.admin_confirmed);
  }, []);

  // When ``valid_from`` (or ``is_trial``) changes, compute
  // ``valid_until``.
  //
  // Priority among the tenant flags (highest first):
  //   1. ``is_trial=true`` AND
  //      ``allowed_trial_subscription_duration >= 1`` — short ad-hoc
  //      term: ``valid_from + N weeks - 1 day``. Overrides the
  //      season / one-year branches so a trial inside a season-based
  //      tenant still gets the right short window.
  //   2. ``subscriptions_end_at_end_of_season`` — every subscription
  //      ends the Sunday before the next season week opens.
  //      Falls through to (3) when ``season_start_week`` is not configured.
  //   3. ``subscriptions_end_after_one_year`` — the Sunday before
  //      ``valid_from``'s ISO week next year.
  //   4. None applicable — no auto-fill; the office picks
  //      ``valid_until`` manually.
  //
  // ``valid_until`` stays editable so the office can override the
  // computed value (non-weekly cycles, custom trial lengths, ...).
  //
  // ``min_weeks_to_cancel_before_ending`` only feeds the
  // ``automatically_renewed_at`` field on tenants where
  // ``subscriptions_are_auto_renewed`` is on. The value shown is the
  // LAST date a member can cancel before the auto-renew fires —
  // i.e. ``valid_until - min_weeks * 7 days``. Office reads it as
  // "if not cancelled by here, this subscription rolls over".
  const recomputeValidUntil = useCallback(
    (
      validFromValue: unknown,
      record: SubscriptionRecord,
      form: RowForm,
      overrideIsTrial?: boolean,
      overrideVariationId?: string,
    ) => {
      if (!validFromValue) return undefined;

      // The trial branch is gated on the form's CURRENT ``is_trial``
      // — the office may have toggled the checkbox earlier in the
      // same edit session. ``overrideIsTrial`` lets the
      // is_trial-onChange handler pass the post-toggle value
      // directly, before the form has flushed it to the field
      // store. Null/undefined fall back to the record-level value.
      const formIsTrial = form.getFieldValue?.("is_trial");
      const isTrialNow =
        overrideIsTrial !== undefined
          ? overrideIsTrial
          : formIsTrial !== undefined
            ? formIsTrial
            : record.is_trial;

      // Cycle-aware trial span: look up the picked variation's
      // delivery_cycle from the prebuilt map. Same ``override``
      // pattern as ``isTrial`` — the share-type-variation onChange
      // handler hasn't flushed the new value to the form store yet
      // when its own callback fires, so it passes the post-pick id
      // explicitly. Unknown variation → ``weeksPerDelivery``
      // defaults to 1 (WEEKLY).
      const variationId = currentVariationId(record, form, overrideVariationId);
      const cycle =
        variationId != null
          ? variationDeliveryCycleById.get(String(variationId))
          : null;

      const validFromDate = parseDateLoose(validFromValue, dateFormat);
      if (!validFromDate) return undefined;

      const validUntilDate = endWithinWindow(
        computeValidUntil(validFromDate, {
          isTrial: isTrialNow === true,
          cycle,
        }),
        windowById.get(String(variationId)),
      );
      if (!validUntilDate) return undefined;

      const patch = {
        valid_until: validUntilDate.format(dateFormat),
      };
      form.setFieldsValue(patch);
      return patch;
    },
    [dateFormat, computeValidUntil, variationDeliveryCycleById, windowById],
  );
  // Variation id → whether it may be used for a trial subscription. Default
  // TRUE for an unknown variation (don't disable on missing data); only an
  // explicit ``allowed_for_trial_subscription === false`` blocks the is_trial
  // checkbox.
  const variationAllowsTrialById = useMemo(() => {
    const map = new Map<string, boolean>();
    for (const variation of allShareTypeVariations) {
      map.set(String(variation.value), variationRecordAllowsTrial(variation));
    }
    return map;
  }, [allShareTypeVariations]);

  const variationAllowsTrial = useCallback(
    (variationId: unknown): boolean => {
      if (!variationId) return true;
      const allowed = variationAllowsTrialById.get(String(variationId));
      return allowed !== false; // unknown → allowed
    },
    [variationAllowsTrialById],
  );

  // Seed ``price_per_delivery`` from the picked variation's reference price at
  // the row's start (today's, ``active_price_per_delivery``, before a start is
  // set or without a window then) — the trial one when the sub is ``is_trial``
  // and the variation HAS a trial price, else the regular one. The
  // ``override*`` args mirror the ``recomputeValidUntil`` pattern (the
  // onChange handlers pass the post-change value before AntD flushes it to the
  // field store).
  //
  // GUARD: never clobber a manually-typed price. Only (re)fill when the field
  // is empty or still holds one of the variation's reference prices (regular
  // or trial, today's or any window's) — so toggling ``is_trial`` or moving the
  // start swaps between them, but a custom price the office entered is left
  // untouched.
  const applySuggestedPrice = useCallback(
    (
      record: SubscriptionRecord,
      form: RowForm,
      overrideVariationId?: string,
      overrideIsTrial?: boolean,
      overrideValidFrom?: unknown,
    ): Record<string, unknown> | undefined => {
      const variationId = currentVariationId(record, form, overrideVariationId);
      if (!variationId) return undefined;

      const variation = allShareTypeVariations.find(
        (candidate: {
          value: string;
          active_price_per_delivery?: string | null;
          active_price_per_delivery_if_trial?: string | null;
        }) => String(candidate.value) === String(variationId),
      );
      if (!variation) return undefined;

      const validFrom =
        overrideValidFrom ??
        form.getFieldValue?.("valid_from") ??
        record.valid_from;
      const { regular, trial } = referencePricesOn(
        variation,
        toApiDate(parseDateLoose(validFrom, dateFormat)),
      );

      const isTrialNow =
        overrideIsTrial !== undefined
          ? overrideIsTrial
          : Boolean(form.getFieldValue?.("is_trial") ?? record.is_trial);

      // Use the trial reference price whenever this is a trial AND the
      // variation actually has one; otherwise the regular reference price.
      const target = isTrialNow && trial ? trial : regular;
      if (target == null) return undefined;

      const currentRaw =
        form.getFieldValue?.("price_per_delivery") ?? record.price_per_delivery;
      const isEmpty =
        currentRaw == null ||
        currentRaw === "" ||
        Number.isNaN(parsePriceLoose(currentRaw));
      const matchesSuggested = allReferencePrices(variation).some((price) =>
        pricesEqual(currentRaw, price),
      );
      // Custom price the office typed — leave it exactly as is.
      if (!isEmpty && !matchesSuggested) return undefined;

      const patch = { price_per_delivery: target };
      form.setFieldsValue(patch);
      return patch;
    },
    [allShareTypeVariations, dateFormat, referencePricesOn, allReferencePrices],
  );
  // Another start can fall into another price window, so the suggested
  // price follows it.
  const handleValidFromChange = useCallback(
    (value: unknown, record: SubscriptionRecord, form: RowForm) => {
      const patch = {
        ...recomputeValidUntil(value, record, form),
        ...applySuggestedPrice(record, form, undefined, undefined, value),
      };
      return Object.keys(patch).length > 0 ? patch : undefined;
    },
    [recomputeValidUntil, applySuggestedPrice],
  );

  // Toggling ``is_trial`` flips the auto-fill branch in
  // ``recomputeValidUntil`` AND swaps the suggested price (regular ↔ trial).
  // Read ``valid_from`` from the form store (it may have been typed in the
  // same edit) and pass the new ``is_trial`` value explicitly — the AntD Form
  // hasn't flushed the checkbox change to ``getFieldValue("is_trial")`` yet
  // when this handler fires.
  const handleIsTrialChange = useCallback(
    (newValue: unknown, record: SubscriptionRecord, form: RowForm) => {
      const validFromValue =
        form.getFieldValue?.("valid_from") ?? record.valid_from;
      const patch: Record<string, unknown> = {};
      const validUntilPatch = recomputeValidUntil(
        validFromValue,
        record,
        form,
        newValue === true,
      );
      if (validUntilPatch) Object.assign(patch, validUntilPatch);
      const pricePatch = applySuggestedPrice(
        record,
        form,
        undefined,
        newValue === true,
      );
      if (pricePatch) Object.assign(patch, pricePatch);
      return Object.keys(patch).length > 0 ? patch : undefined;
    },
    [recomputeValidUntil, applySuggestedPrice],
  );

  const handleShareTypeVariationChange = useCallback(
    (value: unknown, record: SubscriptionRecord, form: RowForm) => {
      if (!value) return undefined;

      const patch: Record<string, unknown> = {};

      // If the newly-picked variation can't be a trial, force ``is_trial`` off
      // (the checkbox also disables via the column's ``disabled``). Pass the
      // forced value into the price seed so it uses the regular reference.
      let forcedIsTrial: boolean | undefined;
      if (
        !variationAllowsTrial(value) &&
        Boolean(form.getFieldValue?.("is_trial"))
      ) {
        form.setFieldsValue({ is_trial: false });
        patch.is_trial = false;
        forcedIsTrial = false;
      }

      // Seed the price from the newly-picked variation — trial- or
      // regular-reference-price aware, and only when the field isn't a
      // custom-typed value (see ``applySuggestedPrice``).
      const pricePatch = applySuggestedPrice(
        record,
        form,
        value as string,
        forcedIsTrial,
      );
      if (pricePatch) {
        Object.assign(patch, pricePatch);
      }

      // Different variation can mean a different ``delivery_cycle`` —
      // recompute ``valid_until`` so the cycle-aware trial span
      // updates without the office having to re-pick valid_from.
      // For a non-trial row ``recomputeValidUntil`` gives the season or
      // one-year end of ``valid_from``, which doesn't depend on the
      // variation.
      const validFromValue =
        form.getFieldValue?.("valid_from") ?? record.valid_from;
      const validUntilPatch = recomputeValidUntil(
        validFromValue,
        record,
        form,
        undefined,
        value as string,
      );
      if (validUntilPatch) {
        Object.assign(patch, validUntilPatch);
      }

      return Object.keys(patch).length > 0 ? patch : undefined;
    },
    [applySuggestedPrice, recomputeValidUntil, variationAllowsTrial],
  );

  // Already-cancelled members must not be selectable for a NEW subscription.
  // Disable (don't drop) them so existing rows still resolve their label and
  // the office sees why a member is unavailable.
  const memberOptions = useMemo(
    () => members.map((m) => ({ ...m, disabled: Boolean(m.cancelled_at) })),
    [members],
  );

  // On-off variations bill per opted-in delivery (not every period);
  // chip it so the office knows the subscription has per-delivery
  // semantics. Plain string otherwise (preserves the default display).
  const renderShareTypeVariation = useCallback(
    (value: unknown, record: SubscriptionRecord) =>
      record.requires_optin ? (
        <span>
          {value as string}
          <Tag color="cyan" variant="filled" className="ml-8">
            {t("abos.on_off_tag")}
          </Tag>
        </span>
      ) : (
        (value as string)
      ),
    [t],
  );

  const {
    displayIdColumn,
    memberColumn,
    shareTypeVariationColumn,
    quantityColumn,
    deliveryStationDayColumn,
  } = useSharedSubscriptionColumns({
    disabled: subscriptionIsConfirmed,
    memberOptions,
    memberWidth: "16em",
    shareTypeVariationOptions: getShareTypeVariationsForRow,
    shareTypeVariationWidth: "20em",
    subscriptions,
    shareTypeVariations: allShareTypeVariations,
    onShareTypeVariationChange: handleShareTypeVariationChange,
    shareTypeVariationRender: renderShareTypeVariation,
    deliveryStationDayOptions: getDeliveryStationDaysForRow,
    deliveryStationDayAlign: "left",
  });

  const columns: EditableColumnConfig<SubscriptionRecord>[] = useMemo(
    () => [
      activeStatusColumn,
      {
        title: <div className="checkbox-column-title">{t("common.link")}</div>,
        dataIndex: "link",
        key: "link",
        align: "center",
        disabled: true,
        width: "3em",
        readOnly: true,

        render: (_: unknown, record: SubscriptionRecord) => {
          const isEditing = isNewRow(record) || record.isEditing;

          return (
            <LinkButton
              variant="view"
              to={`/members/members/${record.member}`}
              tooltip={t("members.view_details")}
              disabled={isEditing}
            />
          );
        },
      },

      // Shared admin-confirmation status column (rotated title + StatusButton →
      // opens the confirmation modal). Same factory as the members table + the
      // coop-shares modal. ``adminStatusSorter`` still floats pending
      // applications to the top on demand (see ``getAdminStatus`` in
      // ``useAdminConfirmationModalSubscriptions.ts`` for the ordering).
      adminConfirmationColumn<SubscriptionRecord>({
        t,
        getAdminStatus: (record) => getAdminStatus(record as never),
        onOpen: (record) => onOpenAdminConfirmation(record as never),
        sorter: adminStatusSorter as never,
      }),

      {
        title: <>{t("abos.subscription_number")}</>,
        dataIndex: "renewal_display_id",
        key: "subscription_number",
        align: "center",
        width: "4em",
        readOnly: true,
        disabled: true,
        // Sort by the (number, generation) pair so the chain reads
        // ``1, 1a, 1b, 2, 2a, …`` — NOT lexicographically on the label string.
        // Pin the placeholder add-row to the top (mirrors the status-column
        // sorters — AntD reverses for descend, so flip the sign ourselves) and
        // sort unnumbered rows LAST instead of colliding with the placeholder
        // at 0.
        sorter: (
          a: SubscriptionRecord,
          b: SubscriptionRecord,
          sortOrder?: "ascend" | "descend",
        ) => {
          if (isNewRow(a)) return sortOrder === "descend" ? 1 : -1;
          if (isNewRow(b)) return sortOrder === "descend" ? -1 : 1;
          // MAX_SAFE_INTEGER (not Infinity): two unnumbered rows must compare
          // 0, and Infinity - Infinity is NaN.
          const numberA = a.subscription_number ?? Number.MAX_SAFE_INTEGER;
          const numberB = b.subscription_number ?? Number.MAX_SAFE_INTEGER;
          return (
            numberA - numberB ||
            (a.renewal_generation ?? 0) - (b.renewal_generation ?? 0)
          );
        },
        render: (_: unknown, record: SubscriptionRecord) =>
          record.renewal_display_id ?? "",
      },

      memberColumn,
      sepaMandateColumn,
      {
        ...validFromColumn,
        // Override the generic Monday-only rule with the subscription one:
        // Monday AND not before the tenant's earliest start week AND within
        // the variation's own validity.
        disabledDate: disabledValidFromForRow,
        disabled: subscriptionIsConfirmed,
        onFieldChange: handleValidFromChange,
        sortable: true,
      },
      {
        ...validUntilColumn,
        // ``valid_until`` stays editable so the office can override
        // the auto-filled value — important for trial subs (toggled
        // mid-edit via ``is_trial``) which use ad-hoc short terms
        // that don't fit the seasonal/yearly cadence. The
        // deterministic value is still written into the form by
        // ``handleValidFromChange`` whenever ``valid_from`` changes,
        // so non-trial rows pick it up automatically; the office
        // just retains the ability to type a different date.
        disabledDate: disabledValidUntilForRow,
        disabled: subscriptionIsConfirmed,
        sortable: true,
      },
      shareTypeVariationColumn,

      ...(allows_trial_subscriptions
        ? ([
            {
              title: <>{t("members.is_trial")}</>,
              dataIndex: "is_trial",
              key: "is_trial",
              inputType: "checkbox",
              required: false,
              align: "center",
              sortable: true,
              // Disabled when the (live-selected) variation may not be a trial
              // (``allowed_for_trial_subscription === false``). ``record`` is the
              // live-record inside an editing row, so this reacts to the office
              // picking a different variation mid-edit.
              disabled: (record: SubscriptionRecord) =>
                !variationAllowsTrial(record.share_type_variation),
              // Toggling ``is_trial`` recomputes ``valid_until``:
              //   * ON  → ``valid_from + allowed_trial_subscription_duration weeks - 1 day``
              //   * OFF → falls back to the season / one-year branch
              //     in ``computeValidUntil``.
              onFieldChange: handleIsTrialChange,
            },
          ] satisfies EditableColumnConfig<SubscriptionRecord>[])
        : []),
      quantityColumn,

      deliveryStationDayColumn,

      {
        title: <>{t("members.weekly_price")}</>,
        dataIndex: "price_per_delivery",
        key: "price_per_delivery",
        inputType: "positive_decimal2",
        required: true,
        align: "center",
        width: "6em",
        suffix: currencySymbol,
        disabled: subscriptionIsConfirmed,
        render: (_: unknown, record: SubscriptionRecord) => (
          <>
            {record.price_per_delivery
              ? format(Number(record.price_per_delivery), 2)
              : ""}{" "}
            {currencySymbol}
          </>
        ),
      },
      {
        title: <>{t("members.payment_cycle")}</>,
        dataIndex: "payment_cycle_name",
        key: "payment_cycle_name",
        inputType: "select",
        required: true,
        align: "center",
        width: "12em",
        options: paymentCycles,
        foreignKey: {
          valueField: "payment_cycle",
          displayField: "payment_cycle_name",
        },
        disabled: paymentCycleLock(
          subscriptionIsConfirmed,
          paymentCycles.length,
        ),
        render: (value: unknown, record: SubscriptionRecord) => {
          // ``payment_cycle_name`` is ``payment_cycle.choice`` (a code like
          // MONTHLY) as loaded, but an inline edit overwrites it with the select
          // option's already-localized label — so translating ``value`` blindly
          // double-translates ("monatlich" -> configuration.payment_cycle_monatlich).
          // Resolve the label from the (stable) selected cycle id, falling back
          // to translating a raw code for a cycle no longer in the active list.
          const selected = paymentCycles.find(
            (cycle) => cycle.value === record.payment_cycle,
          );
          if (selected) return selected.label;
          return value ? paymentCycleLabel(t, value as string) : "";
        },
      },
      {
        title: (
          <>
            {t("members.deliveries")}
            <ToolTipIcon title={t("tooltip.deliveries_count")} />
          </>
        ),
        // Backend-annotated count of materialised ``ShareDelivery``
        // rows for the subscription, excluding joker-taken weeks
        // (see ``_build_subscription_queryset`` annotation). This is
        // the source of truth — a frontend calendar count would
        // double-count fortnightly cycles (``ODD_WEEKS`` /
        // ``EVEN_WEEKS``) and ignore jokers.
        //
        // ``0`` is a meaningful value: a draft (admin_confirmed=False)
        // subscription has not been materialised yet, so the row
        // legitimately shows ``0×``. The office reads that as
        // "needs admin-confirmation to materialise deliveries".
        dataIndex: "deliveries_count",
        key: "deliveries_count",
        inputType: "positive_integer",
        required: false,
        align: "center",
        disabled: true,
        readOnly: true,
        width: "9em",
        render: (_value: unknown, record: SubscriptionRecord) => {
          // Only show the count once the subscription is
          // admin-confirmed — that's when ``ShareDelivery`` rows get
          // materialised in ``SubscriptionService._post_confirm``.
          // Pre-confirmation the count is always ``0`` (correct but
          // misleading: looks like "no deliveries" instead of "not
          // materialised yet"). Show a placeholder dash for drafts
          // so the office reads the column as "needs confirmation".
          if (!subscriptionIsConfirmed(record)) {
            return (
              <div className="text-center">
                <span className="color-text-tertiary">—</span>
              </div>
            );
          }
          const count = (record as Record<string, unknown>).deliveries_count;
          const display =
            typeof count === "number" && Number.isFinite(count) ? count : 0;
          return (
            <div className="text-center">
              <div className="text-bold">{display}x</div>
            </div>
          );
        },
      },
      // Auto-renewal cancellation deadline. Pre-computed server-side
      // (see ``SubscriptionSerializer.get_automatically_renewed_at``)
      // so this column doesn't redo dayjs parsing per row per render.
      // Backend returns ISO ``YYYY-MM-DD`` (or null = column stays
      // blank — trial sub, no valid_until, or deadline before
      // valid_from).
      ...(subscriptions_are_auto_renewed
        ? ([
            {
              title: (
                <>
                  {t("members.automatically_renewed_at")}
                  <ToolTipIcon title={t("tooltip.auto_renewal")} />
                </>
              ),
              dataIndex: "automatically_renewed_at",
              key: "automatically_renewed_at",
              align: "center",
              width: "8em",
              disabled: true,
              readOnly: true,
              render: (value: unknown, record: SubscriptionRecord) => {
                if (record.renewal_declined_at) return t("abos.renewal_declined");
                return value ? formatDate(value as string) : "";
              },
            },
          ] satisfies EditableColumnConfig<SubscriptionRecord>[])
        : []),
      {
        title: <>{t("members.cancelled_effective_at")}</>,
        dataIndex: "cancelled_effective_at",
        key: "cancelled_effective_at",
        inputType: "date",
        required: false,
        align: "center",
        width: "9em",
        // Display-only. Cancellation runs through the per-row Cancel
        // button → ``CancelSubscriptionModal`` → ``commissioningAbosCancelCreate``
        // so the service-layer side effects (delete future deliveries,
        // drop PLANNED charges, recompute) actually fire. The backend
        // serializer locks this field too — see
        // ``SubscriptionSerializer.Meta.read_only_fields``.
        readOnly: true,
        disabled: true,
        render: (value: unknown) => formatDate(value as string),
      },
      displayIdColumn,
      {
        title: "",
        dataIndex: "cancel",
        key: "cancel",
        width: "3em",
        align: "center",
        readOnly: true,
        disabled: true,
        render: (_: unknown, record: SubscriptionRecord) => {
          // Only confirmed, not-yet-cancelled rows can be cancelled.
          // Placeholder ``key === -1`` rows aren't real subscriptions
          // yet; cancelled rows already have ``cancelled_at`` stamped.
          if (isNewRow(record)) return null;
          if (!record.admin_confirmed) return null;
          if (record.cancelled_at) return null;
          // Hide when there's no valid Sunday left between today and
          // ``valid_until``. The earliest possible cancellation date is
          // the next Sunday on or after today; if that already falls
          // past the natural term end, just let the term expire — the
          // backend would refuse the cancel anyway.
          if (record.valid_until) {
            const nextSunday = getNextSunday();
            if (nextSunday.isAfter(dayjs(record.valid_until), "day")) {
              return null;
            }
          }
          return (
            <StatusButton
              variant="cancel"
              onClick={() => onCancel(record)}
              tooltip={t("members.cancel_abo_button_tooltip")}
            />
          );
        },
      },
      {
        title: "",
        dataIndex: "logging",
        key: "logging",
        width: "3em",
        align: "center",
        readOnly: true,
        disabled: true,
        render: (_: unknown, record: SubscriptionRecord) => {
          if (isNewRow(record)) return null;
          return (
            <StatusButton
              variant="logging"
              onClick={() => onShowLog(record)}
              tooltip={t("logging.title")}
            />
          );
        },
      },
    ],
    [
      activeStatusColumn,
      sepaMandateColumn,
      t,
      memberColumn,
      shareTypeVariationColumn,
      quantityColumn,
      deliveryStationDayColumn,
      displayIdColumn,
      allows_trial_subscriptions,
      subscriptions_are_auto_renewed,
      validFromColumn,
      validUntilColumn,
      paymentCycles,
      handleValidFromChange,
      handleIsTrialChange,
      subscriptionIsConfirmed,
      disabledValidFromForRow,
      disabledValidUntilForRow,
      formatDate,
      currencySymbol,
      getAdminStatus,
      onOpenAdminConfirmation,
      adminStatusSorter,
      onCancel,
      onShowLog,
      format,
      variationAllowsTrial,
    ],
  );

  return { columns };
}
