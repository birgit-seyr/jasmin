/**
 * PlanningShareContentLongTermBase, the cases around its plain use: a target
 * total that can't be split over the sizes, the days around New Year, and the
 * new-article dialog of the additional shares.
 *
 * The page renders directly, without the planning route in front of it. The
 * generated commissioning client is the mocking boundary, its list hooks real
 * TanStack queries around spies; the new-article dialog is a stub. The clock is
 * frozen on Monday 5 October 2026 unless a test travels.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks } from "@/test/profileRenders";

import {
  ARTICLES,
  CARROTS,
  HARVEST,
  HONEY,
  savedSlot,
  SELLERS,
  SUBSCRIBERS,
  TARGET_WEIGHTS,
  VARIATIONS,
} from "./planningShareContentLongTerm.fixtures";
import {
  ADD_ARTICLE,
  ADD_ROW,
  button,
  editingRow,
  field,
  FROM,
  isSpinning,
  LARGE,
  loaded,
  MODE_TOTAL,
  ONLY_EVEN,
  pickArticle,
  rowOf,
  save,
  SMALL,
  TARGET,
  typeInto,
  UNTIL,
} from "./planningShareContentLongTerm.helpers";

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
    tenant: { created_at: "2024-02-01T09:00:00Z" },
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
  variations: vi.fn(), shareArticles: vi.fn(), sellers: vi.fn(), planList: vi.fn(),
  subscriberCounts: vi.fn(), targetWeights: vi.fn(), create: vi.fn(), update: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  type Options = { query?: { enabled?: boolean } };
  const listKey = (path: string, params?: unknown) => [
    `/api/commissioning/${path}/`,
    ...(params ? [params] : []),
  ];
  const useListQuery = (
    path: string,
    params: unknown,
    fetch: (params: unknown) => unknown,
    options?: Options,
  ) =>
    useQuery({
      queryKey: listKey(path, params),
      queryFn: () => fetch(params),
      enabled: options?.query?.enabled,
    });
  return {
    useCommissioningShareTypeVariationsList: (params: unknown, options?: Options) =>
      useListQuery("share_type_variations", params, api.variations, options),
    useCommissioningShareArticlesList: (params: unknown) =>
      useListQuery("share_articles", params, api.shareArticles),
    getCommissioningShareArticlesListQueryKey: (params?: unknown) =>
      listKey("share_articles", params),
    useCommissioningResellersList: (params: unknown) =>
      useListQuery("resellers", params, api.sellers),
    getCommissioningDefaultShareContentsBulkListListQueryKey: (params?: unknown) =>
      listKey("default_share_contents/bulk_list", params),
    useCommissioningDefaultShareContentsBulkListList: (params: unknown) =>
      useListQuery("default_share_contents/bulk_list", params, api.planList),
    useCommissioningDefaultShareContentsSubscriberCountsRetrieve: (params: unknown, options?: Options) =>
      useListQuery("default_share_contents/subscriber_counts", params, api.subscriberCounts, options),
    useCommissioningShareTypeVariationTargetWeightsList: (params: unknown, options?: Options) =>
      useListQuery("share_type_variation_target_weights", params, api.targetWeights, options),
    commissioningDefaultShareContentsBulkCreateCreate: (payload: unknown): unknown =>
      api.create(payload),
    commissioningDefaultShareContentsBulkUpdatePartialUpdate: (id: string, payload: unknown): unknown =>
      api.update(id, payload),
    commissioningDefaultShareContentsBulkDeleteDestroy: vi.fn(),
  };
});

// The props the new-article dialog received on its last render.
const articleDialog = vi.hoisted(() => ({
  props: null as { open: boolean; defaultValues?: Record<string, unknown> } | null,
}));
vi.mock("@features/commissioning/modals", () => ({
  ShareArticleModal: (props: { open: boolean }) => {
    articleDialog.props = props;
    return null;
  },
}));

import PlanningShareContentLongTermBase from "../PlanningShareContentLongTermBase";

const CANNOT_SPLIT = "commissioning.planning_long_term.cannot_split";
const NO_AMOUNTS = "errors.default_share_content.no_amounts — table.save_failed_hint";
const COUNTS = Object.fromEntries(
  Object.entries(SUBSCRIBERS).map(([id, count]) => [id, String(count)]),
);

function renderPage(props: Partial<ComponentProps<typeof PlanningShareContentLongTermBase>> = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <PlanningShareContentLongTermBase
          shareOption={HARVEST}
          shareArticleFilters={{ is_active: true }}
          pageTitle="Plan"
          explainerKey="explainers.planning_long_term_harvest_shares"
          allowTotalMode
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const settled = () => waitFor(() => expect(isSpinning()).toBe(false));

/** Opens the page in the target-total mode, with its inputs loaded. */
async function openTotalMode() {
  renderPage();
  await loaded();
  await userEvent.click(button(MODE_TOTAL));
  await screen.findByRole("columnheader", { name: TARGET });
  await settled();
  await loaded();
}

/** Starts a row for beetroot over weeks 20 to 29. */
async function addBeetroot() {
  await userEvent.click(button(ADD_ROW));
  await pickArticle("Beetroot");
  await typeInto(FROM, "20");
  await typeInto(UNTIL, "29");
}

const editCarrots = () =>
  userEvent.click(within(rowOf("Carrots")).getByRole("button", { name: "table.edit" }));

const hint = () => within(editingRow()).queryByText(CANNOT_SPLIT);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 5, 12, 0));
  articleDialog.props = null;
  api.variations.mockReset().mockResolvedValue(VARIATIONS);
  api.shareArticles.mockReset().mockResolvedValue(ARTICLES);
  api.sellers.mockReset().mockResolvedValue(SELLERS);
  api.planList.mockReset().mockImplementation(async ({ year }: { year: number }) =>
    year === 2026 ? [CARROTS] : [],
  );
  api.subscriberCounts.mockReset().mockResolvedValue(COUNTS);
  api.targetWeights.mockReset().mockResolvedValue(TARGET_WEIGHTS);
  api.create.mockReset().mockImplementation(async (payload: Record<string, unknown>) =>
    savedSlot(null, payload),
  );
  api.update.mockReset().mockImplementation(async (id: string, payload: Record<string, unknown>) =>
    savedSlot(id, payload),
  );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("PlanningShareContentLongTermBase total that can't be split", () => {
  it("empties the amounts of the split before and says so", async () => {
    await openTotalMode();
    await addBeetroot();
    await typeInto(TARGET, "999");
    expect(field(SMALL)).toHaveValue("2,5");
    expect(hint()).not.toBeInTheDocument();

    // Week 21 alone, and only even weeks: no week is left to deliver in.
    await typeInto(FROM, "21");
    await typeInto(UNTIL, "21");
    await userEvent.click(field(ONLY_EVEN));

    expect(field(SMALL)).toHaveValue("");
    expect(field(LARGE)).toHaveValue("");
    expect(hint()).toBeInTheDocument();
    expect(
      within(editingRow()).getByRole("img", { name: `${CANNOT_SPLIT}_hint` }),
    ).toBeInTheDocument();
  });

  it("gives way to the total of an amount typed by hand", async () => {
    api.targetWeights.mockResolvedValue([]);
    await openTotalMode();
    await addBeetroot();
    await typeInto(TARGET, "999");
    expect(hint()).toBeInTheDocument();

    await typeInto(SMALL, "1");

    // 20 small shares × 1 kg × 10 weeks.
    expect(within(editingRow()).getByText("200 commissioning.units.kg")).toBeInTheDocument();
    expect(hint()).not.toBeInTheDocument();
  });

  it.each([
    ["with the total still in it", false],
    ["with the total cleared again", true],
  ])("doesn't save a planned row emptied by it, %s", async (_when, clearsTotal) => {
    api.targetWeights.mockResolvedValue([]);
    await openTotalMode();
    await editCarrots();
    await typeInto(TARGET, "999");
    expect(field(SMALL)).toHaveValue("");
    if (clearsTotal) await userEvent.clear(field(TARGET));

    await save();

    expect(await screen.findByText(NO_AMOUNTS)).toBeInTheDocument();
    expect(field(TARGET)).toHaveAttribute("aria-invalid", "true");
    expect(api.update).not.toHaveBeenCalled();
  });

  it("leaves a planned row's amounts alone while it has no total", async () => {
    await openTotalMode();
    await editCarrots();

    await typeInto(UNTIL, "27");

    expect(field(SMALL)).toHaveValue("3,000");
    expect(hint()).not.toBeInTheDocument();
    await save();
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
    expect(api.update).toHaveBeenCalledWith(
      CARROTS.id,
      expect.objectContaining({ "amount_var-small": "3.000", "amount_var-large": "5.500" }),
    );
  });

  it("says so when the subscriber counts can't be loaded, but not in the other mode", async () => {
    api.subscriberCounts.mockRejectedValue(new Error("Network Error"));
    renderPage();
    await loaded();
    await userEvent.click(button(MODE_TOTAL));
    expect(await screen.findByText("table.load_failed_title")).toBeInTheDocument();

    await userEvent.click(button("commissioning.planning_long_term.mode_per_share"));

    await waitFor(() =>
      expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument(),
    );
  });

  it("holds the table until the subscriber counts are there, then splits", async () => {
    let answer: (counts: Record<string, string>) => void = () => {};
    api.subscriberCounts.mockImplementation(
      () => new Promise((resolve) => (answer = resolve)),
    );
    renderPage();
    await loaded();
    await userEvent.click(button(MODE_TOTAL));
    // The plan is read again with the mode, and is long there by now.
    await waitFor(() => expect(api.planList).toHaveBeenCalledTimes(2));
    await act(() => flushMicrotasks(50));
    expect(isSpinning()).toBe(true);

    await act(async () => answer(COUNTS));
    await settled();
    await addBeetroot();
    await typeInto(TARGET, "999");

    expect(field(SMALL)).toHaveValue("2,5");
    expect(hint()).not.toBeInTheDocument();
  });

  it("doesn't judge a total when the subscriber counts can't be loaded", async () => {
    api.subscriberCounts.mockRejectedValue(new Error("unavailable"));
    await openTotalMode();
    await editCarrots();

    await typeInto(TARGET, "999");

    expect(field(SMALL)).toHaveValue("3,000");
    expect(hint()).not.toBeInTheDocument();
  });

  it("leaves a row without amounts to the server when planning per share", async () => {
    renderPage();
    await loaded();
    await addBeetroot();

    await save();

    await waitFor(() => expect(api.create).toHaveBeenCalledTimes(1));
  });
});

describe("PlanningShareContentLongTermBase around New Year", () => {
  it("opens on 1 January on the year whose week 53 still runs, and lets the office plan it", async () => {
    vi.setSystemTime(new Date(2027, 0, 1, 12, 0));
    renderPage();
    await loaded();

    expect(api.planList).toHaveBeenCalledWith({ year: 2026, share_option: HARVEST });
    expect(api.planList).not.toHaveBeenCalledWith({ year: 2027, share_option: HARVEST });
    expect(button(ADD_ROW)).toBeInTheDocument();
    expect(screen.queryByText("table.past_week_readonly")).not.toBeInTheDocument();
  });
});

describe("PlanningShareContentLongTermBase new article", () => {
  it("opens the dialog for an additional share preset to a bought-in article", async () => {
    renderPage({ shareOption: HONEY, genericArticleColumn: true, allowTotalMode: false });

    await userEvent.click(button(ADD_ARTICLE));

    expect(articleDialog.props?.open).toBe(true);
    expect(articleDialog.props?.defaultValues).toEqual({ is_purchased: true });
  });
});
