/**
 * Tier-4 seam test for ``OrderAmountCell``.
 *
 * While the order is open every row is a stepper (minus, the amount, plus);
 * once it is frozen (the week is over, ordering has closed, the order is
 * locked) or the line is finalized, the cell shows the placed amount, or a
 * dash.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

// ── Mocks ───────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The amount field reads the tenant's number format.
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

import OrderAmountCell from "../OrderAmountCell";
import type { CustomerOrderRow } from "@features/customer/types";

// ── Fixtures ────────────────────────────────────────────────────────────────

const OFFER_ID = "offer-1";
const ORDER_CONTENT_ID = "oc-7";

/** Fixture helper: the cell only reads a handful of row fields. */
const makeRow = (row: Partial<CustomerOrderRow>) => row as CustomerOrderRow;

function makeProps(
  overrides: Partial<Parameters<typeof OrderAmountCell>[0]> = {},
) {
  return {
    record: makeRow({ id: OFFER_ID }),
    orderAmounts: {} as Record<string, number>,
    saving: false,
    isReadOnly: false,
    onAmountChange: vi.fn(),
    onSubmit: vi.fn(),
    ...overrides,
  };
}

function existingOrderRow() {
  return makeRow({
    id: OFFER_ID,
    order_content_id: ORDER_CONTENT_ID,
    order_is_finalized: false,
    ordered_amount_num: 4,
  });
}

const amountInput = () =>
  screen.getByLabelText("customer.amount_of") as HTMLInputElement;
const lessButton = () =>
  screen.getByRole("button", { name: "customer.amount_less" });
const moreButton = () =>
  screen.getByRole("button", { name: "customer.amount_more" });

beforeEach(() => {
  vi.clearAllMocks();
});

// ── Frozen ──────────────────────────────────────────────────────────────────

describe("frozen", () => {
  it.each([
    [4.6, "4,60"],
    [4, "4"],
  ])("shows the placed %s PUs exactly when read-only", (ordered, shown) => {
    render(
      <OrderAmountCell
        {...makeProps({
          isReadOnly: true,
          record: makeRow({ id: OFFER_ID, ordered_amount_num: ordered }),
        })}
      />,
    );
    expect(screen.getByText(shown)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("renders a dash when read-only and nothing is ordered", () => {
    render(
      <OrderAmountCell
        {...makeProps({
          isReadOnly: true,
          record: makeRow({ id: OFFER_ID, ordered_amount_num: null }),
        })}
      />,
    );
    expect(screen.getByText("-")).toBeInTheDocument();
  });

  it("renders a dash when read-only and the ordered amount is 0", () => {
    render(
      <OrderAmountCell
        {...makeProps({
          isReadOnly: true,
          record: makeRow({ id: OFFER_ID, ordered_amount_num: 0 }),
        })}
      />,
    );
    expect(screen.getByText("-")).toBeInTheDocument();
  });

  it("shows a finalized line's amount while the rest of the order is open", () => {
    render(
      <OrderAmountCell
        {...makeProps({
          record: makeRow({
            id: OFFER_ID,
            order_content_id: ORDER_CONTENT_ID,
            order_is_finalized: true,
            ordered_amount_num: 3.2,
          }),
        })}
      />,
    );
    expect(screen.getByText("3,20")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});

// ── Open ────────────────────────────────────────────────────────────────────

describe("open", () => {
  it("seeds the input with the rounded existing ordered amount when no pending edit exists", () => {
    render(<OrderAmountCell {...makeProps({ record: existingOrderRow() })} />);
    expect(amountInput().value).toBe("4");
  });

  it("renders an empty input for a not-yet-ordered offer", () => {
    render(<OrderAmountCell {...makeProps()} />);
    expect(amountInput().value).toBe("");
  });

  it("prefers the pending value in orderAmounts over the seeded ordered amount", () => {
    render(
      <OrderAmountCell
        {...makeProps({
          record: existingOrderRow(),
          orderAmounts: { [OFFER_ID]: 9 },
        })}
      />,
    );
    expect(amountInput().value).toBe("9");
  });

  it("calls onAmountChange while typing", async () => {
    const props = makeProps();
    render(<OrderAmountCell {...props} />);

    await userEvent.type(amountInput(), "3");
    expect(props.onAmountChange).toHaveBeenLastCalledWith(OFFER_ID, 3);
  });

  it("passes no negative amount on", async () => {
    const onAmountChange = vi.fn();
    render(<OrderAmountCell {...makeProps({ onAmountChange })} />);

    await userEvent.click(amountInput());
    await userEvent.paste("-5");
    await userEvent.tab();
    for (const [, value] of onAmountChange.mock.calls) {
      expect(value).toBeGreaterThanOrEqual(0);
    }
  });

  it("reads a typed decimal comma and keeps whole PUs", async () => {
    const onAmountChange = vi.fn();
    render(<OrderAmountCell {...makeProps({ onAmountChange })} />);

    await userEvent.type(amountInput(), "2,5");
    await userEvent.tab();
    expect(onAmountChange).toHaveBeenCalled();
    const [, last] = onAmountChange.mock.calls.at(-1) ?? [];
    expect(Number.isInteger(last)).toBe(true);
  });

  it("calls onSubmit on Enter", async () => {
    const props = makeProps({ record: existingOrderRow() });
    render(<OrderAmountCell {...props} />);

    await userEvent.type(amountInput(), "{Enter}");
    expect(props.onSubmit).toHaveBeenCalledTimes(1);
  });

  it("disables the input and both steps while saving", () => {
    render(
      <OrderAmountCell
        {...makeProps({ saving: true, record: existingOrderRow() })}
      />,
    );
    expect(amountInput()).toBeDisabled();
    expect(lessButton()).toBeDisabled();
    expect(moreButton()).toBeDisabled();
  });

  it("steps the saved amount down and up by one PU", async () => {
    const props = makeProps({ record: existingOrderRow() });
    render(<OrderAmountCell {...props} />);

    await userEvent.click(lessButton());
    expect(props.onAmountChange).toHaveBeenLastCalledWith(OFFER_ID, 3);
    await userEvent.click(moreButton());
    expect(props.onAmountChange).toHaveBeenLastCalledWith(OFFER_ID, 5);
  });

  it("steps from the pending amount when one is typed", async () => {
    const props = makeProps({
      record: existingOrderRow(),
      orderAmounts: { [OFFER_ID]: 9 },
    });
    render(<OrderAmountCell {...props} />);

    await userEvent.click(moreButton());
    expect(props.onAmountChange).toHaveBeenLastCalledWith(OFFER_ID, 10);
  });

  it("steps a not-yet-ordered offer up from 0 and never below it", async () => {
    const props = makeProps();
    render(<OrderAmountCell {...props} />);

    expect(lessButton()).toBeDisabled();
    await userEvent.click(moreButton());
    expect(props.onAmountChange).toHaveBeenLastCalledWith(OFFER_ID, 1);
  });

  it("paints the input red + shows the ceiling note when the row has a stock error", () => {
    const { container } = render(
      <OrderAmountCell
        {...makeProps({
          // available is the VPE ceiling directly (floor(5) = 5)
          stockError: { available: 5, requested: 16 },
        })}
      />,
    );
    // AntD paints a status-error class somewhere on the input tree when
    // status="error" (exact class varies by variant/affix wrapper)
    expect(
      container.querySelector('[class*="status-error"]'),
    ).toBeInTheDocument();
    // The i18n mock returns the key; it doesn't interpolate the count.
    expect(
      screen.getByText("customer.insufficient_stock_tag"),
    ).toBeInTheDocument();
  });

  it("shows no stock tag when the row has no stock error", () => {
    render(<OrderAmountCell {...makeProps({ record: existingOrderRow() })} />);
    expect(
      screen.queryByText("customer.insufficient_stock_tag"),
    ).not.toBeInTheDocument();
  });
});
