/**
 * ``useSubscriptionListColumns`` passes the tenant's onboarding mode to
 * ``useSubscriptionTerm`` as ``allowPastStart``: the Subscriptions grid is edited by the
 * office only, so while the mode is on any Monday may be the start date. A
 * row's suggested price is the one of the price window its start falls in.
 *
 * Boundary mocked: react-i18next, every hook the column factory reads and the
 * shared column / UI modules except the real ``LinkButton``. The term hook
 * records the options it receives.
 */
import React from "react";
import dayjs, { type Dayjs } from "dayjs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const hookState = vi.hoisted(() => ({
  onboardingMode: false,
  termOptions: undefined as { allowPastStart?: boolean } | undefined,
  computeValidUntil: (() => null) as (
    validFrom: Dayjs,
    options: { cycle?: string | null },
  ) => Dayjs | null,
}));

// The size's price windows: 20.00 from 5 January 2026, 22.00 (15.00 for a
// trial) from 4 January 2027.
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningShareTypeVariationPriceList: () => ({
    data: [
      { share_type_variation: "var-m", valid_from: "2026-01-05", valid_until: "2027-01-03", price_per_delivery: "20.00" },
      {
        share_type_variation: "var-m", valid_from: "2027-01-04", valid_until: null,
        price_per_delivery: "22.00", price_per_delivery_if_trial: "15.00",
      },
    ],
  }),
}));

vi.mock("@hooks/configuration/useTenant", () => ({
  useTenant: () => ({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "onboarding_mode" ? hookState.onboardingMode : defaultValue,
  }),
}));
vi.mock("@hooks/configuration/useCurrency", () => ({
  useCurrency: () => ({ currencySymbol: "€" }),
}));
vi.mock("@hooks/configuration/useDateFormat", () => ({
  useDateFormat: () => ({
    dateFormat: "DD.MM.YYYY",
    formatDate: (value: unknown) => (value ? String(value) : null),
  }),
}));
vi.mock("@hooks/useNumberFormat", () => ({
  useNumberFormat: () => ({ format: (value: number) => String(value) }),
}));
vi.mock("@hooks/useSubscriptionTerm", () => ({
  useSubscriptionTerm: (options?: { allowPastStart?: boolean }) => {
    hookState.termOptions = options;
    return {
      allowsTrial: true,
      computeValidUntil: hookState.computeValidUntil,
      disabledValidFromDate: () => false,
    };
  },
}));
vi.mock("@hooks/columns/useActiveStatusColumn", () => ({
  useActiveStatusColumn: () => ({ key: "active_status" }),
}));
vi.mock("@hooks/columns/useSepaMandateColumn", () => ({
  useSepaMandateColumn: () => ({ key: "sepa_mandate" }),
}));
vi.mock("@hooks/columns/useTimeBoundColumns", () => ({
  useTimeBoundColumns: () => ({
    validFromColumn: { key: "valid_from", dataIndex: "valid_from" },
    validUntilColumn: { key: "valid_until", dataIndex: "valid_until" },
  }),
}));
vi.mock("../columns/useSharedSubscriptionColumns", () => ({
  useSharedSubscriptionColumns: ({
    shareTypeVariationRender,
  }: {
    shareTypeVariationRender: unknown;
  }) => ({
    displayIdColumn: { key: "display_id" },
    memberColumn: { key: "member" },
    shareTypeVariationColumn: {
      key: "share_type_variation",
      render: shareTypeVariationRender,
    },
    quantityColumn: { key: "quantity" },
    deliveryStationDayColumn: { key: "delivery_station_day" },
  }),
}));
vi.mock("@shared/tables", async () => ({
  ...(await vi.importActual<typeof import("@shared/tables/newRow")>(
    "@shared/tables/newRow",
  )),
  adminConfirmationColumn: () => ({ key: "admin_confirmed" }),
}));
vi.mock("@shared/ui", async () => {
  const { LinkButton } = await vi.importActual<
    typeof import("@shared/ui/ButtonLibrary")
  >("@shared/ui/ButtonLibrary");
  return {
    LinkButton,
    StatusButton: () => null,
    StatusTag: ({ children }: { children: React.ReactNode }) => <b>{children}</b>,
    ToolTipIcon: ({ title }: { title: string }) => <i aria-label={title} />,
  };
});

import { useSubscriptionListColumns } from "../columns/useSubscriptionListColumns";

function renderColumns(
  paymentCycles: { value: string; label: string }[] = [],
  allShareTypeVariations: Record<string, unknown>[] = [
    { value: "var-m", active_price_per_delivery: "20.00" },
  ],
  variationDeliveryCycleById = new Map<string, string>(),
  renewalOverlaps = new Map<string, Record<string, unknown>>(),
) {
  return renderHook(() =>
    useSubscriptionListColumns({
      subscriptions: [],
      renewalOverlaps,
      members: [],
      paymentCycles,
      allShareTypeVariations,
      variationDeliveryCycleById,
      getDeliveryStationDaysForRow: () => [],
      getShareTypeVariationsForRow: () => [],
      getAdminStatus: () => ({ variant: "adminPending", key: "admin_pending" }),
      onOpenAdminConfirmation: () => {},
      adminStatusSorter: () => 0,
      recentlyAddedIds: new Set<string>(),
      onCancel: () => {},
      onShowLog: () => {},
      getMandateForMember: () => undefined,
      onShowSepaDetails: () => {},
    } as unknown as Parameters<typeof useSubscriptionListColumns>[0]),
  );
}

beforeEach(() => {
  hookState.onboardingMode = false;
  hookState.termOptions = undefined;
  hookState.computeValidUntil = () => null;
});

describe("useSubscriptionListColumns start-date rule", () => {
  it("keeps the lead time while onboarding mode is off", () => {
    const { result } = renderColumns();

    expect(result.current.columns.length).toBeGreaterThan(0);
    expect(hookState.termOptions).toEqual({ allowPastStart: false });
  });

  it("allows any Monday as the start while onboarding mode is on", () => {
    hookState.onboardingMode = true;
    renderColumns();

    expect(hookState.termOptions).toEqual({ allowPastStart: true });
  });
});

describe("useSubscriptionListColumns variation window", () => {
  type DateRule = (current: Dayjs, record: Record<string, unknown>) => boolean;
  const dateRule = (key: string) =>
    renderColumns([], [{ value: "var-m", valid_from: "2026-03-02", valid_until: "2026-06-28" }])
      .result.current.columns.find((candidate: { key?: unknown }) => candidate.key === key)
      ?.disabledDate as DateRule;
  const row = { key: "1", share_type_variation: "var-m" };

  it("offers no start outside the row's variation", () => {
    const disabled = dateRule("valid_from");

    expect(disabled(dayjs("2026-02-23"), row)).toBe(true);
    expect(disabled(dayjs("2026-03-02"), row)).toBe(false);
    expect(disabled(dayjs("2026-06-29"), row)).toBe(true);
  });

  it("offers no end after the row's variation ends", () => {
    const disabled = dateRule("valid_until");

    expect(disabled(dayjs("2026-06-28"), row)).toBe(false);
    expect(disabled(dayjs("2026-07-05"), row)).toBe(true);
  });
});

describe("useSubscriptionListColumns payment cycle", () => {
  function paymentCycleDisabled(cycleCount: number) {
    const cycles = Array.from({ length: cycleCount }, (_, index) => ({
      value: `cycle-${index}`,
      label: `Cycle ${index}`,
    }));
    const column = renderColumns(cycles).result.current.columns.find(
      (candidate: { key?: unknown }) => candidate.key === "payment_cycle_name",
    );
    return column?.disabled as (record: Record<string, unknown>) => boolean;
  }

  it("is fixed on a saved abo when only one cycle is allowed", () => {
    const disabled = paymentCycleDisabled(1);

    expect(disabled({ key: "abo-1", admin_confirmed: false })).toBe(true);
    // The new row still picks it: it has no stored cycle to save.
    expect(disabled({ key: -1 })).toBe(false);
  });

  it("stays editable with several cycles until the abo is confirmed", () => {
    const disabled = paymentCycleDisabled(2);

    expect(disabled({ key: "abo-1", admin_confirmed: false })).toBe(false);
    expect(disabled({ key: "abo-1", admin_confirmed: true })).toBe(true);
    expect(disabled({ key: -1 })).toBe(false);
  });
});

describe("useSubscriptionListColumns cancellation deadline", () => {
  function deadlineCell(value: string | null, record: Record<string, unknown>) {
    const column = renderColumns().result.current.columns.find(
      (candidate: { key?: unknown }) => candidate.key === "automatically_renewed_at",
    );
    const renderCell = column?.render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => React.ReactNode;
    return renderCell(value, record);
  }

  it("says that a term whose renewal the office deleted isn't renewed", () => {
    expect(
      deadlineCell("2026-11-15", {
        key: "1",
        renewal_declined_at: "2026-11-30T11:00:00Z",
      }),
    ).toBe("abos.renewal_declined");
  });

  it("shows the deadline of any other term", () => {
    expect(deadlineCell("2026-11-15", { key: "1", renewal_declined_at: null })).toBe(
      "2026-11-15",
    );
  });

  it("stays empty for a term without a deadline", () => {
    expect(deadlineCell(null, { key: "1" })).toBe("");
  });
});

describe("useSubscriptionListColumns member link", () => {
  function renderLinkCell(record: Record<string, unknown>) {
    const column = renderColumns().result.current.columns.find(
      (candidate: { key?: unknown }) => candidate.key === "link",
    );
    const renderCell = column?.render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => React.ReactNode;
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/abos"]}>
        <Routes>
          <Route path="/abos" element={<>{renderCell(undefined, record)}</>} />
          <Route path="/members/members/:id" element={<p>Member page</p>} />
        </Routes>
      </MemoryRouter>,
    );
    return { user };
  }

  it("opens the member of a saved abo", async () => {
    const { user } = renderLinkCell({ key: "abo-1", member: "m-1" });

    const link = screen.getByRole("link", { name: "members.view_details" });
    expect(link).toHaveAttribute("href", "/members/members/m-1");
    await user.click(link);

    expect(screen.getByText("Member page")).toBeInTheDocument();
  });

  it.each([
    ["the new row", { key: -1, member: "m-1" }],
    ["a row in edit", { key: "abo-1", member: "m-1", isEditing: true }],
  ])("goes nowhere from %s", async (_, record) => {
    const { user } = renderLinkCell(record);

    const link = screen.getByText((__, element) => element?.tagName === "A");
    expect(link).not.toHaveAttribute("href");
    expect(link).toHaveAttribute("aria-disabled", "true");
    await user.click(link);

    expect(screen.queryByText("Member page")).not.toBeInTheDocument();
  });
});

describe("useSubscriptionListColumns size cell", () => {
  function sizeCell(record: Record<string, unknown>) {
    const other = { key: "s-9", renewal_display_id: "9", valid_from: "2027-01-04" };
    const column = renderColumns([], [], new Map(), new Map([["draft", other]]))
      .result.current.columns.find(
        (candidate: { key?: unknown }) => candidate.key === "share_type_variation",
      );
    const renderCell = column?.render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => React.ReactNode;
    return render(<>{renderCell("Gemüse M", record)}</>).container;
  }

  it("marks a renewal that would run beside another subscription", () => {
    expect(sizeCell({ key: "draft", id: "draft" })).toHaveTextContent(
      "Gemüse Mabos.renewal_overlap_tag",
    );
    expect(screen.getByLabelText("abos.renewal_overlap_notice")).toBeInTheDocument();
  });

  it("shows any other row's size alone, and its on-off mark", () => {
    expect(sizeCell({ key: "s-1", id: "s-1" }).textContent).toBe("Gemüse M");
    expect(
      sizeCell({ key: "s-2", id: "s-2", requires_optin: true }).textContent,
    ).toBe("Gemüse Mabos.on_off_tag");
  });
});

describe("useSubscriptionListColumns trial term", () => {
  it.each([
    ["the size just picked in a new row", { key: -1 }, "01.03.2026"],
    [
      "the size changed on a draft",
      { key: "abo-1", share_type_variation: "var-weekly" },
      "01.03.2026",
    ],
  ])("follows the cycle of %s", (_case, record, validUntil) => {
    hookState.computeValidUntil = (validFrom, { cycle }) =>
      validFrom.add(cycle === "EVEN_WEEKS" ? 8 : 4, "week").subtract(1, "day");
    const column = renderColumns(
      [],
      [{ value: "var-fortnightly" }, { value: "var-weekly" }],
      new Map([
        ["var-fortnightly", "EVEN_WEEKS"],
        ["var-weekly", "WEEKLY"],
      ]),
    ).result.current.columns.find(
      (candidate: { key?: unknown }) => candidate.key === "is_trial",
    );
    const values: Record<string, unknown> = {
      share_type_variation_string: "var-fortnightly",
      valid_from: "05.01.2026",
    };

    const patch = column?.onFieldChange?.(
      true,
      record,
      {
        setFieldsValue: vi.fn(),
        getFieldValue: (name: string) => values[name],
      } as unknown as Parameters<NonNullable<typeof column.onFieldChange>>[2],
      "is_trial",
    );

    expect(patch).toMatchObject({ valid_until: validUntil });
  });
});

describe("useSubscriptionListColumns suggested price", () => {
  /** Moves the start of a row of the M size, whose price field holds `price`. */
  function moveStart(validFrom: string, price: string, isTrial = false) {
    const column = renderColumns().result.current.columns.find(
      (candidate: { key?: unknown }) => candidate.key === "valid_from",
    );
    const values: Record<string, unknown> = {
      share_type_variation_string: "var-m",
      price_per_delivery: price,
      is_trial: isTrial,
    };
    const form = { setFieldsValue: vi.fn(), getFieldValue: (name: string) => values[name] };
    column?.onFieldChange?.(
      validFrom,
      { key: -1 },
      form as unknown as Parameters<NonNullable<typeof column.onFieldChange>>[2],
      "valid_from",
    );
    return form.setFieldsValue;
  }

  it("follows the start into the price window it falls in", () => {
    expect(moveStart("04.01.2027", "20.00")).toHaveBeenCalledWith({ price_per_delivery: "22.00" });
  });

  it("suggests a trial row the window's trial price", () => {
    expect(moveStart("04.01.2027", "", true)).toHaveBeenCalledWith({ price_per_delivery: "15.00" });
  });

  it("falls back to today's price for a start before every window", () => {
    expect(moveStart("29.12.2025", "22.00")).toHaveBeenCalledWith({ price_per_delivery: "20.00" });
  });

  it("keeps a price the office typed", () => {
    expect(moveStart("04.01.2027", "18.50")).not.toHaveBeenCalledWith(
      expect.objectContaining({ price_per_delivery: expect.anything() }),
    );
  });
});
