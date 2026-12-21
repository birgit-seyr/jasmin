/**
 * Ways to read and drive the packing list of boxes as the office does: its
 * selects, their dropdowns and stepping arrows, its table and phone cards, and
 * requests answered when a test says so.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

export function rowOf(text: string): HTMLElement {
  const row = screen.getByText(text).closest("tr");
  if (!row) throw new Error(`No table row shows ${text}`);
  return row;
}

export const bodyRows = () =>
  document.querySelectorAll<HTMLElement>(".ant-table-tbody > tr.ant-table-row");

const textsOf = (cells: Iterable<Element>) =>
  Array.from(cells, (cell) => cell.textContent ?? "");

/** The header rows of the table, top to bottom. */
export const headerRows = () =>
  Array.from(document.querySelectorAll(".ant-table-thead > tr"), (row) =>
    textsOf(row.querySelectorAll("th")),
  );

/** Every cell of the article's row, left to right. */
export const cellsOf = (text: string) => textsOf(rowOf(text).querySelectorAll("td"));

/** The box-count row below the articles. */
export const countRow = () => textsOf(document.querySelectorAll(".ant-table-summary td"));

/** The phone card that shows ``text``. */
export function cardOf(text: string): HTMLElement {
  const card = screen.getByText(text).closest<HTMLElement>(".mobile-card-item");
  if (!card) throw new Error(`No card shows ${text}`);
  return card;
}

/** What a phone card lists: each kind of box with its figure and unit. */
export const figuresOn = (card: HTMLElement) =>
  Array.from(card.querySelectorAll(".text-muted-xs"), (label) => [
    label.textContent ?? "",
    Array.from(label.nextElementSibling?.children ?? [], (part) => part.textContent ?? "").join(
      " ",
    ),
  ]);

export const isBusy = (container: HTMLElement = document.body) =>
  container.querySelector('[aria-busy="true"]') !== null;
export const tableIsBusy = () => {
  const table = document.querySelector<HTMLElement>(".ant-table-wrapper");
  return table !== null && isBusy(table);
};

export function selectNamed(name: string): HTMLElement {
  const select = screen.getByRole("combobox", { name }).closest<HTMLElement>(".ant-select");
  if (!select) throw new Error(`No select named ${name}`);
  return select;
}

/** The label a select shows for its current value. */
export const shownIn = (select: HTMLElement) =>
  select.querySelector(".ant-select-content-has-value")?.textContent ?? "";

export function openDropdown(): HTMLElement {
  const open = Array.from(
    document.querySelectorAll<HTMLElement>(".ant-select-dropdown"),
  ).filter((dropdown) => !dropdown.classList.contains("ant-select-dropdown-hidden"));
  const dropdown = open[open.length - 1];
  if (!dropdown) throw new Error("No select dropdown is open");
  return dropdown;
}

export async function optionsOf(select: HTMLElement): Promise<string[]> {
  await userEvent.click(within(select).getByRole("combobox"));
  return Array.from(
    openDropdown().querySelectorAll(".ant-select-item-option-content"),
    (option) => option.textContent ?? "",
  );
}

export async function choose(select: HTMLElement, option: string) {
  await userEvent.click(within(select).getByRole("combobox"));
  await userEvent.click(within(openDropdown()).getByText(option));
}

/** The previous / next arrow beside a stepped selector. */
export function arrow(name: string, direction: "common.previous" | "common.next") {
  const stepper = screen.getByRole("combobox", { name }).closest<HTMLElement>(".ant-space");
  if (!stepper) throw new Error(`No stepper around ${name}`);
  return within(stepper).getByRole("button", { name: direction });
}

/** A request that answers or fails only when the test says so. */
export function pending<T>() {
  let answer!: (value: T) => void;
  let fail!: (error: Error) => void;
  const promise = new Promise<T>((resolve, reject) => {
    answer = resolve;
    fail = reject;
  });
  return { promise, answer, fail };
}
