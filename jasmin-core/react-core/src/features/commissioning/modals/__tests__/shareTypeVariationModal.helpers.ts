/** How the share sizes dialog's tests find, fill in and save its rows. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const table = () => {
  const element = document.querySelector<HTMLElement>(".ant-table-tbody");
  if (!element) throw new Error("No table is shown");
  return element;
};

/** The saved row of a variation, found by its capacity (unique per fixture). */
export function rowWithCapacity(capacity: number): HTMLElement {
  const row = within(table())
    .getAllByRole("row")
    .find((candidate) =>
      within(candidate).queryByText(String(capacity), { exact: true }),
    );
  if (!row) throw new Error(`No row has capacity ${capacity}`);
  return row;
}

export function editingRow(): HTMLElement {
  const row = screen.getByRole("button", { name: "table.save" }).closest("tr");
  if (!row) throw new Error("No row is being edited");
  return row;
}

function openCalendar(): HTMLElement {
  const open = Array.from(
    document.querySelectorAll<HTMLElement>(".ant-picker-dropdown"),
  ).filter(
    (dropdown) => !dropdown.classList.contains("ant-picker-dropdown-hidden"),
  );
  const calendar = open[open.length - 1];
  if (!calendar) throw new Error("No date picker is open");
  return calendar;
}

export async function pickDate(label: string, isoDate: string) {
  await userEvent.click(within(editingRow()).getByLabelText(label));
  const cell = openCalendar().querySelector<HTMLElement>(
    `td[title="${isoDate}"]`,
  );
  if (!cell) throw new Error(`No calendar cell for ${isoDate}`);
  await userEvent.click(cell);
}

export async function pick(select: string, title: string) {
  await userEvent.click(
    within(editingRow()).getByRole("combobox", { name: select }),
  );
  const option = await waitFor(() => {
    const match = Array.from(
      document.querySelectorAll<HTMLElement>(
        ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option",
      ),
    ).find((item) => item.getAttribute("title") === title);
    if (!match) throw new Error(`No ${title} is offered`);
    return match;
  });
  await userEvent.click(option);
}

export const pickSize = (size: string) =>
  pick("commissioning.size", `commissioning.${size}`);

export async function typeInto(label: string, text: string) {
  const input = within(editingRow()).getByLabelText(label);
  await userEvent.clear(input);
  await userEvent.type(input, text);
}

export async function startNewVariation() {
  await userEvent.click(
    screen.getByRole("button", { name: /table\.add_record/ }),
  );
}

export async function save() {
  await userEvent.click(screen.getByRole("button", { name: "table.save" }));
}

/** Waits until the variations are listed. */
export async function loaded() {
  await waitFor(() => rowWithCapacity(100));
}
