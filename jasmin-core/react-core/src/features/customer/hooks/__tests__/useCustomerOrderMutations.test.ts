/**
 * Tier-4 seam test for ``useCustomerOrderMutations``.
 *
 * The typed amounts wait in ``orderAmounts`` until one bulk
 * ``handleSaveAll`` persists every touched row at once. Covered here:
 *   - tier-based pricing (real ``pickTierPrice``)
 *   - discarding the pending amounts
 *   - bulk save routing: POST for a new offer, PATCH (no ``unit``) for an
 *     existing order, both in one batch
 *   - only the office's saves carry a price; the server prices a
 *     customer's lines itself
 *   - finalized / untouched rows are skipped
 *   - success clears the typed amounts; a failure keeps them so the
 *     reseller can retry
 *
 * Boundary mocked: the generated commissioning API client (vi.mock).
 * We don't use MSW here — the hook is pure logic + HTTP calls; a boundary
 * mock keeps assertions sharp and the test fast.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

// ── Mocks ───────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: unknown }) => children,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const createMock = vi.fn();
const updateMock = vi.fn();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningOrderContentsCreate: (...args: unknown[]) => createMock(...args),
  commissioningOrderContentsPartialUpdate: (...args: unknown[]) =>
    updateMock(...args),
}));

const notifySuccessMock = vi.fn();
const notifyErrorMock = vi.fn();

// Keep the REAL ``pickTierPrice`` (and any future siblings) — it's a pure
// function and the hook's tier-pricing assertions exercise the real
// algorithm. Only override ``notify`` so we can assert on calls.
vi.mock("@shared/utils", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shared/utils")>();
  return {
    ...actual,
    notify: {
      success: (...args: unknown[]) => notifySuccessMock(...args),
      error: (...args: unknown[]) => notifyErrorMock(...args),
    },
  };
});

import {
  hasPendingChange,
  useCustomerOrderMutations,
} from "../useCustomerOrderMutations";
import type {
  CustomerOrderRow,
  CustomerOrderTableRow,
} from "@features/customer/types";

// ── Fixtures ────────────────────────────────────────────────────────────────

const OFFER_ID = "offer-123";
const RESELLER_ID = "reseller-7";
const ORDER_CONTENT_ID = "oc-9";

/** Fixture helper: the hook only reads a handful of row fields. */
const makeRow = (row: Partial<CustomerOrderRow>) =>
  row as CustomerOrderTableRow;

/** A typical not-yet-ordered offer row coming from the customer-order grid. */
const offer = makeRow({
  id: OFFER_ID,
  amount_per_pu: "2",
  unit: "kg",
  price_1: "1.50",
  price_2: "1.20",
  price_3: "1.00",
});

/** The same offer, but already ordered (carries an OrderContent id). */
const orderedRow = makeRow({
  id: OFFER_ID,
  order_content_id: ORDER_CONTENT_ID,
  amount_per_pu: "2",
  price_1: "1.50",
  price_2: "1.20",
  price_3: "1.00",
});

function makeParams(
  overrides: Partial<Parameters<typeof useCustomerOrderMutations>[0]> = {},
) {
  return {
    resellerId: RESELLER_ID,
    selectedYear: 2026,
    selectedWeek: 20,
    selectedDay: 3,
    finalTiers: [1, 3, 5],
    // A customer: the server prices their lines.
    setsPrice: false,
    invalidateOrders: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  createMock.mockReset().mockResolvedValue(undefined);
  updateMock.mockReset().mockResolvedValue(undefined);
  notifySuccessMock.mockReset();
  notifyErrorMock.mockReset();
});

// ── calculatePricePerUnit ───────────────────────────────────────────────────

describe("calculatePricePerUnit", () => {
  it("returns price_1 below tier-2 threshold", () => {
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    expect(result.current.calculatePricePerUnit(2, offer)).toBe(1.5);
  });

  it("returns price_2 at tier-2 threshold (3) but below tier-3 (5)", () => {
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    expect(result.current.calculatePricePerUnit(3, offer)).toBe(1.2);
    expect(result.current.calculatePricePerUnit(4, offer)).toBe(1.2);
  });

  it("returns price_3 at tier-3 threshold (5) and above", () => {
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    expect(result.current.calculatePricePerUnit(5, offer)).toBe(1.0);
    expect(result.current.calculatePricePerUnit(100, offer)).toBe(1.0);
  });

  it("falls back to price_1 when higher-tier price is 0 (not configured)", () => {
    const cheapOffer = { ...offer, price_2: "0", price_3: "0" };
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    expect(result.current.calculatePricePerUnit(10, cheapOffer)).toBe(1.5);
  });
});

// ── handleAmountChange ──────────────────────────────────────────────────────

describe("handleAmountChange", () => {
  it("stores the pending amount for a given offer id", () => {
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    act(() => {
      result.current.handleAmountChange(OFFER_ID, 4);
    });
    expect(result.current.orderAmounts).toEqual({ [OFFER_ID]: 4 });
  });

  it("treats null as 0 (input cleared)", () => {
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    act(() => {
      result.current.handleAmountChange(OFFER_ID, null);
    });
    expect(result.current.orderAmounts).toEqual({ [OFFER_ID]: 0 });
  });
});

// ── discardChanges ──────────────────────────────────────────────────────────

describe("discardChanges", () => {
  it("drops the pending amounts and their stock errors", async () => {
    createMock.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        data: {
          code: "order_content.insufficient_stock",
          message: "Not enough stock available.",
          details: { offer_id: OFFER_ID, available: 2.0, requested: 16.0 },
        },
      },
    });
    const { result } = renderHook(() => useCustomerOrderMutations(makeParams()));
    act(() => result.current.handleAmountChange(OFFER_ID, 8));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });
    expect(result.current.stockErrors[OFFER_ID]).toBeDefined();

    act(() => result.current.discardChanges());
    expect(result.current.orderAmounts).toEqual({});
    expect(result.current.stockErrors).toEqual({});
  });
});

// ── handleSaveAll — routing ─────────────────────────────────────────────────

describe("handleSaveAll — create + update routing", () => {
  it("POSTs a customer's new line without a price", async () => {
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 3));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });

    expect(createMock).toHaveBeenCalledTimes(1);
    expect(updateMock).not.toHaveBeenCalled();
    const [payload] = createMock.mock.calls[0]!;
    expect(payload).not.toHaveProperty("price_per_unit");
    expect(payload).toEqual({
      offer: OFFER_ID,
      year: 2026,
      delivery_week: 20,
      day_number: 3,
      reseller: RESELLER_ID,
      // 3 (input) * 2 (amount_per_pu) = 6.000
      amount: "6.000",
      unit: "kg",
    });
  });

  it("POSTs the office's new line at its tier price", async () => {
    const params = makeParams({ setsPrice: true });
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 3));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });

    expect(createMock).toHaveBeenCalledWith({
      offer: OFFER_ID,
      year: 2026,
      delivery_week: 20,
      day_number: 3,
      reseller: RESELLER_ID,
      amount: "6.000",
      // tier-2 hit at amount=3 → price_2 = 1.20
      price_per_unit: "1.2",
      unit: "kg",
    });
  });

  it("PATCHes a customer's existing line with only its amount (no 'unit', no price)", async () => {
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 6));
    await act(async () => {
      await result.current.handleSaveAll([orderedRow]);
    });

    expect(updateMock).toHaveBeenCalledTimes(1);
    expect(createMock).not.toHaveBeenCalled();
    const [orderId, payload] = updateMock.mock.calls[0]!;
    expect(orderId).toBe(ORDER_CONTENT_ID);
    expect(payload).toEqual({
      amount: "12.000", // 6 * amount_per_pu(2)
    });
  });

  it("PATCHes the office's existing line with its amount and tier price", async () => {
    const params = makeParams({ setsPrice: true });
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 6));
    await act(async () => {
      await result.current.handleSaveAll([orderedRow]);
    });

    const [orderId, payload] = updateMock.mock.calls[0]!;
    expect(orderId).toBe(ORDER_CONTENT_ID);
    expect(payload).not.toHaveProperty("unit");
    expect(payload).toEqual({
      amount: "12.000",
      price_per_unit: "1", // tier-3 hit at amount=6
    });
  });

  it("saves a mix of new + existing rows in one batch", async () => {
    const otherNew = makeRow({
      id: "offer-999",
      amount_per_pu: "1",
      unit: "kg",
      price_1: "2.00",
    });
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => {
      result.current.handleAmountChange(OFFER_ID, 6); // existing → PATCH
      result.current.handleAmountChange("offer-999", 1); // new → POST
    });
    await act(async () => {
      await result.current.handleSaveAll([orderedRow, otherNew]);
    });

    expect(updateMock).toHaveBeenCalledTimes(1);
    expect(createMock).toHaveBeenCalledTimes(1);
  });

  it("skips untouched rows and finalized rows", async () => {
    const finalized = makeRow({
      id: "offer-fin",
      order_content_id: "oc-fin",
      order_is_finalized: true,
      amount_per_pu: "1",
      price_1: "1.00",
    });
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    // touch only the finalized row; the plain offer stays untouched
    act(() => result.current.handleAmountChange("offer-fin", 4));
    await act(async () => {
      await result.current.handleSaveAll([offer, finalized]);
    });

    expect(createMock).not.toHaveBeenCalled();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it("saves no amount typed back to the saved one, and settles it", async () => {
    const savedRow = makeRow({
      id: OFFER_ID,
      order_content_id: ORDER_CONTENT_ID,
      amount_per_pu: "2",
      ordered_amount_num: 6,
    });
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => {
      result.current.handleAmountChange(OFFER_ID, 6); // the saved amount
      result.current.handleAmountChange("offer-new", 0); // typed, then cleared
    });
    await act(async () => {
      await result.current.handleSaveAll([
        savedRow,
        makeRow({ id: "offer-new", amount_per_pu: "1", unit: "kg" }),
      ]);
    });

    expect(updateMock).not.toHaveBeenCalled();
    expect(createMock).not.toHaveBeenCalled();
    expect(result.current.orderAmounts).toEqual({});
  });
});

describe("hasPendingChange", () => {
  it("is true only for a typed amount that differs from the saved one", () => {
    const savedRow = makeRow({
      id: OFFER_ID,
      order_content_id: ORDER_CONTENT_ID,
      ordered_amount_num: 6,
    });
    expect(hasPendingChange(savedRow, {})).toBe(false);
    expect(hasPendingChange(savedRow, { [OFFER_ID]: 6 })).toBe(false);
    expect(hasPendingChange(savedRow, { [OFFER_ID]: 4 })).toBe(true);
    expect(hasPendingChange(offer, { [OFFER_ID]: 0 })).toBe(false);
    expect(hasPendingChange(offer, { [OFFER_ID]: 2 })).toBe(true);
  });

  it("counts a whole number typed over a fractional saved amount", () => {
    // 5 kg on a 2 kg PU, shown rounded as 3: typing 3 saves 6 kg.
    const fractional = makeRow({ id: OFFER_ID, ordered_amount_num: 2.5 });
    expect(hasPendingChange(fractional, { [OFFER_ID]: 3 })).toBe(true);
  });
});

// ── handleSaveAll — success / failure state ─────────────────────────────────

describe("handleSaveAll — success + failure", () => {
  it("on success: clears amounts, notifies + invalidates", async () => {
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 2));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });

    expect(result.current.orderAmounts).toEqual({});
    expect(result.current.saving).toBe(false);
    expect(notifySuccessMock).toHaveBeenCalledTimes(1);
    expect(params.invalidateOrders).toHaveBeenCalledTimes(1);
  });

  it("on a non-stock failure: toasts the error, keeps the typed amounts", async () => {
    createMock.mockRejectedValueOnce(new Error("boom"));
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 1));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });

    expect(notifyErrorMock).toHaveBeenCalledTimes(1);
    expect(notifySuccessMock).not.toHaveBeenCalled();
    // the amount stays so the reseller can retry
    expect(result.current.orderAmounts[OFFER_ID]).toBe(1);
    expect(result.current.saving).toBe(false);
    expect(result.current.stockErrors).toEqual({});
    expect(params.invalidateOrders).toHaveBeenCalledTimes(1);
  });

  it("on an insufficient-stock failure: records the error INLINE (no toast)", async () => {
    // Canonical Jasmin error body on an axios-shaped rejection.
    createMock.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        data: {
          code: "order_content.insufficient_stock",
          message: "Not enough stock available. Available: 2.000, Requested: 16.000",
          details: { offer_id: OFFER_ID, available: 2.0, requested: 16.0 },
        },
      },
    });
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 8));
    await act(async () => {
      await result.current.handleSaveAll([offer]);
    });

    // Inline, not a toast
    expect(notifyErrorMock).not.toHaveBeenCalled();
    expect(notifySuccessMock).not.toHaveBeenCalled();
    expect(result.current.stockErrors[OFFER_ID]).toEqual({
      available: 2,
      requested: 16,
    });
    // The over-order stays typed in
    expect(result.current.orderAmounts[OFFER_ID]).toBe(8);
    expect(params.invalidateOrders).toHaveBeenCalledTimes(1);

    // Editing the amount clears the inline error (red state goes away)
    act(() => result.current.handleAmountChange(OFFER_ID, 1));
    expect(result.current.stockErrors[OFFER_ID]).toBeUndefined();
  });

  it("in a mixed batch keeps only the failed row's amount and stock error", async () => {
    createMock.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        data: {
          code: "order_content.insufficient_stock",
          message: "Not enough stock available.",
          details: { available: 2.0, requested: 6.0 },
        },
      },
    });
    const otherNew = makeRow({ id: "offer-999", amount_per_pu: "1", unit: "kg" });
    const params = makeParams();
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => {
      result.current.handleAmountChange(OFFER_ID, 6); // existing → PATCH, saved
      result.current.handleAmountChange("offer-999", 6); // new → POST, refused
    });
    await act(async () => {
      await result.current.handleSaveAll([orderedRow, otherNew]);
    });

    expect(updateMock).toHaveBeenCalledTimes(1);
    expect(result.current.orderAmounts).toEqual({ "offer-999": 6 });
    expect(Object.keys(result.current.stockErrors)).toEqual(["offer-999"]);
    expect(notifySuccessMock).not.toHaveBeenCalled();
  });

  it("keeps the typed amounts until the refetched order is in", async () => {
    let refetched: () => void = () => {};
    const params = makeParams({
      invalidateOrders: vi.fn(
        () => new Promise<void>((resolve) => (refetched = resolve)),
      ),
    });
    const { result } = renderHook(() => useCustomerOrderMutations(params));

    act(() => result.current.handleAmountChange(OFFER_ID, 2));
    let saved: Promise<void> = Promise.resolve();
    await act(async () => {
      saved = result.current.handleSaveAll([offer]);
      await Promise.resolve();
    });

    expect(result.current.saving).toBe(true);
    expect(result.current.orderAmounts).toEqual({ [OFFER_ID]: 2 });

    await act(async () => {
      refetched();
      await saved;
    });
    expect(result.current.saving).toBe(false);
    expect(result.current.orderAmounts).toEqual({});
  });

  it("leaves the amounts of a failed save out of the day switched to meanwhile", async () => {
    createMock.mockRejectedValueOnce(new Error("boom"));
    let refetched: () => void = () => {};
    const tuesday = makeParams({
      invalidateOrders: vi.fn(
        () => new Promise<void>((resolve) => (refetched = resolve)),
      ),
    });
    const { result, rerender } = renderHook(
      (params) => useCustomerOrderMutations(params),
      { initialProps: tuesday },
    );

    act(() => result.current.handleAmountChange(OFFER_ID, 2));
    let saved: Promise<void> = Promise.resolve();
    await act(async () => {
      saved = result.current.handleSaveAll([offer]);
      await Promise.resolve();
    });
    rerender({ ...tuesday, selectedDay: 4 });

    await act(async () => {
      refetched();
      await saved;
    });
    expect(result.current.orderAmounts).toEqual({});
    expect(result.current.saving).toBe(false);
  });
});
