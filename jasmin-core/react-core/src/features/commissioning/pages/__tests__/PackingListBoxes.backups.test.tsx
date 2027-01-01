/**
 * PackingListBoxes: the article planned as a backup, under the article it
 * replaces, in the table, on the printed list and on a phone card. Rendered
 * like PackingListBoxes.test.tsx, with the generated commissioning client as
 * the mocking boundary, on Tuesday 6 October 2026 (ISO week 41).
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const NOW = vi.hoisted(() => {
  const now = new Date(2026, 9, 6, 12, 0);
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(now);
  return now;
});

// One `t` for every render, as react-i18next keeps it.
const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key),
}));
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

const viewport = vi.hoisted(() => ({ mobile: false }));
vi.mock("@hooks/configuration/useIsMobile", () => ({
  useIsMobile: () => viewport.mobile,
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

// A user without roles gets no edit arrows.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: [] } }),
}));

const api = vi.hoisted(() => ({
  deliveryDays: vi.fn(),
  granularity: vi.fn(),
  boxesMatrix: vi.fn(),
}));
vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const queryHook = (path: string, request: () => unknown) =>
    function useGeneratedQuery(params?: unknown, options?: { query?: { enabled?: boolean } }) {
      return useQuery({
        queryKey: [`/api/commissioning/${path}/`, ...(params ? [params] : [])],
        queryFn: async () => request(),
        enabled: options?.query?.enabled,
      });
    };
  return {
    useCommissioningSharesDeliveryDaysList: queryHook("shares_delivery_days", api.deliveryDays),
    useCommissioningDeliveryStationsList: queryHook("delivery_stations", () => []),
    useCommissioningShareArticlesList: queryHook("share_articles", () => []),
    useCommissioningGranularityRetrieve: queryHook("granularity", api.granularity),
    useCommissioningPackingListBoxesMatrixRetrieve: queryHook(
      "packing_list/boxes_matrix",
      api.boxesMatrix,
    ),
    useCommissioningPackingListMemberAmountsRetrieve: queryHook(
      "packing_list/member_amounts",
      () => ({ columns: [], rows: [] }),
    ),
  };
});

vi.mock("@features/commissioning/components/ShareWeightsSection", () => ({
  default: () => null,
}));

// The page only needs its download button; the barrel would also load every
// other PDF template of the app.
vi.mock("@features/commissioning/pdfs", async () => ({
  PackingBoxesMatrixPDFGenerator: (
    await import("@features/commissioning/pdfs/exports/PackingBoxesMatrixPDFGenerator")
  ).default,
}));
vi.mock("@features/commissioning/pdfs/exports/PackingBoxesMatrixPDF", () => ({
  default: function PackingBoxesMatrixPDF() {
    return null;
  },
}));

const printed = vi.hoisted(() => ({ documents: [] as Record<string, unknown>[] }));
// Partial: other commissioning modules register fonts with the real library
// when they load.
vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  pdf: (document: { props: Record<string, unknown> }) => ({
    toBlob: async () => {
      printed.documents.push(document.props);
      return new Blob(["%PDF-1.7"], { type: "application/pdf" });
    },
  }),
}));
vi.mock("@shared/utils/downloadBlob", () => ({ downloadBlob: () => {} }));

import PackingListBoxes from "../PackingListBoxes";
import {
  ALIKE_ALL_DAY,
  article,
  deliveryDay,
  MEDIUM,
  SMALL,
  TUESDAY,
  TUESDAY_COLUMNS,
} from "./packingListBoxes.fixtures";
import { cardOf, figuresOn, rowOf } from "./packingListBoxes.helpers";

const KILOS = "commissioning.units.kg";
const VARIES = "commissioning.backup_amount_varies";
const NO_BREAK_SPACE = "\u00a0";

/** Chard planned for spinach: a few grams in the small box, and in the medium
 *  one an amount the stations don't share. */
const CHARD = {
  share_article_id: "sa-Chard",
  share_article_name: "Chard",
  unit: "KG",
  size: "L",
  amounts: { [SMALL.key]: 0.015, [MEDIUM.key]: null },
};

async function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <PackingListBoxes />
    </QueryClientProvider>,
  );
  await screen.findByText("Spinach");
}

/** A cell as its lines: [main] or [main, the backup's]. */
function linesOf(cell: Element): string[] {
  const backup = cell.querySelector(".text-subline");
  return backup
    ? [backup.previousElementSibling?.textContent ?? "", backup.textContent ?? ""]
    : [cell.textContent ?? ""];
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  viewport.mobile = false;
  printed.documents = [];
  api.deliveryDays.mockReset().mockReturnValue([deliveryDay("day-tue", TUESDAY)]);
  api.granularity.mockReset().mockReturnValue(ALIKE_ALL_DAY);
  api.boxesMatrix.mockReset().mockReturnValue({
    columns: TUESDAY_COLUMNS,
    rows: [article("Spinach", "KG", "M", TUESDAY_COLUMNS, [0.2, 0.3, 0.3, 0], "", [CHARD])],
  });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("PackingListBoxes backups", () => {
  it("lists a backup under its article with its amount per box, and says where the stations' differ", async () => {
    await renderPage();

    expect(Array.from(rowOf("Spinach").querySelectorAll("td"), linesOf)).toEqual([
      ["Spinach", "commissioning.backup: Chard"],
      [KILOS, KILOS],
      ["0,20", "0,015"],
      ["0,30", VARIES],
      ["0,30", NO_BREAK_SPACE],
      [NO_BREAK_SPACE, NO_BREAK_SPACE],
      [""],
    ]);
  });

  it("hands the printed list each backup with its labels", async () => {
    await renderPage();

    await userEvent.click(screen.getByRole("button", { name: /download\.packing_list$/ }));

    await waitFor(() => expect(printed.documents).toHaveLength(1));
    expect(printed.documents[0]!.data).toEqual([
      expect.objectContaining({
        share_article_name: "Spinach",
        backups: [{ ...CHARD, unit_label: KILOS, size_label: "commissioning.large" }],
      }),
    ]);
  });

  it("shows a backup's amounts on the phone's card below the article's", async () => {
    viewport.mobile = true;
    await renderPage();

    const card = cardOf("Spinach");
    expect(card).toHaveTextContent("commissioning.backup: Chard commissioning.large");
    expect(figuresOn(card)).toEqual([
      ["Veg commissioning.S", `0,20 ${KILOS}`],
      ["Veg commissioning.M", `0,30 ${KILOS}`],
      ["Veg commissioning.MHoney commissioning.S", `0,30 ${KILOS}`],
      ["Veg commissioning.S", `0,015 ${KILOS}`],
      ["Veg commissioning.M", VARIES],
    ]);
  });
});
