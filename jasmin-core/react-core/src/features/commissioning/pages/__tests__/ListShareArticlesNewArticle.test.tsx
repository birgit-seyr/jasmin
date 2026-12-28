/**
 * ListShareArticles, adding an article: the defaults a new row starts with, what marking it bought-in changes,
 * the share option it lands in, and the refusals of the form and of the server. The page is rendered as in
 * ListShareArticles.test.tsx, through the real useCrudListPage, EditableTable and column hooks, with the
 * generated commissioning client as the mocking boundary. The exports and the CSV import stay closed here; the
 * price editor is another screen and stands in as a stub that shows which article it was opened for.
 */

import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import germanErrors from "@shared/i18n/locales/de/errors.json";

// One ``t`` for every call, as the real hook keeps it stable across renders.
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

// The tenant's settings, per test; an unset setting falls back to the caller's
// default. The farm holds no organic certificate.
const tenantState = vi.hoisted(() => ({ settings: {} as Record<string, unknown> }));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenant: { organic_control_number: "" },
    getSetting: (key: string, defaultValue?: unknown) =>
      key in tenantState.settings ? tenantState.settings[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

// ``useRoles`` is real; the office is signed in, with one roles array for
// every render.
const officeRoles = vi.hoisted(() => ["office"]);
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "user-1", roles: officeRoles } }),
}));

// Inline row editing, the mode a new user starts in.
vi.mock("@shared/contexts/ModalContext", () => ({ useModal: () => ({ isModalMode: false }) }));

const api = vi.hoisted(() => ({
  listArticles: vi.fn(), createArticle: vi.fn(), updateArticle: vi.fn(), destroyArticle: vi.fn(),
  listShareOptions: vi.fn(), activeShareOptions: vi.fn(), listCrates: vi.fn(),
  listSellers: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const queryKey = (path: string, params?: unknown) =>
    [`/api/commissioning/${path}/`, ...(params ? [params] : [])];
  const queryHook = (path: string, request: (params?: unknown) => unknown) =>
    function useGeneratedQuery(params?: unknown) {
      return useQuery({ queryKey: queryKey(path, params), queryFn: async () => request(params) });
    };
  return {
    useCommissioningShareArticlesList: queryHook("share_articles", api.listArticles),
    getCommissioningShareArticlesListQueryKey: (params?: unknown) => queryKey("share_articles", params),
    commissioningShareArticlesCreate: (article: unknown): unknown => api.createArticle(article),
    commissioningShareArticlesPartialUpdate: (id: string, article: unknown): unknown =>
      api.updateArticle(id, article),
    commissioningShareArticlesDestroy: (id: string): unknown => api.destroyArticle(id),
    useCommissioningShareOptionsList: queryHook("share_options", api.listShareOptions),
    useCommissioningShareOptionsActiveRetrieve: queryHook("share_options/active", api.activeShareOptions),
    useCommissioningCratesList: queryHook("crates", api.listCrates),
    useCommissioningResellersList: queryHook("resellers", api.listSellers),
  };
});

type Row = Record<string, unknown>;
type PriceModalStubProps = { visible: boolean; share_article: string | null; share_article_name: string };

// No test here opens an export, and a closed one renders nothing.
vi.mock("@features/commissioning/modals", () => ({
  ExportCsv: () => null,
  ExportCsvPricesShareArticle: () => null,
  ExportCsvAllArticles: () => null,
  ShareArticlePriceModal: ({ visible, share_article, share_article_name }: PriceModalStubProps) =>
    visible ? (
      <div role="dialog" aria-label="Prices">
        <p>{`Prices of ${share_article_name} (${share_article})`}</p>
      </div>
    ) : null,
}));

// The import button shows only where the tenant allows uploads, which it
// doesn't here.
vi.mock("@shared/modals", () => ({ CsvImportButton: () => null }));

import { ACTIVE_SHARE_OPTIONS, httpError, LEMONS_NAME, PURCHASED_SUFFIX } from "./listShareArticles.fixtures";
import {
  addButton, bodyRows, BULK_SURCHARGE, cellOf, choose, editCheckbox, editingRow, editRow, field, flag, HONEY_SHARE,
  KG, NAME, pickFilter, PIECES, PURCHASED, renderLoaded, rowOf, saveRow, selectedIn, serveFarm, silenceConsoleErrors,
  startNewArticle, typeInto, UNIT, VEG_SHARE,
} from "./listShareArticles.helpers";

beforeEach(() => {
  tenantState.settings = {};
  serveFarm(api);
});

const created = () => api.createArticle.mock.lastCall?.[0] as Row | undefined;
const createdOnce = () => waitFor(() => expect(api.createArticle).toHaveBeenCalledTimes(1));
const updatedOnce = () => waitFor(() => expect(api.updateArticle).toHaveBeenCalledTimes(1));

describe("ListShareArticles new article", () => {
  it("adds a grown article with the farm's defaults, in the vegetable share", async () => {
    const { user } = await renderLoaded();

    await user.click(addButton()!);
    expect(editCheckbox("commissioning.is_active")).toBeChecked();
    expect(editCheckbox(VEG_SHARE)).toBeChecked();
    expect(editCheckbox(HONEY_SHARE)).not.toBeChecked();
    expect(editCheckbox("commissioning.for_resellers")).toBeChecked();
    expect(editCheckbox(PURCHASED)).not.toBeChecked();
    expect(within(editingRow()).getByRole("button", { name: "commissioning.prices" })).toBeDisabled();
    await typeInto(user, NAME, "Kohlrabi");
    await choose(user, field(UNIT), PIECES);
    await saveRow(user);

    await createdOnce();
    expect(created()).toMatchObject({
      name: "Kohlrabi", default_movement_unit: "PCS", is_active: true, is_purchased: false,
      is_sold_to_resellers: true, share_option_list: ["HARVEST_SHARE"],
    });
    const kohlrabi = await waitFor(() => rowOf("Kohlrabi"));
    expect(cellOf(kohlrabi, UNIT)).toHaveTextContent(PIECES);
    expect(flag(kohlrabi, VEG_SHARE)).toBeChecked();
    await user.click(within(kohlrabi).getByRole("button", { name: "commissioning.prices" }));
    expect(screen.getByRole("dialog", { name: "Prices" })).toHaveTextContent("Prices of Kohlrabi (article-new-1)");
    expect(api.listArticles).toHaveBeenCalledTimes(1);
  });

  it("marks a bought-in article in its name and takes purchase values instead of harvest ones", async () => {
    const { user } = await renderLoaded();
    const harvestInput = () => within(editingRow()).queryByLabelText("commissioning.default_kg_per_pu_harvest");
    const purchaseInput = () => within(editingRow()).queryByLabelText("commissioning.default_kg_per_pu_purchase");

    await startNewArticle(user, "Oranges", KG);
    expect(harvestInput()).toBeInTheDocument();
    expect(purchaseInput()).not.toBeInTheDocument();
    await user.click(editCheckbox(PURCHASED)!);

    expect(harvestInput()).not.toBeInTheDocument();
    await typeInto(user, "commissioning.default_kg_per_pu_purchase", "12,5");
    await saveRow(user);

    await createdOnce();
    const bought = { name: `Oranges ${PURCHASED_SUFFIX}`, is_purchased: true, default_kg_per_pu_purchase: "12.5" };
    expect(created()).toMatchObject(bought);
    const oranges = await waitFor(() => rowOf(`Oranges ${PURCHASED_SUFFIX}`));
    expect(cellOf(oranges, "commissioning.default_kg_per_pu_purchase")).toHaveTextContent("12,500");
  });

  it("shows a bought-in article's supplier and drops it once the article is grown instead", async () => {
    const { user } = await renderLoaded();
    await waitFor(() => expect(cellOf(rowOf(LEMONS_NAME), "commissioning.seller")).toHaveTextContent("Citrus Co"));

    await editRow(user, LEMONS_NAME);
    expect(selectedIn(field("commissioning.seller"))).toBe("Citrus Co");
    await user.click(editCheckbox(PURCHASED)!);
    await typeInto(user, NAME, "Lemons");
    await saveRow(user);

    await updatedOnce();
    expect(api.updateArticle).toHaveBeenCalledWith(
      "article-lemons", expect.objectContaining({ is_purchased: false, seller_1: null }),
    );
  });

  it("puts a new article into the share option the list is filtered to", async () => {
    const { user } = await renderLoaded();
    await pickFilter(user, HONEY_SHARE);

    await startNewArticle(user, "Acacia honey", PIECES);
    expect(editCheckbox(HONEY_SHARE)).toBeChecked();
    await saveRow(user);

    await createdOnce();
    expect(created()?.share_option_list).toEqual(["HONEY_SHARE"]);
    expect(flag(await waitFor(() => rowOf("Acacia honey")), HONEY_SHARE)).toBeChecked();
  });

  it("puts a new article into no share option on a farm without a vegetable share", async () => {
    api.activeShareOptions.mockImplementation(async () => ({ ...ACTIVE_SHARE_OPTIONS, HARVEST_SHARE: false }));
    const { user } = await renderLoaded();

    await startNewArticle(user, "Acacia honey", PIECES);
    expect(editCheckbox(VEG_SHARE)).not.toBeInTheDocument();
    expect(editCheckbox(HONEY_SHARE)).not.toBeChecked();
    await saveRow(user);

    await createdOnce();
    expect(created()?.share_option_list).toEqual([]);
  });

  it("takes a new article repeating one hidden as inactive", async () => {
    const { user } = await renderLoaded();
    expect(screen.queryByText("Radishes")).not.toBeInTheDocument();

    await startNewArticle(user, "Radishes", "commissioning.units.bunch");
    await saveRow(user);

    await createdOnce();
    expect(created()).toMatchObject({ name: "Radishes", default_movement_unit: "BUNCH" });
  });

  it("starts a new article with the farm's surcharge for the bulk packing list", async () => {
    tenantState.settings = { packing_mode: "BULK", percentage_added_to_bulk_packing_list: 15 };
    const { user } = await renderLoaded();

    expect(cellOf(rowOf("Carrots"), BULK_SURCHARGE)).toHaveTextContent("10 %");
    await startNewArticle(user, "Kohlrabi", PIECES);
    expect(within(editingRow()).getByLabelText(BULK_SURCHARGE)).toHaveValue("15");
    await saveRow(user);

    await createdOnce();
    expect(created()).toMatchObject({ percentage_added_to_bulk_packing_list: 15 });
    expect(cellOf(await waitFor(() => rowOf("Kohlrabi")), BULK_SURCHARGE)).toHaveTextContent("15 %");
  });

  it("refuses a new article without a name and a unit", async () => {
    silenceConsoleErrors();
    const { user } = await renderLoaded();

    await user.click(addButton()!);
    await saveRow(user);

    expect(await screen.findByText("table.required_missing — table.save_failed_hint")).toBeVisible();
    expect(within(editingRow()).getAllByText("table.required")).toHaveLength(2);
    expect(api.createArticle).not.toHaveBeenCalled();
  });

  it("shows the server's refusal of an article with the name, unit and purchase flag of an active one", async () => {
    silenceConsoleErrors();
    const message = "An active article with this name, unit and bought-in flag already exists; deactivate it first.";
    api.createArticle.mockRejectedValue(
      httpError(409, { code: "share_article.already_exists", message, details: { non_field_errors: [message] } }),
    );
    const { user } = await renderLoaded();

    await startNewArticle(user, "Carrots", KG);
    await saveRow(user);

    const banner = `${germanErrors.share_article.already_exists} — table.save_failed_hint`;
    expect(await screen.findByText(banner)).toBeVisible();
    expect(api.createArticle).toHaveBeenCalledOnce();
  });

  it("shows the server's refusal of an article number another article has", async () => {
    silenceConsoleErrors();
    const message = "share article with this article number already exists.";
    api.createArticle.mockRejectedValue(
      httpError(400, {
        code: "data.value_taken", message, field: "article_number", details: { article_number: [message] },
      }),
    );
    const { user } = await renderLoaded();

    await startNewArticle(user, "Kohlrabi", PIECES);
    await typeInto(user, "commissioning.article_number", "A-100");
    await saveRow(user);

    const banner = `commissioning.article_number: ${germanErrors.data.value_taken} — table.save_failed_hint`;
    expect(await screen.findByText(banner)).toBeVisible();
    expect(within(editingRow()).getByLabelText("commissioning.article_number")).toBeInvalid();
    expect(screen.queryByText("Kohlrabi")).not.toBeInTheDocument();
  });

  it("opens a new row with the + key", async () => {
    const { user } = await renderLoaded();

    await user.keyboard("+");

    expect(within(editingRow()).getByLabelText(NAME)).toHaveValue("");
    expect(bodyRows()).toHaveLength(5);
  });
});
