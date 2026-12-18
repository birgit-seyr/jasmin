/**
 * BackupModal in the planning's modes: the backup is edited per week, per
 * tour or per station as the planning page plans, or in a finer mode where
 * the row's backup amounts already differ below the page's.
 *
 * The farm delivers on Tuesdays to the mill (tour 1) and the pond (tour 2),
 * and on Thursdays to the farm shop (tour 1), in one share size. The real
 * EditableTable and planning axes render; the generated commissioning client
 * is the mocking boundary. Nothing here reads today's date.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SharesDeliveryDay } from "@shared/api/generated/models";
import { makeShareArticle, makeSharesDeliveryDay, makeShareTypeVariation } from "@/test/modelFixtures";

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
  const tenant = makeUseTenantMock({
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

const api = vi.hoisted(() => ({ update: vi.fn() }));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const useListQuery = (path: string, params: unknown, answer: unknown) =>
    useQuery({
      queryKey: [`/api/commissioning/${path}/`, params],
      queryFn: async () => answer,
    });
  return {
    useCommissioningSharesDeliveryDaysList: (params: unknown) =>
      useListQuery("shares_delivery_days", params, DELIVERY_DAYS),
    useCommissioningShareTypeVariationsList: (params: unknown) =>
      useListQuery("share_type_variations", params, [SMALL]),
    useCommissioningShareArticlesList: (params: unknown) =>
      useListQuery("share_articles", params, [
        makeShareArticle({
          id: "art-beet",
          name: "Beetroot",
          default_movement_unit: "KG",
          is_active: true,
        }),
      ]),
    commissioningHarvestSharePlanningBackupUpdate: (id: string, payload: unknown) =>
      api.update(id, payload),
  };
});

import BackupModal from "../BackupModal";
import { backupPlanningMode } from "../../utils/backupPlanningMode";

const station = (id: string, short_name: string, tour_number: number) => ({
  id,
  short_name,
  tour_number,
  stop_order: 1,
});

const DELIVERY_DAYS: SharesDeliveryDay[] = [
  makeSharesDeliveryDay({
    id: "tue",
    day_number: 1,
    valid_from: "2025-01-06",
    used_tours: [1, 2],
    delivery_stations: [station("mill", "Mill", 1), station("pond", "Pond", 2)],
  }),
  makeSharesDeliveryDay({
    id: "thu",
    day_number: 3,
    valid_from: "2025-01-06",
    used_tours: [1],
    delivery_stations: [station("shop", "Shop", 1)],
  }),
];

const SMALL = makeShareTypeVariation({
  id: "small",
  size: "S",
  sort_order: 1,
  share_type: "st-harvest",
  valid_from: "2026-01-05",
});

const cell = (day: string, tier = "") => `day_${day}_variation_small${tier}`;

const ROW = {
  id: "row-carrots",
  key: "row-carrots",
  share_article_name: "Carrots",
  unit: "KG",
  size: "M",
  backup_share_article: "art-beet",
  backup_share_article_name: "Beetroot",
  backup_unit: "KG",
  backup_size: "M",
};

function renderModal(planningMode: string, row: Record<string, unknown> = ROW) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <BackupModal
        visible
        onClose={() => {}}
        data={row as typeof ROW & Record<string, unknown>}
        year={2026}
        delivery_week={42}
        shareOption="HARVEST_SHARE"
        planningMode={planningMode}
      />
    </QueryClientProvider>,
  );
}

const headers = () =>
  screen.getAllByRole("columnheader").map((header) => header.textContent);

/** Types `amounts` into the backup row's amount inputs, in column order, and
 *  saves; returns what went to the backend. */
async function saveAmounts(...amounts: string[]) {
  await userEvent.click(await screen.findByRole("button", { name: "table.edit" }));
  const inputs = within(screen.getByRole("dialog")).getAllByRole("textbox");
  expect(inputs).toHaveLength(amounts.length);
  for (const [index, amount] of amounts.entries()) {
    await userEvent.clear(inputs[index]!);
    await userEvent.type(inputs[index]!, amount);
  }
  await userEvent.click(screen.getByRole("button", { name: "table.save" }));
  await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
  return api.update.mock.calls[0]![1] as Record<string, unknown>;
}

beforeEach(() => {
  api.update.mockReset().mockImplementation(async (_id: string, payload: object) => ({
    ...ROW,
    ...payload,
  }));
});

describe("BackupModal in the planning's modes", () => {
  it("plans one amount per size for the whole week and saves it for every day", async () => {
    renderModal("weeks");
    await screen.findByRole("columnheader", { name: "commissioning.S" });

    const payload = await saveAmounts("2");

    expect(payload).toMatchObject({ [cell("tue")]: "2", [cell("thu")]: "2" });
  });

  it("plans per tour", async () => {
    renderModal("tours");
    await waitFor(() => expect(headers()).toContain("T2"));

    const payload = await saveAmounts("1", "2", "3");

    expect(payload).toMatchObject({
      [cell("tue", "_tour_1")]: "1",
      [cell("tue", "_tour_2")]: "2",
      [cell("thu", "_tour_1")]: "3",
    });
  });

  it("plans per station", async () => {
    renderModal("stations");
    await waitFor(() => expect(headers()).toEqual(expect.arrayContaining(["Mill", "Pond", "Shop"])));

    const payload = await saveAmounts("1", "2", "3");

    expect(payload).toMatchObject({
      [cell("tue", "_station_mill")]: "1",
      [cell("tue", "_station_pond")]: "2",
      [cell("thu", "_station_shop")]: "3",
    });
  });

  it("opens per tour where the tours of a day hold different backups", async () => {
    renderModal("basic", {
      ...ROW,
      [`backup_${cell("tue")}`]: "1.000",
      [`backup_${cell("tue", "_station_mill")}`]: "1.000",
      [`backup_${cell("tue", "_station_pond")}`]: "2.000",
    });

    await waitFor(() => expect(headers()).toContain("T2"));
  });
});

describe("backupPlanningMode", () => {
  const backup = (amounts: Record<string, string>) =>
    Object.fromEntries(
      Object.entries(amounts).map(([key, amount]) => [`backup_${key}`, amount]),
    );

  it("plans per station where the stations of a tour hold different backups", () => {
    const shop2 = station("shop-2", "Shop 2", 1);
    const days = [
      { ...DELIVERY_DAYS[1], delivery_stations: [station("shop", "Shop", 1), shop2] },
    ];
    const row = backup({
      [cell("thu", "_station_shop")]: "1",
      [cell("thu", "_station_shop-2")]: "2",
    });

    expect(backupPlanningMode("tours", row, days, [SMALL])).toBe("stations");
  });

  it("plans per day where the days hold different backups, and keeps a finer page mode", () => {
    const row = backup({ [cell("tue")]: "1", [cell("thu")]: "2" });

    expect(backupPlanningMode("weeks", row, DELIVERY_DAYS, [SMALL])).toBe("basic");
    expect(backupPlanningMode("stations", row, DELIVERY_DAYS, [SMALL])).toBe("stations");
  });

  it("keeps the week where every day holds the same backup", () => {
    const row = backup({ [cell("tue")]: "1", [cell("thu")]: "1" });

    expect(backupPlanningMode("weeks", row, DELIVERY_DAYS, [SMALL])).toBe("weeks");
  });
});
