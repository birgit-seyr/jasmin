/**
 * The small shared column hooks: the seller select, the tenant-gated organic
 * status, the share-article prices button, the number and the variety. Each
 * is read as EditableTable reads it — its config, and the cells its render
 * draws for realistic rows with and without the optional fields.
 */
import { render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Reseller } from "@shared/api/generated/models";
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

const tenantState = vi.hoisted(() => ({ organicControlNumber: null as string | null }));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const certified = makeUseTenantMock({ tenant: { organic_control_number: "DE-ÖKO-006" } });
  const uncertified = makeUseTenantMock({ tenant: { organic_control_number: null } });
  const blank = makeUseTenantMock({ tenant: { organic_control_number: "   " } });
  return {
    useTenant: () => {
      if (tenantState.organicControlNumber === null) return uncertified;
      return tenantState.organicControlNumber.trim() ? certified : blank;
    },
  };
});

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
const auth = vi.hoisted(() => ({ roles: ["office"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

// The supplier's dialog the arrow opens, as a stub naming the supplier.
vi.mock("../../../modals/SellerEditModal", () => ({
  default: ({ sellerId }: { sellerId: string }) => <div role="dialog">{sellerId}</div>,
}));

// The resellers the generated client answers with; one array, as TanStack
// keeps the same data between renders.
const resellersApi = vi.hoisted(() => ({
  data: [] as Reseller[],
  params: [] as unknown[],
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningResellersList: (params: unknown) => {
    resellersApi.params.push(params);
    return { data: resellersApi.data, isLoading: false, error: null, refetch: () => {} };
  },
}));

import { useNumberColumn } from "../useNumberColumn";
import { useOrganicStatusColumn } from "../useOrganicStatusColumn";
import { useSellerColumn } from "../useSellerColumn";
import { useShareArticlePriceColumn } from "../useShareArticlePriceColumn";
import { useVarietyColumn } from "../useVarietyColumn";

const row = (fields: Record<string, unknown> = {}): TableRecord => ({ key: "r1", id: "r1", ...fields });

const renderCell = (column: EditableColumnConfig<TableRecord>, value: unknown, record: TableRecord) =>
  render(<>{column.render?.(value, record, 0) as ReactNode}</>);

beforeEach(() => {
  auth.roles = ["office"];
  tenantState.organicControlNumber = null;
  resellersApi.params = [];
  resellersApi.data = [
    { id: "rs-hof", company_name: "Hof Sonnenschein", name_for_member_pages: "Sonnenschein" } as Reseller,
    { id: "rs-anna", company_name: null, name_for_member_pages: null, first_name: "Anna", last_name: "Berger" } as Reseller,
    { id: "rs-markt", company_name: "", name_for_member_pages: "Markthalle" } as Reseller,
  ];
});

// ── useSellerColumn ─────────────────────────────────────────────────────────

describe("useSellerColumn", () => {
  it("asks for the active sellers only", () => {
    renderHook(() => useSellerColumn());

    expect(resellersApi.params[0]).toEqual({ is_active_seller: true, is_seller: true });
  });

  it("is an optional select writing the seller id and showing its name", () => {
    const { result } = renderHook(() => useSellerColumn());

    expect(result.current).toMatchObject({
      dataIndex: "seller_name",
      key: "seller_name",
      inputType: "select",
      required: false,
      width: "16em",
      foreignKey: { valueField: "seller", displayField: "seller_name" },
    });
    render(<>{result.current.title}</>);
    expect(screen.getByText("commissioning.seller")).toBeInTheDocument();
  });

  it("offers each seller by company name, else member-page name, else contact name", () => {
    const { result } = renderHook(() => useSellerColumn());

    expect((result.current.options as SelectOption[]).map((o) => [o.value, o.label])).toEqual([
      ["rs-hof", "Hof Sonnenschein"],
      ["rs-anna", "Anna Berger"],
      ["rs-markt", "Markthalle"],
    ]);
  });

  it("offers nothing while the sellers are loading", () => {
    resellersApi.data = undefined as unknown as Reseller[];
    const { result } = renderHook(() => useSellerColumn());

    expect(result.current.options).toEqual([]);
  });

  it("takes another title and lets overrides win", () => {
    const { result } = renderHook(() =>
      useSellerColumn({ titleKey: "commissioning.supplier", overrides: { width: "10em", sortable: true } }),
    );

    expect(result.current).toMatchObject({ width: "10em", sortable: true, dataIndex: "seller_name" });
    render(<>{result.current.title}</>);
    expect(screen.getByText("commissioning.supplier")).toBeInTheDocument();
  });

  it("hands back the same column on every render while the sellers stay the same", () => {
    const { result, rerender } = renderHook(() => useSellerColumn());
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });

  const cell = (fields: Record<string, unknown>) => {
    const { result } = renderHook(() => useSellerColumn());
    render(<>{result.current.render?.(fields.seller_name, row(fields), 0)}</>);
  };

  it("shows the office an arrow after the name that opens the supplier's dialog", async () => {
    cell({ seller: "rs-hof", seller_name: "Hof Sonnenschein" });

    expect(screen.getByText("Hof Sonnenschein")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "commissioning.edit_seller" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("rs-hof");
  });

  it("shows no arrow where no supplier is chosen", () => {
    cell({ seller: null, seller_name: null });

    expect(screen.queryByRole("button", { name: "commissioning.edit_seller" })).not.toBeInTheDocument();
  });

  it("shows no arrow to anyone but the office", () => {
    auth.roles = ["gardener"];
    cell({ seller: "rs-hof", seller_name: "Hof Sonnenschein" });

    expect(screen.getByText("Hof Sonnenschein")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "commissioning.edit_seller" })).not.toBeInTheDocument();
  });
});

// ── useOrganicStatusColumn ──────────────────────────────────────────────────

describe("useOrganicStatusColumn", () => {
  it.each([
    ["without a control number", null],
    ["with a blank control number", "   "],
  ])("has no column for a tenant %s", (_case, controlNumber) => {
    tenantState.organicControlNumber = controlNumber;

    const { result } = renderHook(() => useOrganicStatusColumn());

    expect(result.current).toEqual([]);
  });

  it("is an optional select of the three statuses for a certified tenant", () => {
    tenantState.organicControlNumber = "DE-ÖKO-006";

    const { result } = renderHook(() => useOrganicStatusColumn());

    expect(result.current).toHaveLength(1);
    const [column] = result.current;
    expect(column).toMatchObject({
      dataIndex: "organic_status",
      key: "organic_status",
      inputType: "select",
      required: false,
      sortable: true,
    });
    expect(column!.options).toEqual([
      { value: "conventional", label: "commissioning.organic.conventional" },
      { value: "in_conversion", label: "commissioning.organic.in_conversion" },
      { value: "organic", label: "commissioning.organic.organic" },
    ]);
  });

  it.each([
    ["organic", "commissioning.organic.organic"],
    ["in_conversion", "commissioning.organic.in_conversion"],
    ["conventional", "commissioning.organic.conventional"],
    ["biodynamic", "biodynamic"],
    ["", "-"],
    [null, "-"],
    [undefined, "-"],
  ])("shows the status %s as %s", (value, shown) => {
    tenantState.organicControlNumber = "DE-ÖKO-006";
    const { result } = renderHook(() => useOrganicStatusColumn());

    renderCell(result.current[0]!, value, row({ organic_status: value }));

    expect(screen.getByText(shown)).toBeInTheDocument();
  });

  it("drops the column when the tenant loses its certification", () => {
    tenantState.organicControlNumber = "DE-ÖKO-006";
    const { result, rerender } = renderHook(() => useOrganicStatusColumn());
    expect(result.current).toHaveLength(1);

    tenantState.organicControlNumber = null;
    rerender();

    expect(result.current).toEqual([]);
  });
});

// ── useShareArticlePriceColumn ──────────────────────────────────────────────

describe("useShareArticlePriceColumn", () => {
  it("is a read-only, fixed action column without a title", () => {
    const { result } = renderHook(() => useShareArticlePriceColumn(vi.fn()));

    expect(result.current).toMatchObject({
      title: "",
      dataIndex: "actions",
      key: "actions",
      fixed: true,
      readOnly: true,
      disabled: true,
      align: "center",
    });
  });

  it("opens the prices of a saved article", async () => {
    const openPrices = vi.fn();
    const { result } = renderHook(() => useShareArticlePriceColumn(openPrices));
    const article = row({ key: "sa-carrots", id: "sa-carrots", name: "Karotten" });

    renderCell(result.current as EditableColumnConfig<TableRecord>, undefined, article);
    const button = screen.getByRole("button", { name: "commissioning.prices" });
    expect(button).toHaveAttribute("title", "commissioning.manage_prices");
    await userEvent.click(button);

    expect(openPrices).toHaveBeenCalledTimes(1);
    expect(openPrices).toHaveBeenCalledWith(article);
  });

  it.each([
    ["a new row", { key: -1, id: undefined }],
    ["a row without an id", { key: "tmp", id: "" }],
  ])("keeps the button disabled for %s", async (_case, fields) => {
    const openPrices = vi.fn();
    const { result } = renderHook(() => useShareArticlePriceColumn(openPrices));

    renderCell(result.current as EditableColumnConfig<TableRecord>, undefined, { ...fields } as TableRecord);
    const button = screen.getByRole("button", { name: "commissioning.prices" });
    expect(button).toBeDisabled();
    await userEvent.click(button);

    expect(openPrices).not.toHaveBeenCalled();
  });

  it("keeps the column while the handler stays the same", () => {
    const openPrices = vi.fn();
    const { result, rerender } = renderHook(() => useShareArticlePriceColumn(openPrices));
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});

// ── useNumberColumn ─────────────────────────────────────────────────────────

describe("useNumberColumn", () => {
  it("is an article number by default: a whole number at the left that sorts and scrolls with the row", () => {
    const { result } = renderHook(() => useNumberColumn());

    expect(result.current).toMatchObject({
      title: "commissioning.article_number",
      dataIndex: "number",
      key: "number",
      inputType: "positive_integer",
      required: false,
      width: "6em",
      align: "left",
      sortable: true,
    });
    expect(result.current).not.toHaveProperty("readOnly");
    expect(result.current).not.toHaveProperty("fixed");
  });

  it("stays in view on a list that scrolls sideways", () => {
    const { result } = renderHook(() => useNumberColumn({ fixed: true }));

    expect(result.current).toMatchObject({ fixed: true });
  });

  it("takes an article number that may hold letters", () => {
    const { result } = renderHook(() => useNumberColumn({ dataIndex: "article_number", inputType: "text" }));

    expect(result.current).toMatchObject({ dataIndex: "article_number", key: "article_number", inputType: "text" });
  });

  it("names a required '#' or a read-only PLU", () => {
    const { result: record } = renderHook(() => useNumberColumn({ title: "#", required: true }));
    const { result: plu } = renderHook(() =>
      useNumberColumn({ title: "PLU", dataIndex: "plu_number", readOnly: true }),
    );

    expect(record.current).toMatchObject({ title: "#", dataIndex: "number", required: true });
    expect(plu.current).toMatchObject({ title: "PLU", key: "plu_number", readOnly: true, inputType: "positive_integer" });
  });

  it("keeps the column across renders with equal options", () => {
    const { result, rerender } = renderHook(() => useNumberColumn({ title: "#", required: true }));
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});

// ── useVarietyColumn ────────────────────────────────────────────────────────

describe("useVarietyColumn", () => {
  it("is an optional free-text variety at the left", () => {
    const { result } = renderHook(() => useVarietyColumn());

    expect(result.current).toMatchObject({
      title: "commissioning.sort",
      dataIndex: "sort",
      key: "sort",
      inputType: "text",
      required: false,
      width: "10em",
      align: "left",
    });
    expect(result.current).not.toHaveProperty("disabled");
    expect(result.current).not.toHaveProperty("readOnly");
  });

  it("locks the rows the caller names, or the whole column", () => {
    const isOrdered = (record: TableRecord) => record.amount_ordered === 1;
    const { result: locked } = renderHook(() => useVarietyColumn({ disabled: isOrdered }));
    const { result: readOnly } = renderHook(() => useVarietyColumn({ readOnly: true }));

    expect(locked.current.disabled).toBe(isOrdered);
    expect(readOnly.current.readOnly).toBe(true);
  });

  it("keeps the column across renders with equal options", () => {
    const { result, rerender } = renderHook(() => useVarietyColumn({ readOnly: true }));
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});
