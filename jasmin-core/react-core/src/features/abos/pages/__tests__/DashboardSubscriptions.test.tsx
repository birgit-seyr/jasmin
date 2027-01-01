/**
 * DashboardSubscriptions: what the page shows while its figures load and when
 * one of its requests fails. The generated hooks are real TanStack queries
 * around spies, and the charts are stubbed, as only their presence counts here.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

// One ``t`` for every call, as the real hook keeps it stable across renders.
const i18nMock = vi.hoisted(() => ({ t: (key: string) => key }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
  });
  return { useTenant: () => tenant };
});

const api = vi.hoisted(() => ({
  subscriptions: vi.fn<() => Promise<unknown>>(),
  variations: vi.fn<() => Promise<unknown>>(),
  income: vi.fn<() => Promise<unknown>>(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  return {
    useCommissioningAbosList: () =>
      useQuery({
        queryKey: ["subscriptions"],
        queryFn: async () => api.subscriptions(),
      }),
    useCommissioningShareTypeVariationsList: () =>
      useQuery({
        queryKey: ["variations"],
        queryFn: async () => api.variations(),
      }),
    useCommissioningShareTypeVariationPriceList: () => ({ data: [] }),
  };
});

vi.mock(
  "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule",
  async () => {
    const { useQuery } = await import("@tanstack/react-query");
    return {
      usePaymentsChargeSchedulesIncomeByMonthList: (params: unknown) =>
        useQuery({
          queryKey: ["income", params],
          queryFn: async () => api.income(),
        }),
    };
  },
);

vi.mock("@shared/ui/StatsAreaChart", () => ({
  default: () => <div data-testid="chart" />,
}));

import DashboardSubscriptions from "../DashboardSubscriptions";

function renderPage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false, gcTime: 0 } },
        })
      }
    >
      <DashboardSubscriptions />
    </QueryClientProvider>,
  );
}

const spinner = () => document.querySelector(".ant-spin-spinning");

beforeEach(() => {
  for (const request of Object.values(api)) {
    request.mockReset().mockResolvedValue([]);
  }
});

describe("DashboardSubscriptions", () => {
  it("shows its charts and no alert once everything is loaded", async () => {
    renderPage();

    await waitFor(() => expect(spinner()).not.toBeInTheDocument());
    expect(screen.getAllByTestId("chart")).toHaveLength(2);
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });

  it.each(["subscriptions", "variations", "income"] as const)(
    "says when the %s can't be loaded, and asks for them alone again",
    async (failing) => {
      const user = userEvent.setup();
      api[failing].mockRejectedValue(new Error("offline"));
      renderPage();

      expect(
        await screen.findByText("table.load_failed_title"),
      ).toBeInTheDocument();
      await waitFor(() => expect(spinner()).not.toBeInTheDocument());
      expect(screen.queryByTestId("chart")).not.toBeInTheDocument();

      let deliver: (rows: unknown[]) => void = () => {};
      api[failing].mockImplementation(
        () => new Promise((resolve) => (deliver = resolve)),
      );
      await user.click(screen.getByRole("button", { name: "table.retry" }));
      await waitFor(() => expect(spinner()).toBeInTheDocument());

      deliver([]);
      await waitFor(() => expect(spinner()).not.toBeInTheDocument());
      expect(screen.getAllByTestId("chart")).toHaveLength(2);
      for (const [name, request] of Object.entries(api)) {
        expect(request).toHaveBeenCalledTimes(name === failing ? 2 : 1);
      }
    },
  );
});
