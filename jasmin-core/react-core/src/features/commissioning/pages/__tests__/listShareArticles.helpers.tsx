/**
 * What the share article list tests share: the server the generated client's
 * spies answer from, the page rendered as the app does, the labels its columns
 * and fields carry, and ways to read and drive its table as the office does.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent, { PointerEventsCheckLevel } from "@testing-library/user-event";
import { vi, type Mock } from "vitest";

import type { ShareArticle } from "@shared/api/generated/models";
import { profileRenders } from "@/test/profileRenders";

import ListShareArticles from "../ListShareArticles";
import {
  ACTIVE_SHARE_OPTIONS, APPLES, asListed, BLANK_ARTICLE, CARROTS, CITRUS_CO, CRATES, FOREST_HONEY, httpError, LEMONS,
  optionFields, RADISHES, SHARE_OPTIONS,
} from "./listShareArticles.fixtures";

type Row = Record<string, unknown>;

// ── The server ──────────────────────────────────────────────────────────────

/** What the server currently holds; the list requests answer from it. */
export const server = { articles: [] as ShareArticle[] };

type ApiSpies = Record<
  | "listArticles" | "createArticle" | "updateArticle" | "destroyArticle"
  | "listShareOptions" | "activeShareOptions" | "listCrates" | "listSellers",
  Mock
>;

/** Resets the client's spies to a server that holds the farm's articles and echoes a saved article the way
 *  the backend does. */
export function serveFarm(api: ApiSpies) {
  server.articles = [APPLES, CARROTS, FOREST_HONEY, LEMONS, RADISHES];
  let createdCount = 0;
  api.listArticles.mockReset().mockImplementation(async () => [...server.articles]);
  api.listShareOptions.mockReset().mockImplementation(async () => SHARE_OPTIONS);
  api.activeShareOptions.mockReset().mockImplementation(async () => ACTIVE_SHARE_OPTIONS);
  api.listCrates.mockReset().mockImplementation(async () => CRATES);
  api.listSellers.mockReset().mockImplementation(async () => [CITRUS_CO]);
  api.createArticle.mockReset().mockImplementation(async (payload: Row) => {
    createdCount += 1;
    const { key: _key, share_option_list: options = [], ...fields } = payload;
    const id = `article-new-${createdCount}`;
    const saved = asListed({ ...BLANK_ARTICLE, ...fields, ...optionFields(options as string[]), id });
    server.articles = [...server.articles, saved];
    return saved;
  });
  api.updateArticle.mockReset().mockImplementation(async (id: string, payload: Row) => {
    const current = server.articles.find((each) => each.id === id);
    if (!current) throw httpError(404, { code: "share_article.not_found", message: "Not found." });
    const { key: _key, share_option_list: options, ...fields } = payload;
    const saved = asListed({ ...current, ...fields, ...(options ? optionFields(options as string[]) : {}), id });
    server.articles = server.articles.map((each) => (each.id === id ? saved : each));
    return saved;
  });
  api.destroyArticle.mockReset().mockImplementation(async (id: string) => {
    server.articles = server.articles.filter((each) => each.id !== id);
  });
}

// ── The page ────────────────────────────────────────────────────────────────

export function renderPage() {
  // No keystroke delay, and no ``pointer-events`` check before each click: it
  // reads every ancestor's computed style, which the styles AntD injects make
  // slow in jsdom.
  const user = userEvent.setup({ delay: null, pointerEventsCheck: PointerEventsCheckLevel.Never });
  const profiler = profileRenders();
  const defaultOptions = { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } };
  const queryClient = new QueryClient({ defaultOptions });
  render(<QueryClientProvider client={queryClient}>{profiler.wrap(<ListShareArticles />)}</QueryClientProvider>);
  return { user, profiler };
}

export const NAME = "commissioning.name";
export const UNIT = "commissioning.default_movement_unit";
export const PURCHASED = "commissioning.is_purchased";
export const DESCRIPTION = "commissioning.description";
export const ORGANIC = "commissioning.organic_status";
export const BULK_SURCHARGE = "commissioning.percentage_added_to_bulk_packing_list";
export const VEG_SHARE = "commissioning.share_option.HARVEST_SHARE";
export const HONEY_SHARE = "commissioning.share_option.HONEY_SHARE";
export const KG = "commissioning.units.kg";
export const PIECES = "commissioning.units.pcs";
export const EXPORTS = /commissioning\.(export_prices|share_article_list_csv_export|export_all_articles_combined)/;

/** Renders the page and waits until the articles and the share-option filter are there. */
export async function renderLoaded() {
  const rendered = renderPage();
  await screen.findByText("Carrots");
  await screen.findByRole("radio", { name: HONEY_SHARE });
  return rendered;
}

// ── The table ───────────────────────────────────────────────────────────────

export const bodyRows = () =>
  Array.from(document.querySelectorAll<HTMLElement>(".ant-table-tbody > tr.ant-table-row"));

export const columnTitles = () =>
  Array.from(document.querySelectorAll(".ant-table-thead > tr > th")).map((th) => th.textContent?.trim() ?? "");

function rowAround(element: HTMLElement, what: string): HTMLElement {
  const row = element.closest("tr");
  if (!row) throw new Error(`No table row ${what}`);
  return row;
}
export const rowOf = (text: string) => rowAround(screen.getByText(text), `shows ${text}`);
/** The row being edited inline — the one offering a save button. */
export const editingRow = () => rowAround(screen.getByRole("button", { name: "table.save" }), "is being edited");

export function cellOf(row: HTMLElement, columnTitle: string): HTMLElement {
  const index = columnTitles().indexOf(columnTitle);
  const cell = row.querySelectorAll<HTMLElement>(":scope > td")[index];
  if (index < 0 || !cell) throw new Error(`No column titled ${columnTitle}`);
  return cell;
}

/** The text of each of `titles`' cells in `row`, by column title. */
export const cellTexts = (row: HTMLElement, titles: string[]) =>
  Object.fromEntries(titles.map((title) => [title, cellOf(row, title).textContent]));

export const shownNames = () => bodyRows().map((row) => cellOf(row, NAME).textContent);

/** The read-only checkbox a row shows for one of its flags. */
export const flag = (row: HTMLElement, columnTitle: string) =>
  within(cellOf(row, columnTitle)).getByRole("checkbox");

export const rowButton = (text: string, name: string) => within(rowOf(text)).getByRole("button", { name });
export const addButton = () => screen.queryByRole("button", { name: /table\.add_record/ });
// AntD's Spin turns itself off in an effect, a render after the rows arrive,
// so a test waits for it to go.
export const spinner = () => document.querySelector(".ant-spin-spinning");

type User = ReturnType<typeof userEvent.setup>;

/** Picks a share-option filter; AntD hides the radio input behind its button. */
export const pickFilter = (user: User, name: string) =>
  user.click(screen.getByRole("radio", { name }).closest("label")!);

export const editCheckbox = (name: string) => within(editingRow()).queryByRole("checkbox", { name });
export const field = (name: string) => within(editingRow()).getByRole("combobox", { name });
export const editRow = (user: User, name: string) => user.click(rowButton(name, "table.edit"));
export const saveRow = (user: User) => user.click(screen.getByRole("button", { name: "table.save" }));

export async function deleteRow(user: User, name: string) {
  await user.click(rowButton(name, "table.delete"));
  await user.click(await screen.findByRole("button", { name: "table.yes" }));
}

export async function typeInto(user: User, label: string, text: string) {
  const input = within(editingRow()).getByLabelText(label);
  await user.clear(input);
  await user.type(input, text);
}

function openPopup(selector: string): HTMLElement {
  const popups = Array.from(document.querySelectorAll<HTMLElement>(selector));
  const popup = popups.filter((each) => !/-hidden\b/.test(each.className)).pop();
  if (!popup) throw new Error(`Nothing open matches ${selector}`);
  return popup;
}

export async function choose(user: User, select: HTMLElement, option: string) {
  await user.click(select);
  await user.click(within(openPopup(".ant-select-dropdown")).getByText(option));
}

export async function optionsOf(user: User, select: HTMLElement): Promise<string[]> {
  await user.click(select);
  const options = openPopup(".ant-select-dropdown").querySelectorAll(".ant-select-item-option-content");
  return Array.from(options).map((option) => option.textContent ?? "");
}

/** The label a select shows for its current value. */
export const selectedIn = (select: HTMLElement) =>
  select.closest(".ant-select")?.querySelector(".ant-select-content-has-value")?.textContent ?? "";

/** Starts a new article with a name and the unit it moves in. */
export async function startNewArticle(user: User, name: string, unit: string) {
  await user.click(addButton()!);
  await typeInto(user, NAME, name);
  await choose(user, field(UNIT), unit);
}

export const silenceConsoleErrors = () => vi.spyOn(console, "error").mockImplementation(() => {});
