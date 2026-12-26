/** EditableTable while a save is on its way: nothing typed into the row gets
 *  lost, and the cards on a phone stay where they are. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

const viewport = vi.hoisted(() => ({ mobile: false }));
vi.mock("@hooks/index", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hooks/index")>()),
  useIsMobile: () => viewport.mobile,
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

import EditableTable from "../EditableTable";
import type { EditableColumnConfig, TableRecord } from "../types";

type Row = TableRecord & { name: string };

const ROWS: Row[] = [
  { key: "1", id: "1", name: "Carrots" },
  { key: "2", id: "2", name: "Leeks" },
];
const COLUMNS: EditableColumnConfig<Row>[] = [
  { title: "Name", dataIndex: "name", inputType: "text", editable: true },
];

/** Renders the table and returns what answers its one save. */
function renderTable() {
  let answer = () => {};
  const update = vi.fn(
    (id: string, data: Record<string, unknown>) =>
      new Promise<{ data: Record<string, unknown> }>((resolve) => {
        answer = () => resolve({ data: { ...data, id } });
      }),
  );
  render(
    <EditableTable<Row>
      columns={COLUMNS}
      initialData={ROWS}
      permissions={{ canAdd: true, canEdit: true, canDelete: false }}
      showSearchBar
      apiFunctions={{ create: vi.fn(), update, delete: vi.fn() }}
      renderMobileCard={(record, onEdit) => (
        <button type="button" onClick={() => onEdit?.(record)}>
          {record.name}
        </button>
      )}
    />,
  );
  return { update, answerSave: () => act(async () => answer()) };
}

describe("EditableTable while saving", () => {
  beforeEach(() => {
    viewport.mobile = false;
  });

  it("takes no keys in the row but Tab, and still takes them in the search", async () => {
    const { update, answerSave } = renderTable();
    await userEvent.click(
      screen.getAllByRole("button", { name: "table.edit" })[0]!,
    );
    const input = await screen.findByDisplayValue("Carrots");
    // fireEvent returns false when the key's default action was prevented.
    expect(fireEvent.keyDown(input, { key: "x" })).toBe(true);

    await userEvent.click(screen.getByRole("button", { name: "table.save" }));
    await vi.waitFor(() => expect(update).toHaveBeenCalledOnce());

    expect(fireEvent.keyDown(input, { key: "x" })).toBe(false);
    expect(fireEvent.keyDown(input, { key: "Tab" })).toBe(true);
    expect(fireEvent.keyDown(screen.getByRole("searchbox"), { key: "x" })).toBe(true);

    await answerSave();
  });

  it("keeps the cards on a phone in place", async () => {
    viewport.mobile = true;
    const { update, answerSave } = renderTable();
    const otherCard = screen.getByRole("button", { name: "Leeks" });
    await userEvent.click(screen.getByRole("button", { name: "Carrots" }));
    const input = await screen.findByDisplayValue("Carrots");
    await userEvent.type(input, "!");

    await userEvent.click(screen.getByRole("button", { name: /save/ }));
    await vi.waitFor(() => expect(update).toHaveBeenCalledOnce());

    expect(otherCard).toBeInTheDocument();
    // The edit dialog is a portal; its keys are held as well.
    expect(fireEvent.keyDown(input, { key: "x" })).toBe(false);

    await answerSave();
  });
});
