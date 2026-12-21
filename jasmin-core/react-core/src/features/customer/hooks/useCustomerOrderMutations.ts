import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningOrderContentsCreate,
  commissioningOrderContentsPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  OrderContentRequest,
  PatchedOrderContentRequest,
  UnitEnum,
} from "@shared/api/generated/models";
import { notify, pickTierPrice } from "@shared/utils";
import {
  getErrorCode,
  getErrorDetails,
  getErrorMessage,
} from "@shared/utils/apiError";
import type { TierPrices } from "@shared/utils/tierPrice";
import type {
  CustomerOrderTableRow,
  StockError,
} from "@features/customer/types";

interface Params {
  resellerId: string | undefined;
  selectedYear: number;
  selectedWeek: number;
  selectedDay: number;
  finalTiers: number[];
  /**
   * Whether the caller prices the lines it saves, as the office does on its
   * route to this page. The server prices a customer's lines itself from the
   * offer's tiers, so a customer's save carries no price.
   */
  setsPrice: boolean;
  /** Refetches the order; resolves once the fresh rows are in. */
  invalidateOrders: () => Promise<unknown>;
}

/**
 * Whether the amount typed for the row differs from the one saved. Compared
 * unrounded: a fractional PU amount the office saved differs from every whole
 * number typed.
 */
export function hasPendingChange(
  row: CustomerOrderTableRow,
  orderAmounts: Record<string, number>,
): boolean {
  const offerId = row.id as string;
  return (
    offerId in orderAmounts &&
    orderAmounts[offerId] !== (row.ordered_amount_num ?? 0)
  );
}

export function useCustomerOrderMutations({
  resellerId,
  selectedYear,
  selectedWeek,
  selectedDay,
  finalTiers,
  setsPrice,
  invalidateOrders,
}: Params) {
  const { t } = useTranslation();
  // Pending amounts the reseller has typed but not yet saved, keyed by offer id.
  const [orderAmounts, setOrderAmounts] = useState<Record<string, number>>({});
  // ``saving`` covers the one bulk save that persists every touched row at once.
  const [saving, setSaving] = useState(false);
  // Rows a save rejected for insufficient stock, keyed by offer id. Surfaced
  // inline (red input + a tiny tag) instead of as a toast, so the reseller
  // sees exactly which row is over-ordered and by how much.
  const [stockErrors, setStockErrors] = useState<Record<string, StockError>>(
    {},
  );

  // Leaving the current reseller/week/day discards any in-progress edit — stale
  // pending amounts / errors must never carry across to a different order.
  const orderKey = JSON.stringify([
    resellerId,
    selectedYear,
    selectedWeek,
    selectedDay,
  ]);
  const [editedOrderKey, setEditedOrderKey] = useState(orderKey);
  if (orderKey !== editedOrderKey) {
    setEditedOrderKey(orderKey);
    setSaving(false);
    setOrderAmounts({});
    setStockErrors({});
  }
  // The order shown now, read by a save that finishes after a switch.
  const shownOrderKey = useRef(orderKey);
  useEffect(() => {
    shownOrderKey.current = orderKey;
  }, [orderKey]);

  const calculatePricePerUnit = useCallback(
    (amount: number, record: TierPrices) =>
      // CustomerOrderPage convention: the typed amount IS already PU,
      // so no ``amount_per_pu`` division needed — pass through to the
      // pure tier picker. See ``utils/tierPrice.ts``.
      pickTierPrice(amount, record, finalTiers),
    [finalTiers],
  );

  const handleAmountChange = useCallback(
    (offerId: string, value: number | null) => {
      setOrderAmounts((prev) => ({ ...prev, [offerId]: value ?? 0 }));
      // Editing the amount clears its stale over-order flag so the red state
      // disappears as the reseller corrects it.
      setStockErrors((prev) => {
        if (!(offerId in prev)) return prev;
        const next = { ...prev };
        delete next[offerId];
        return next;
      });
    },
    [],
  );

  const discardChanges = useCallback(() => {
    setOrderAmounts({});
    setStockErrors({});
  }, []);

  // Persist a single row: PATCH when it already has an OrderContent, POST
  // otherwise. Reads the row's pending amount; a row with no pending amount is
  // a no-op (the caller filters those out).
  const persistRow = useCallback(
    async (record: CustomerOrderTableRow) => {
      const offerId = record.id as string;
      const amount = orderAmounts[offerId];
      if (amount == null) return;

      const amountPerPu = Number(record.amount_per_pu) || 1;
      const computedAmount = (amount * amountPerPu).toFixed(3);
      const pricing = setsPrice
        ? {
            price_per_unit: String(
              calculatePricePerUnit(amount > 0 ? amount : 0, record),
            ),
          }
        : {};

      if (record.order_content_id) {
        const patch: PatchedOrderContentRequest = {
          amount: computedAmount,
          ...pricing,
        };
        await commissioningOrderContentsPartialUpdate(
          record.order_content_id,
          patch,
        );
        return;
      }

      if (!resellerId) return;
      const payload: OrderContentRequest = {
        offer: offerId,
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDay,
        reseller: resellerId,
        amount: computedAmount,
        ...pricing,
        // List rows carry the unit as a plain string; the values are
        // the backend's UnitEnum members.
        unit: record.unit as UnitEnum,
      };
      await commissioningOrderContentsCreate(payload);
    },
    [
      orderAmounts,
      calculatePricePerUnit,
      setsPrice,
      resellerId,
      selectedYear,
      selectedWeek,
      selectedDay,
    ],
  );

  // Bulk save: persist every row whose typed amount differs from the saved one
  // (finalized rows are frozen and skipped). All rows go in parallel; a row
  // that failed keeps its typed amount so the reseller can correct it and save
  // again, every other typed amount is settled.
  const handleSaveAll = useCallback(
    async (rows: CustomerOrderTableRow[]) => {
      const dirty = rows.filter(
        (row) => hasPendingChange(row, orderAmounts) && !row.order_is_finalized,
      );
      if (dirty.length === 0) {
        setOrderAmounts({});
        return;
      }

      setSaving(true);
      const savedOrderKey = orderKey;
      const results = await Promise.allSettled(dirty.map(persistRow));

      // ``allSettled`` keeps order, so results[i] pairs with dirty[i]. An
      // insufficient-stock rejection is surfaced INLINE (red input + tag) via
      // ``stockErrors`` rather than a toast; any other failure still toasts.
      const nextStockErrors = { ...stockErrors };
      const nextAmounts: Record<string, number> = {};
      let hadError = false;

      results.forEach((result, index) => {
        const offerId = dirty[index]!.id as string;
        if (result.status === "fulfilled") {
          delete nextStockErrors[offerId];
          return;
        }
        hadError = true;
        const typedAmount = orderAmounts[offerId];
        if (typedAmount !== undefined) nextAmounts[offerId] = typedAmount;
        if (getErrorCode(result.reason) === "order_content.insufficient_stock") {
          const details = getErrorDetails(result.reason);
          nextStockErrors[offerId] = {
            available: Number(details?.available ?? 0),
            requested: Number(details?.requested ?? 0),
          };
        } else {
          delete nextStockErrors[offerId];
          notify.error(
            getErrorMessage(result.reason, t("customer.order_error")),
          );
        }
      });

      // The typed amounts give way only once the refetched order shows what
      // was saved, so the inputs never fall back to the old amounts meanwhile.
      // After a switch to another day or week they'd land in the wrong order:
      // the switch already cleared them.
      try {
        await invalidateOrders();
      } finally {
        if (shownOrderKey.current === savedOrderKey) {
          setStockErrors(nextStockErrors);
          setOrderAmounts(nextAmounts);
          setSaving(false);
        }
      }
      if (!hadError) notify.success(t("customer.order_success"));
    },
    [orderAmounts, stockErrors, persistRow, t, invalidateOrders, orderKey],
  );

  return {
    orderAmounts,
    saving,
    stockErrors,
    handleAmountChange,
    discardChanges,
    handleSaveAll,
    calculatePricePerUnit,
  };
}
