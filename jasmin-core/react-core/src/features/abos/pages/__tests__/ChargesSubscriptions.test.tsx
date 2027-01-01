import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import {
  ChargeScheduleStatusEnum,
  type ChargeSchedule,
} from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

// The selectors fetch their own options; the page only needs them to render.
vi.mock("@shared/selectors", () => ({
  MemberSelector: () => null,
  MonthSelector: () => null,
  YearSelector: () => null,
}));

const charges = vi.hoisted(() => ({ rows: [] as unknown[], refetch: vi.fn() }));
vi.mock(
  "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule",
  () => ({
    getPaymentsChargeSchedulesListQueryKey: () => ["charges"],
    paymentsChargeSchedulesRegenerateCreate: vi.fn(),
    usePaymentsChargeSchedulesList: () => ({
      data: charges.rows,
      isFetching: false,
      refetch: charges.refetch,
    }),
  }),
);

import { paymentsChargeSchedulesRegenerateCreate } from "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule";
import ChargesSubscriptions from "../ChargesSubscriptions";

/** ``count`` members named "Member 001" …, each with two monthly charges. */
function twoChargesEach(count: number): ChargeSchedule[] {
  return Array.from({ length: count }, (_, index) => {
    const number = String(index + 1).padStart(3, "0");
    return ["2026-10-01", "2026-11-01"].map((due): ChargeSchedule => ({
      id: `charge-${number}-${due}`,
      member: `member-${number}`,
      member_name: `Member ${number}`,
      // Unnumbered, so the member column shows the name alone.
      member_number: null,
      subscription: `sub-${number}`,
      subscription_label: "Vegetables M",
      period_start: due,
      period_end: due,
      due_date: due,
      expected_amount: "20.00",
      status: ChargeScheduleStatusEnum.PLANNED,
      // A planned charge is in no billing run yet.
      billing_run: null,
      end_to_end_id: "",
    }));
  }).flat();
}

function renderPage(
  wrap: (node: React.ReactNode) => React.ReactNode = (node) => node,
) {
  render(
    wrap(
      <QueryClientProvider client={new QueryClient()}>
        <ChargesSubscriptions />
      </QueryClientProvider>,
    ),
  );
}

/** The table row holding ``text``. */
const rowWith = (text: string) => screen.getByText(text).closest("tr")!;

describe("ChargesSubscriptions", () => {
  it("does not re-render in a loop on mount", async () => {
    charges.rows = twoChargesEach(1);
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByText("Member 001");
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  it("shows a size without a name in the reader's language", () => {
    const [charge] = twoChargesEach(1);
    charges.rows = [{ ...charge, subscription_label: "Vegetables - HALF" }];
    renderPage();

    expect(screen.getByText("Vegetables - commissioning.HALF")).toBeInTheDocument();
  });

  it("lines each member's subtotal row up with the charge rows", () => {
    charges.rows = twoChargesEach(1);
    renderPage();

    const memberCell = screen.getByText("Member 001").closest("td")!;
    expect(memberCell).toHaveAttribute("rowspan", "3");

    const subtotalCells = within(rowWith("abos.charges_subtotal_label")).getAllByRole(
      "cell",
    );
    // The label spans the four charge columns and the amount follows; the
    // member column is covered by the first charge's cell.
    expect(subtotalCells).toHaveLength(2);
    expect(subtotalCells[0]).toHaveAttribute("colspan", "4");
  });

  it("pages by member, so a member's charges never split across pages", async () => {
    charges.rows = twoChargesEach(51);
    renderPage();

    // 50 members a page: the 50th member's charges and subtotal are all here.
    expect(screen.getByText("Member 050").closest("td")).toHaveAttribute(
      "rowspan",
      "3",
    );
    expect(screen.queryByText("Member 051")).not.toBeInTheDocument();

    await userEvent.click(
      within(screen.getByRole("listitem", { name: "2" })).getByRole("button"),
    );

    expect(screen.getByText("Member 051").closest("td")).toHaveAttribute(
      "rowspan",
      "3",
    );
    expect(screen.getAllByText("abos.charges_subtotal_label")).toHaveLength(1);
  });

  it("recalculates the planned charges only once the office confirms", async () => {
    charges.rows = twoChargesEach(1);
    vi.mocked(paymentsChargeSchedulesRegenerateCreate).mockResolvedValue({
      regenerated_subscriptions: 1,
      details: {},
    } as never);
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "abos.charges_regenerate" }));
    expect(screen.getByText("abos.charges_regenerate_confirm")).toBeInTheDocument();
    expect(paymentsChargeSchedulesRegenerateCreate).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "common.yes" }));
    expect(paymentsChargeSchedulesRegenerateCreate).toHaveBeenCalledTimes(1);
  });

  it("loads the charges again after a run that stopped with an error", async () => {
    vi.mocked(paymentsChargeSchedulesRegenerateCreate).mockRejectedValue(
      new Error("stopped"),
    );
    charges.refetch.mockClear();
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "abos.charges_regenerate" }));
    await userEvent.click(screen.getByRole("button", { name: "common.yes" }));

    await waitFor(() => expect(charges.refetch).toHaveBeenCalledOnce());
  });
});

// A user without roles gets no edit arrows.
vi.mock("@shared/contexts/AuthContext", () => ({ useAuth: () => ({ user: { roles: [] } }) }));
