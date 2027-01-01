import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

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
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

import EditableModal from "../EditableModal";
import type { EditableColumnConfig, TableRecord } from "../types";

type Row = TableRecord & Record<string, unknown>;

const RECORD: Row = { key: "1", id: "1", name: "Carrots" };

function renderModal(columns: EditableColumnConfig<Row>[]) {
  render(
    <EditableModal<Row>
      open
      record={RECORD}
      columns={columns}
      onCancel={vi.fn()}
      onSave={vi.fn()}
      loading={false}
    />,
  );
  return screen.getByRole("dialog");
}

// The dialog's headings and field labels, top to bottom.
const outline = (dialog: HTMLElement) =>
  Array.from(
    dialog.querySelectorAll(
      ".editable-modal-section-header, .ant-form-item-label label",
    ),
  ).map((element) => element.textContent);

describe("EditableModal sections", () => {
  it("sets a group's heading above the field that starts it", () => {
    const dialog = renderModal([
      { title: "Name", dataIndex: "name", inputType: "text" },
      {
        title: "Kg per PU",
        dataIndex: "kg",
        inputType: "decimal2",
        modalSection: "Harvest",
      },
      { title: "Pieces per PU", dataIndex: "pieces", inputType: "integer" },
    ]);

    expect(outline(dialog)).toEqual([
      "Name",
      "Harvest",
      "Kg per PU",
      "Pieces per PU",
    ]);
  });

  it("moves the heading to the group's next field when the first is left out", () => {
    const dialog = renderModal([
      { title: "Name", dataIndex: "name", inputType: "text" },
      {
        title: "Station",
        dataIndex: "station",
        inputType: "integer",
        hideInModal: true,
        modalSection: "Packing",
      },
      { title: "Buffer", dataIndex: "buffer", inputType: "integer" },
    ]);

    expect(outline(dialog)).toEqual(["Name", "Packing", "Buffer"]);
  });

  it("drops the heading of a group the dialog shows nothing of", () => {
    const dialog = renderModal([
      { title: "Name", dataIndex: "name", inputType: "text" },
      {
        title: "Station",
        dataIndex: "station",
        inputType: "integer",
        hideInModal: true,
        modalSection: "Packing",
      },
      {
        title: "Kg per PU",
        dataIndex: "kg",
        inputType: "decimal2",
        modalSection: "Harvest",
      },
    ]);

    expect(outline(dialog)).toEqual(["Name", "Harvest", "Kg per PU"]);
  });
});

describe("EditableModal required fields", () => {
  it("says in the user's language that a field is required", async () => {
    const dialog = renderModal([
      { title: "Note", dataIndex: "note", inputType: "text", required: true },
    ]);

    fireEvent.keyDown(screen.getByLabelText("Note"), { key: "Enter" });

    expect(await within(dialog).findByText("common.required")).toBeVisible();
  });
});

describe("EditableModal number fields", () => {
  const onFieldChange = vi.fn();
  const price: EditableColumnConfig<Row> = {
    title: "Price",
    dataIndex: "price",
    inputType: "decimal2",
    onFieldChange,
  };

  it("reads a number pasted with its grouping", async () => {
    onFieldChange.mockReset();
    renderModal([price]);
    const input = screen.getByLabelText("Price");

    await userEvent.click(input);
    await userEvent.paste("1.234,56");

    expect(onFieldChange.mock.lastCall![0]).toBe("1234.56");
    expect((input as HTMLInputElement).value).toMatch(/^1234[.,]56$/);
  });

  it("keeps a decimal mark typed with either key", async () => {
    renderModal([price]);
    const input = screen.getByLabelText("Price");

    await userEvent.type(input, "6,5");

    expect((input as HTMLInputElement).value).toMatch(/^6[.,]5$/);
  });

  it.each([
    ["decimal2", { metaKey: true }],
    ["decimal2", { ctrlKey: true }],
    ["integer", { metaKey: true }],
    ["kw", { metaKey: true }],
  ] as const)("lets paste, copy and select-all through in %s", (inputType, held) => {
    renderModal([{ ...price, inputType }]);
    const input = screen.getByLabelText("Price");

    // ``fireEvent`` answers false once a handler prevented the key.
    for (const key of ["a", "c", "v", "x"]) {
      expect(fireEvent.keyDown(input, { key, ...held })).toBe(true);
    }
    expect(fireEvent.keyDown(input, { key: "v" })).toBe(false);
  });
});

describe("EditableModal cursor", () => {
  const columns: EditableColumnConfig<Row>[] = [
    { title: "Name", dataIndex: "name", inputType: "text" },
    { title: "Note", dataIndex: "note", inputType: "text" },
  ];

  it("starts in the first field", async () => {
    renderModal(columns);

    await waitFor(() => expect(screen.getByLabelText("Name")).toHaveFocus());
  });

  it("stays in a field the user has already gone to", async () => {
    renderModal(columns);
    screen.getByLabelText("Note").focus();

    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(screen.getByLabelText("Note")).toHaveFocus();
  });
});
