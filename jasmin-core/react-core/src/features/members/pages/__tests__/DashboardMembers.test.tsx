/**
 * DashboardMembers: a failed load shows as such, never as a farm without
 * members. The generated hook is a real TanStack query around a spy; the chart
 * is stubbed, as only its presence counts here.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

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

const fetchGrowth = vi.hoisted(() => vi.fn<() => Promise<unknown>>());
vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  return {
    useCommissioningMemberGrowthStatisticsList: () =>
      useQuery({ queryKey: ["growth"], queryFn: async () => fetchGrowth() }),
  };
});

vi.mock("@shared/ui/StatsAreaChart", () => ({
  default: () => <div data-testid="chart" />,
}));

import DashboardMembers from "../DashboardMembers";

it("says when the figures can't be loaded, and shows the chart once a retry works", async () => {
  const user = userEvent.setup();
  fetchGrowth.mockRejectedValueOnce(new Error("offline")).mockResolvedValue([]);
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false, gcTime: 0 } },
        })
      }
    >
      <DashboardMembers />
    </QueryClientProvider>,
  );

  expect(await screen.findByText("table.load_failed_title")).toBeInTheDocument();
  expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  await waitFor(() =>
    expect(document.querySelector(".ant-spin-spinning")).toBeNull(),
  );

  await user.click(screen.getByRole("button", { name: "table.retry" }));

  expect(await screen.findByTestId("chart")).toBeInTheDocument();
  expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
});
