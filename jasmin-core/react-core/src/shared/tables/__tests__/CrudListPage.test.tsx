import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CrudResource } from "../useCrudListPage";
import type {
  EditableColumnConfig,
  TableRecord,
} from "../BasicEditableTable/types";

// Capture the props CrudListPage hands to EditableTable (hoisted so the mock
// factory can reference it safely — see CLAUDE.md test conventions).
const captured = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));

vi.mock("../BasicEditableTable", () => ({
  default: (props: Record<string, unknown>) => {
    captured.props = props;
    return <div data-testid="editable-table" />;
  },
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  HideInactiveSwitch: ({
    value,
    onChange,
  }: {
    value: boolean;
    onChange: (v: boolean) => void;
  }) => (
    <button
      data-testid="hide-inactive"
      data-value={String(value)}
      onClick={() => onChange(!value)}
    />
  ),
  ExplainerText: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="explainer">{children}</div>
  ),
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// Imported after the mocks are declared (vi.mock is hoisted regardless).
import { CrudListPage } from "../CrudListPage";

type Row = TableRecord & { name?: string; is_active?: boolean };

const ROWS: Row[] = [
  { key: "1", id: "1", name: "Active", is_active: true },
  { key: "2", id: "2", name: "Inactive", is_active: false },
];

const resource: CrudResource<Row> = {
  useList: () => ({
    data: ROWS,
    isLoading: false,
    isFetching: false,
    isError: false,
  }),
  create: vi.fn().mockResolvedValue({}),
  update: vi.fn().mockResolvedValue({}),
  delete: vi.fn().mockResolvedValue({}),
  getListQueryKey: () => ["storages"] as const,
};

function renderPage(extra: Record<string, unknown> = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <CrudListPage<Row>
        titleKey="title"
        resource={resource}
        permissions={{ canAdd: true, canEdit: true, canDelete: true }}
        columns={[] as EditableColumnConfig<Row>[]}
        {...extra}
      />
    </QueryClientProvider>,
  );
}

function tableProps() {
  if (!captured.props) throw new Error("EditableTable never rendered");
  return captured.props;
}

describe("CrudListPage", () => {
  beforeEach(() => {
    captured.props = null;
  });

  it("hides inactive rows by default, shows all when the switch is toggled", () => {
    renderPage();
    expect((tableProps().initialData as Row[]).map((r) => r.name)).toEqual([
      "Active",
    ]);

    fireEvent.click(screen.getByTestId("hide-inactive"));
    expect((tableProps().initialData as Row[]).map((r) => r.name)).toEqual([
      "Active",
      "Inactive",
    ]);
  });

  it("tells the table that a row saved as inactive leaves the list while they are hidden", () => {
    renderPage();
    const leaves = () =>
      (tableProps().savedRowLeavesList as (row: Row) => boolean)(ROWS[1]!);
    expect(leaves()).toBe(true);

    fireEvent.click(screen.getByTestId("hide-inactive"));
    expect(leaves()).toBe(false);
  });

  it("owns the data: apiFunctions expose CRUD but NO list (no double fetch)", () => {
    renderPage();
    const api = tableProps().apiFunctions as Record<string, unknown>;
    expect(typeof api.create).toBe("function");
    expect(typeof api.update).toBe("function");
    expect(typeof api.delete).toBe("function");
    expect(api.list).toBeUndefined();
  });

  it("carries a saved row into the list, so the filter and an export see it", async () => {
    const cachedList: CrudResource<Row> = {
      ...resource,
      useList: () =>
        useQuery({
          queryKey: ["storages", "scoped"],
          queryFn: () => Promise.resolve(ROWS),
          staleTime: Infinity,
        }),
      getListQueryKey: (params?: string) =>
        params ? ["storages", params] : ["storages"],
    };
    renderPage({ resource: cachedList, listParams: "scoped" });
    const names = () => (tableProps().initialData as Row[]).map((r) => r.name);
    const save = (row: Row, action: "create" | "update") =>
      act(() =>
        (tableProps().onSaveSuccess as (saved: Row, action: string) => void)(
          row,
          action,
        ),
      );
    await waitFor(() => expect(names()).toEqual(["Active"]));

    save({ key: "3", id: "3", name: "New", is_active: true }, "create");
    await waitFor(() => expect(names()).toEqual(["New", "Active"]));

    save({ key: "1", id: "1", name: "Retired", is_active: false }, "update");
    await waitFor(() => expect(names()).toEqual(["New"]));

    fireEvent.click(screen.getByTestId("hide-inactive"));
    expect(names()).toEqual(["New", "Retired", "Inactive"]);
  });

  it.each([
    { state: "loaded", isError: false, isFetching: false, loadError: false },
    { state: "failed", isError: true, isFetching: false, loadError: true },
    { state: "failed, loading again", isError: true, isFetching: true, loadError: false },
  ])("tells the table whether the load failed: $state", ({ isError, isFetching, loadError }) => {
    renderPage({
      resource: {
        ...resource,
        useList: () => ({ data: undefined, isLoading: false, isFetching, isError }),
      },
    });

    expect(tableProps().loadError).toBe(loadError);
  });

  it("loads the list again when the table asks for a retry", async () => {
    const request = vi
      .fn<() => Promise<Row[]>>()
      .mockRejectedValueOnce(new Error("Network Error"))
      .mockResolvedValue(ROWS);
    const failingList: CrudResource<Row> = {
      ...resource,
      useList: () => useQuery({ queryKey: ["storages"], queryFn: request }),
    };
    renderPage({ resource: failingList });
    await waitFor(() => expect(tableProps().loadError).toBe(true));

    act(() => (tableProps().onRetry as () => void)());

    await waitFor(() =>
      expect((tableProps().initialData as Row[]).map((r) => r.name)).toEqual([
        "Active",
      ]),
    );
    expect(tableProps().loadError).toBe(false);
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("customEdit stamps the new-row defaults on the key === -1 draft only", () => {
    renderPage();
    const customEdit = tableProps().customEdit as (
      record: Row,
      form: { setFieldsValue: (v: Record<string, unknown>) => void },
    ) => Row;

    const setFieldsValue = vi.fn();
    const created = customEdit({ key: -1 } as Row, { setFieldsValue });
    expect(setFieldsValue).toHaveBeenCalledWith({ is_active: true });
    expect(created.is_active).toBe(true);

    const existing: Row = { key: "1", id: "1", is_active: false };
    expect(customEdit(existing, { setFieldsValue })).toBe(existing);
  });

  it("puts the toolbar under the title, outside the title row", () => {
    renderPage({
      headerActions: <span>Export</span>,
      toolbar: <button>Sync</button>,
    });

    // The header actions share the title's row; the toolbar sits below it.
    const title = screen.getByRole("heading", { level: 1, name: "title" });
    const titleRow = title.closest(".page-header");
    expect(titleRow).toHaveTextContent("Export");
    const sync = screen.getByRole("button", { name: "Sync" });
    expect(titleRow).not.toContainElement(sync);
    expect(
      title.compareDocumentPosition(sync) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("withHideInactive=false renders no switch and applies no filter", () => {
    renderPage({ withHideInactive: false });
    expect(screen.queryByTestId("hide-inactive")).toBeNull();
    expect((tableProps().initialData as Row[]).map((r) => r.name)).toEqual([
      "Active",
      "Inactive",
    ]);
  });
});
