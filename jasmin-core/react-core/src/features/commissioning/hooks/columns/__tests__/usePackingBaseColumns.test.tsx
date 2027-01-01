/**
 * usePackingBaseColumns: the packing lists' leading columns — the article
 * (locked once saved), its unit and size (each with a backup article's on a
 * grey line of its own), a read-only note column for the end, and the unit/size
 * labels the PDF reads. The generated share-articles client is the boundary.
 */
import { render, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ShareArticle } from "@shared/api/generated/models";
import type { EditableColumnConfig, SelectOption, TableRecord } from "@shared/tables/BasicEditableTable/types";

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

const settings = vi.hoisted(() => ({ showSizeColumn: true }));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "show_size_column" ? settings.showSizeColumn : defaultValue,
  });
  return { useTenant: () => tenant };
});

// One array, as TanStack keeps the same data between renders.
const articlesApi = vi.hoisted(() => ({ data: [] as ShareArticle[], params: [] as unknown[] }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningShareArticlesList: (params: unknown) => {
    articlesApi.params.push(params);
    return { data: articlesApi.data, isLoading: false, error: null, refetch: () => {} };
  },
}));

import { usePackingBaseColumns, withBackupSublines } from "../usePackingBaseColumns";

// ── Fixtures ────────────────────────────────────────────────────────────────

const carrots = { id: "sa-carrots", name: "Karotten" } as ShareArticle;
const leeks = { id: "sa-leeks", name: "Lauch" } as ShareArticle;

const savedRow = (fields: Record<string, unknown> = {}): TableRecord => ({
  key: "pl-1",
  id: "pl-1",
  share_article: "sa-carrots",
  share_article_name: "Karotten",
  unit: "KG",
  size: "M",
  note: "",
  ...fields,
});

const withBackup = savedRow({
  backups: [{ share_article_name: "Lauch", unit: "BUNCH", size: "L" }],
});

// ── Helpers ─────────────────────────────────────────────────────────────────

const columnsFor = (options?: Parameters<typeof usePackingBaseColumns>[0]) =>
  renderHook(() => usePackingBaseColumns(options)).result.current;

const column = (columns: EditableColumnConfig<TableRecord>[], dataIndex: string) => {
  const found = columns.find((c) => c.dataIndex === dataIndex);
  if (!found) throw new Error(`No column ${dataIndex}`);
  return found;
};

/** A cell as its lines: [main] or [main, a grey line per backup]. */
function cellLines(col: EditableColumnConfig<TableRecord>, record: TableRecord): string[] {
  const { container } = render(<>{col.render?.(record[col.dataIndex as string], record, 0) as ReactNode}</>);
  const sublines = Array.from(container.querySelectorAll(".text-subline"));
  if (sublines.length === 0) return [container.textContent ?? ""];
  return [sublines[0]!.previousElementSibling, ...sublines].map((line) => line?.textContent ?? "");
}

const isLocked = (col: EditableColumnConfig<TableRecord>, record: TableRecord) =>
  typeof col.disabled === "function" ? col.disabled(record) : Boolean(col.disabled);

beforeEach(() => {
  settings.showSizeColumn = true;
  articlesApi.data = [carrots, leeks];
  articlesApi.params = [];
});

// ── withBackupSublines ──────────────────────────────────────────────────────

describe("withBackupSublines", () => {
  it("returns the main content alone without a backup", () => {
    expect(withBackupSublines("Karotten", [])).toBe("Karotten");
  });

  it("returns an empty string for neither", () => {
    expect(withBackupSublines(null, [])).toBe("");
  });

  it("keeps a line for an empty amount, so the backup stays level across the cells", () => {
    const { container } = render(<>{withBackupSublines("", ["0,20", ""])}</>);

    expect(Array.from(container.children, (line) => line.textContent)).toEqual(["\u00a0", "0,20", "\u00a0"]);
  });
});

// ── The columns ─────────────────────────────────────────────────────────────

describe("usePackingBaseColumns columns", () => {
  it("leads with the article, unit and size columns, without an amount", () => {
    const { baseColumns } = columnsFor();

    expect(baseColumns.map((c) => c.dataIndex)).toEqual(["share_article_name", "unit", "size"]);
  });

  it("offers the active harvest articles by default and the caller's filter otherwise", () => {
    const { baseColumns } = columnsFor();
    expect(articlesApi.params[0]).toEqual({ is_harvest_share_article: true, is_active: true });
    expect((column(baseColumns, "share_article_name").options as SelectOption[]).map((o) => o.label)).toEqual(["Karotten", "Lauch"]);

    articlesApi.params = [];
    columnsFor({ shareArticleFilters: { is_extra: true } });
    expect(articlesApi.params[0]).toEqual({ is_extra: true });
  });

  it("lets the article, unit and size be chosen on a new row only", () => {
    const { baseColumns } = columnsFor();
    const newRow = { key: -1 } as TableRecord;

    for (const col of baseColumns) {
      expect(isLocked(col, newRow)).toBe(false);
      expect(isLocked(col, savedRow())).toBe(true);
    }
  });

  it("hides the size column on a farm without sizes", () => {
    settings.showSizeColumn = false;
    const { baseColumns } = columnsFor();

    expect(column(baseColumns, "size").hidden).toBe(true);
    expect(column(baseColumns, "unit").hidden).toBeUndefined();
  });

  it("hands back the same columns on every render while the articles stay the same", () => {
    const { result, rerender } = renderHook(() => usePackingBaseColumns());
    const first = result.current.baseColumns;

    rerender();

    expect(result.current.baseColumns).toBe(first);
  });

  it("ends with a read-only note column", () => {
    const { noteColumn } = columnsFor();

    expect(noteColumn).toMatchObject({ dataIndex: "note", inputType: "text", disabled: true });
  });
});

// ── Cells ───────────────────────────────────────────────────────────────────

describe("usePackingBaseColumns cells", () => {
  it("shows the article, unit and size of a row without a backup on one line", () => {
    const { baseColumns } = columnsFor();
    const row = savedRow({ size: "S" });

    expect(cellLines(column(baseColumns, "share_article_name"), row)).toEqual(["Karotten"]);
    expect(cellLines(column(baseColumns, "unit"), row)).toEqual(["commissioning.units.kg"]);
    expect(cellLines(column(baseColumns, "size"), row)).toEqual(["commissioning.small"]);
  });

  it("puts the backup's article, unit and size on a second line", () => {
    const { baseColumns } = columnsFor();

    expect(cellLines(column(baseColumns, "share_article_name"), withBackup)).toEqual([
      "Karotten",
      "commissioning.backup: Lauch",
    ]);
    expect(cellLines(column(baseColumns, "unit"), withBackup)).toEqual([
      "commissioning.units.kg",
      "commissioning.units.bunch",
    ]);
    expect(cellLines(column(baseColumns, "size"), withBackup)).toEqual(["commissioning.medium", "commissioning.large"]);
  });

  it("gives each of several backups a line, an empty one where it has no unit or size", () => {
    const { baseColumns } = columnsFor();
    const row = savedRow({
      backups: [
        { share_article_name: "Lauch", unit: "", size: "" },
        { share_article_name: "Mangold", unit: "KG", size: "S" },
      ],
    });

    expect(cellLines(column(baseColumns, "share_article_name"), row)).toEqual([
      "Karotten",
      "commissioning.backup: Lauch",
      "commissioning.backup: Mangold",
    ]);
    expect(cellLines(column(baseColumns, "unit"), row)).toEqual([
      "commissioning.units.kg",
      "\u00a0",
      "commissioning.units.kg",
    ]);
    expect(cellLines(column(baseColumns, "size"), row)).toEqual([
      "commissioning.medium",
      "\u00a0",
      "commissioning.small",
    ]);
  });

  it("falls back to the cell value for an article without a name", () => {
    const { baseColumns } = columnsFor();
    const col = column(baseColumns, "share_article_name");
    const row = savedRow({ share_article_name: undefined });

    const { container } = render(<>{col.render?.("sa-carrots", row, 0) as ReactNode}</>);
    expect(container.textContent).toBe("sa-carrots");
  });
});

// ── Labels for the printed lists ────────────────────────────────────────────

describe("usePackingBaseColumns labels", () => {
  it("adds the unit and size labels to each row, empty where a row has none", () => {
    const { withUnitSizeLabels } = columnsFor();
    const rows = [savedRow({ size: "L" }), savedRow({ key: "pl-2", id: "pl-2", unit: null, size: "" })];

    expect(withUnitSizeLabels(rows).map((r) => [r.key, r.unit_label, r.size_label])).toEqual([
      ["pl-1", "commissioning.units.kg", "commissioning.large"],
      ["pl-2", "", ""],
    ]);
    expect(rows[0]).not.toHaveProperty("unit_label");
  });

  it("adds them to a row's backups too", () => {
    const { withUnitSizeLabels } = columnsFor();

    expect(withUnitSizeLabels([withBackup, savedRow()]).map((row) => row.backups)).toEqual([
      [
        {
          share_article_name: "Lauch",
          unit: "BUNCH",
          size: "L",
          unit_label: "commissioning.units.bunch",
          size_label: "commissioning.large",
        },
      ],
      [],
    ]);
  });
});

// ``useRoles`` is real; a user without roles gets no edit arrows.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: [] } }),
}));
