/**
 * BackupModal's unit: picking an article fills in the unit it is usually
 * counted in, which the office can change; a stored backup keeps its own.
 *
 * The farm delivers one share size on Tuesdays. The real EditableTable and
 * planning axes render; the generated commissioning client is the mocking
 * boundary. Nothing here reads today's date.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ShareArticle } from "@shared/api/generated/models";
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

const api = vi.hoisted(() => ({
  update: vi.fn<(id: string, payload: object) => Promise<unknown>>(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const useListQuery = (path: string, params: unknown, answer: () => unknown) =>
    useQuery({
      queryKey: [`/api/commissioning/${path}/`, params],
      queryFn: async () => answer(),
    });
  return {
    useCommissioningSharesDeliveryDaysList: (params: unknown) =>
      useListQuery("shares_delivery_days", params, () => [TUESDAY]),
    useCommissioningShareTypeVariationsList: (params: unknown) =>
      useListQuery("share_type_variations", params, () => [SMALL]),
    useCommissioningShareArticlesList: (params: unknown) =>
      useListQuery("share_articles", params, () => ARTICLES),
    commissioningHarvestSharePlanningBackupUpdate: (id: string, payload: object) =>
      api.update(id, payload),
  };
});

import BackupModal from "../BackupModal";

const TUESDAY = makeSharesDeliveryDay({
  id: "tue",
  day_number: 1,
  valid_from: "2025-01-06",
  delivery_stations: [{ id: "mill", short_name: "Mill", tour_number: 1, stop_order: 1 }],
});
const SMALL = makeShareTypeVariation({
  id: "small",
  size: "S",
  sort_order: 1,
  share_type: "st-harvest",
  valid_from: "2026-01-05",
});

type DefaultUnit = ShareArticle["default_movement_unit"];
const article = (id: string, name: string, unit: DefaultUnit | null) =>
  makeShareArticle({ id, name, default_movement_unit: unit as DefaultUnit, is_active: true });
const ARTICLES = [
  article("art-beet", "Beetroot", "KG"),
  article("art-lettuce", "Lettuce", "PCS"),
  article("art-herbs", "Herbs", null),
];

const KILOS = "commissioning.units.kg";
const PIECES = "commissioning.units.pcs";

/** A row of carrots by the kilo with beetroot as its backup. */
const rowWithBackupUnit = (backup_unit: string) => ({
  id: "row-carrots",
  key: "row-carrots",
  share_article_name: "Carrots",
  unit: "KG",
  size: "M",
  backup_share_article: "art-beet",
  backup_share_article_name: "Beetroot",
  backup_unit,
  backup_size: "M",
  backup_day_tue_variation_small: "0.500",
});

const backupRow = () =>
  document.querySelector<HTMLElement>(".ant-modal .ant-table-tbody > tr.ant-table-row")!;

async function startEditing(backupUnit = "KG") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <BackupModal
        open
        onClose={() => {}}
        data={rowWithBackupUnit(backupUnit)}
        year={2026}
        delivery_week={42}
        shareOption="HARVEST_SHARE"
      />
    </QueryClientProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "table.edit" }));
}

/** Picks `option` in the backup row's select named `select`. */
async function pick(select: string, option: string) {
  await userEvent.click(within(backupRow()).getByRole("combobox", { name: select }));
  const item = await waitFor(() => {
    const match = document.querySelector(
      `.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option[title="${option}"]`,
    );
    if (!match) throw new Error(`No option ${option} is offered`);
    return match;
  });
  await userEvent.click(item);
}
const pickArticle = (name: string) => pick("commissioning.vegetable", name);
const pickUnit = (unit: string) => pick("commissioning.unit", unit);

/** Saves the row; returns what went to the backend. */
async function save() {
  await userEvent.click(screen.getByRole("button", { name: "table.save" }));
  await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
  return api.update.mock.calls[0]![1] as Record<string, unknown>;
}

beforeEach(() => {
  api.update.mockReset().mockImplementation(async (_id, payload) => ({
    ...rowWithBackupUnit("KG"),
    ...payload,
  }));
});

describe("BackupModal unit", () => {
  it("fills in the picked article's default unit", async () => {
    await startEditing();

    await pickArticle("Lettuce");

    await waitFor(() => expect(backupRow()).toHaveTextContent(PIECES));
    expect(await save()).toMatchObject({
      backup_share_article: "art-lettuce",
      backup_unit: "PCS",
    });
  });

  it("saves the unit the office picks instead of the article's default", async () => {
    await startEditing();

    await pickArticle("Lettuce");
    await pickUnit(KILOS);

    expect(await save()).toMatchObject({
      backup_share_article: "art-lettuce",
      backup_unit: "KG",
    });
  });

  it("leaves no unit of the article picked before on one without a default unit", async () => {
    await startEditing();

    await pickArticle("Lettuce");
    await pickArticle("Herbs");

    expect(await save()).toMatchObject({
      backup_share_article: "art-herbs",
      backup_unit: null,
    });
  });

  it("keeps a stored backup's unit that isn't its article's default", async () => {
    await startEditing("PCS");

    expect(backupRow()).toHaveTextContent(PIECES);
    const amount = within(backupRow()).getByRole("textbox");
    await userEvent.clear(amount);
    await userEvent.type(amount, "2");

    expect(await save()).toMatchObject({
      backup_share_article: "art-beet",
      backup_unit: "PCS",
      day_tue_variation_small: "2",
    });
  });
});
