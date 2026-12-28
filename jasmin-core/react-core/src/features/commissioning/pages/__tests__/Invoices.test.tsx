/**
 * Tier-4 integration smoke for the resellers ``Invoices`` page.
 *
 * Three things this test owns:
 *   1. Mount + query wiring — ``useCommissioningOrdersOverviewList`` is
 *      called with the right ``year/reseller`` params, and the reseller
 *      dropdown lists every active reseller (this page also owns storno /
 *      PDF / re-send for already-invoiced ones).
 *   2. Bulk finalize wiring — same shape as DeliveryNotes but with
 *      ``model: "invoice"`` in the payload.
 *   3. Storno happy path — clicking the per-row Storno button opens
 *      the modal, the OK button is disabled until a reason is typed,
 *      and submitting hits the ``/api/commissioning/invoices/{id}/
 *      create_storno/`` endpoint with ``{ reason }``.
 *   4. Bulk send by email — only the selected orders with a finalized
 *      invoice are sent, and the enqueued job opens in the progress drawer.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";

// ── Mocks ───────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: unknown) => {
      if (typeof options === "string") return options;
      // A confirm prompt names how many documents it acts on.
      const count = (options as { count?: number } | undefined)?.count;
      return key.includes(".confirm_") && count !== undefined
        ? `${key} ${count}`
        : key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// vi.hoisted for any spy that ends up as a *direct property value*
// inside a vi.mock factory.
const { notifyMock, axiosServiceMock, loadTenantLanguageT } = vi.hoisted(() => ({
  notifyMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
  axiosServiceMock: vi.fn(),
  loadTenantLanguageT: vi.fn(),
}));

vi.mock("@hooks/configuration/useTenantLanguageT", () => {
  const farmT = (key: string) => key;
  return { useTenantLanguageT: () => farmT, loadTenantLanguageT };
});

vi.mock("@shared/utils", () => ({
  notify: notifyMock,
  getErrorMessage: (err: unknown, fallback?: string) => {
    const e = err as { response?: { data?: { message?: string } } };
    return e?.response?.data?.message ?? fallback ?? "Action failed";
  },
}));

vi.mock("@shared/services/api", () => ({
  axiosService: axiosServiceMock,
  default: vi.fn(),
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  // Real implementation — it's a pure React-state hook (no API/tenant deps),
  // and these tests exercise actual row-selection behaviour.
  const { useTableRowSelection } = await import(
    "@hooks/useTableRowSelection"
  );
  const tenant = makeUseTenantMock({
    tenant: { tenant_language: "fr" },
    logoUrl: "https://example.test/logo.png",
  });
  return {
    useTenant: () => tenant,
    useDateFormat: () => ({ formatDate: (iso?: string | null) => iso ?? "" }),
    useCurrency: () => ({
      currencySymbol: "€",
      formatCurrency: (amount: number) => `${amount.toFixed(2)} €`,
    }),
    useNumberFormat: () => ({ format: (n: number, d: number) => n.toFixed(d) }),
    useTableRowSelection,
    // No-op stub: the page uses the helper to gate list-query
    // invalidation, but in tests we don't care about cache refresh.
    useInvalidateAfterTableMutation: () => ({
      onSaveSuccess: () => {},
      onDeleteSuccess: () => {},
    }),
  };
});

// ── Generated API mocks ─────────────────────────────────────────────────────

const ordersOverviewHookMock = vi.fn();
const bulkFinalizeMock = vi.fn();
const bulkCreateDocsMock = vi.fn();
const bulkCreateSummaryMock = vi.fn();
const bulkDeleteDocsMock = vi.fn();
const bulkSendDocsMock = vi.fn();
const createStornoMutateAsyncMock = vi.fn();
const createStornoHookMock = vi.fn();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningOrdersOverviewList: (params: unknown, opts?: unknown) =>
    ordersOverviewHookMock(params, opts),
  useCommissioningInvoicesCreateStornoCreate: (options?: unknown) => {
    createStornoHookMock(options);
    return { mutateAsync: createStornoMutateAsyncMock, isPending: false };
  },
  commissioningBulkFinalizeDocumentsCreate: (...args: unknown[]) =>
    bulkFinalizeMock(...args),
  commissioningBulkCreateDocumentsFromOrdersCreate: (...args: unknown[]) =>
    bulkCreateDocsMock(...args),
  commissioningBulkCreateSummaryInvoiceFromOrdersCreate: (...args: unknown[]) =>
    bulkCreateSummaryMock(...args),
  commissioningBulkDeleteDocumentsCreate: (...args: unknown[]) =>
    bulkDeleteDocsMock(...args),
  commissioningBulkSendDocumentsViaEmailCreate: (...args: unknown[]) =>
    bulkSendDocsMock(...args),
  getCommissioningOrdersOverviewListQueryKey: (p?: unknown) => ["orders", p],
  getCommissioningInvoicesRetrieveQueryKey: (id: string) => ["invoice", id],
  getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [
    "delivery_note",
    id,
  ],
}));

// ── Sub-component stubs ─────────────────────────────────────────────────────

vi.mock("@features/commissioning/modals", () => ({
  InvoiceModal: ({ visible }: { visible: boolean }) =>
    visible ? <div data-testid="invoice-modal" /> : null,
}));

vi.mock("@features/commissioning/pdfs", () => ({
  InvoicePDFButton: ({
    invoiceId,
    buttonText = "commissioning.download_zugferd",
  }: {
    invoiceId: string;
    buttonText?: string;
  }) => <button data-invoice-id={invoiceId}>{buttonText}</button>,
}));

vi.mock("@shared/ui/JobProgressDrawer", () => ({
  JobProgressDrawer: ({ jobId }: { jobId: string | null }) =>
    jobId ? <div data-testid="job-drawer">{jobId}</div> : null,
}));

// The page deep-imports the PDF helper (Invoices.tsx imports
// ``generateAndUploadInvoicePDF`` from
// ``@features/commissioning/pdfs/forResellers/generateInvoicePDF``, not the
// barrel above), so the storno happy path would otherwise run the real
// generator and hit the unmocked ``commissioningInvoicesRetrieve``. Stub the
// deep path too.
vi.mock("@features/commissioning/pdfs/forResellers/generateInvoicePDF", () => ({
  generateAndUploadInvoicePDF: vi.fn().mockResolvedValue(undefined),
}));

vi.mock(
  "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF",
  () => ({
    generateAndUploadDeliveryNotePDF: vi.fn().mockResolvedValue(undefined),
  }),
);

// Read lazily (inside the component body), so a plain module-scope const is
// safe here — no vi.hoisted needed.
const resellerSelectorPropsMock = vi.fn();

vi.mock("@shared/selectors", () => ({
  YearSelector: () => <div data-testid="year-selector" />,
  ResellerSelector: (props: Record<string, unknown>) => {
    resellerSelectorPropsMock(props);
    return <div data-testid="reseller-selector" />;
  },
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  StatusTag: (
    await vi.importActual<typeof import("@shared/ui/StatusTag")>(
      "@shared/ui/StatusTag",
    )
  ).default,
  ExplainerText: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="explainer">{children}</div>
  ),
  ViewDetailsButton: () => <button>view-details</button>,
  ToolTipIcon: () => null,
  BulkActionButton: ({
    apiFunction,
    selectedIds,
    payload,
    buttonText,
    buttonProps,
    confirmMessage,
    disabled,
    onSuccess,
  }: {
    apiFunction?: (payload: Record<string, unknown>) => Promise<unknown>;
    selectedIds: (string | number)[];
    payload?: Record<string, unknown>;
    buttonText: string;
    buttonProps?: { danger?: boolean };
    confirmMessage?: string;
    disabled?: boolean;
    onSuccess?: (res: unknown, ids: (string | number)[]) => void;
  }) => (
    <button
      data-testid={`bulk-${String(buttonText)}`}
      data-confirm={confirmMessage}
      data-danger={buttonProps?.danger ? "true" : undefined}
      disabled={disabled}
      onClick={async () => {
        try {
          const res = await apiFunction!({
            ids: selectedIds,
            ...(payload ?? {}),
          });
          notifyMock.success("done");
          await onSuccess?.(res, selectedIds);
        } catch (err) {
          const e = err as { response?: { data?: { message?: string } } };
          notifyMock.error(e?.response?.data?.message ?? "Action failed");
        }
      }}
    >
      {buttonText}
    </button>
  ),
}));

// EditableTable stub: renders the FIRST row's actions column so the
// per-row Storno button (and any other row-level controls) are reachable
// from the test. Also exposes a "select-all" button for bulk wiring tests.
vi.mock("@shared/tables", async () => {
  // wrapApiFunctions is pure (type-only deps) — use the real one. So is the
  // selection hook, which drops the ticks a table has no row for.
  const { wrapApiFunctions } = await import(
    "@shared/tables/BasicEditableTable/wrapApiFunctions"
  );
  const { useRowSelectionState } = await import(
    "@shared/tables/BasicEditableTable/useRowSelectionState"
  );
  return {
    READ_ONLY_PERMISSION: {},
    wrapApiFunctions,
    EditableTable: ({
      columns,
      initialData,
      onSelectedRowsChange,
      selectedRowKeys,
    }: {
      columns?: Array<{
        key?: string;
        render?: (
          v: unknown,
          record: Record<string, unknown>,
        ) => React.ReactNode;
      }>;
      initialData?: Array<Record<string, unknown> & { key: string }>;
      onSelectedRowsChange?: (ids: React.Key[]) => void;
      selectedRowKeys?: React.Key[];
    }) => {
      const rows = initialData ?? [];
      const { selectedKeys, changeSelection } = useRowSelectionState({
        rows,
        selectedRowKeys,
        onSelectedRowsChange: onSelectedRowsChange ?? null,
      });
      const actionsCol = columns?.find((c) => c.key === "actions");
      const invoiceNumberCol = columns?.find((c) => c.key === "invoice_number");
      return (
        <div data-testid="editable-table">
          <button
            onClick={() =>
              changeSelection(
                rows.map((r) => r.key),
                rows,
              )
            }
          >
            select-all
          </button>
          <span data-testid="ticked">{selectedKeys.join(",")}</span>
          <span data-testid="row-count">{rows.length}</span>
          {/* Render the per-row actions cell so the Storno trigger button
              shows up in the DOM under a recognisable wrapper. */}
          {rows[0] && actionsCol?.render && (
            <div data-testid="row-actions">
              {actionsCol.render(undefined, rows[0])}
            </div>
          )}
          {rows[0] && invoiceNumberCol?.render && (
            <div data-testid="row-invoice-number">
              {invoiceNumberCol.render(rows[0].invoice_number, rows[0])}
            </div>
          )}
        </div>
      );
    },
  };
});

import { generateAndUploadDeliveryNotePDF } from "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF";
import { generateAndUploadInvoicePDF } from "@features/commissioning/pdfs/forResellers/generateInvoicePDF";
import Invoices from "../Invoices";

// ── Helpers ─────────────────────────────────────────────────────────────────

function makeRow(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    id: "ord-9",
    order_date: "2026-05-20",
    order_number: "BE-2026-001",
    order_is_finalized: true,
    reseller_name: "Acme Co",
    has_invoice: true,
    has_finalized_invoice: true,
    invoice_is_finalized: true,
    invoice_cancelled_by: null,
    invoice_id: "inv-42",
    invoice_date: "2026-05-21",
    invoice_number: "RE-2026-001",
    invoice_storno_id: null,
    invoice_storno_number: null,
    // delivery_note_id is REQUIRED — the page's filteredData useMemo
    // drops rows where this is null, so with a null id the table never
    // sees the row.
    delivery_note_id: "dn-77",
    delivery_note_date: "2026-05-21",
    delivery_note_number: "LS-2026-001",
    delivery_note_is_finalized: true,
    sum_netto: "120.00",
    ...overrides,
  };
}

const storedDeliveryNotes = () =>
  vi.mocked(generateAndUploadDeliveryNotePDF).mock.calls.map(([id]) => id);

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  });
}

function renderPage(client = makeQueryClient()) {
  return render(
    <QueryClientProvider client={client}>
      <Invoices />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  ordersOverviewHookMock.mockReset().mockReturnValue({
    data: [makeRow()],
    refetch: vi.fn(),
  });
  bulkFinalizeMock.mockReset().mockResolvedValue({ results: [] });
  bulkCreateDocsMock.mockReset().mockResolvedValue({ results: [] });
  bulkCreateSummaryMock.mockReset().mockResolvedValue({ results: [] });
  bulkDeleteDocsMock.mockReset().mockResolvedValue({ results: [] });
  bulkSendDocsMock.mockReset().mockResolvedValue({ job_id: "job-1" });
  axiosServiceMock.mockReset();
  resellerSelectorPropsMock.mockReset();
  createStornoMutateAsyncMock.mockReset().mockResolvedValue({ id: "storno-1" });
  loadTenantLanguageT.mockReset().mockResolvedValue((key: string) => key);
  notifyMock.success.mockReset();
  notifyMock.error.mockReset();
  notifyMock.warning.mockReset();
  notifyMock.info.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

// ── Mount ───────────────────────────────────────────────────────────────────

describe("Invoices (render-loop smoke)", () => {
  it("does not re-render in a loop on initial mount (Profiler smoke test)", async () => {
    const profiler = profileRenders();
    render(
      <QueryClientProvider client={makeQueryClient()}>
        {profiler.wrap(<Invoices />, "invoices")}
      </QueryClientProvider>,
    );
    await screen.findByTestId("editable-table");
    await flushMicrotasks(50);
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });
});

describe("Invoices mount", () => {
  it("queries the orders overview with year (current dayjs year)", () => {
    renderPage();
    expect(ordersOverviewHookMock).toHaveBeenCalled();
    const [params] = ordersOverviewHookMock.mock.calls[0]!;
    const p = params as { year: number };
    expect(typeof p.year).toBe("number");
  });

  it("renders selectors and the table", () => {
    renderPage();
    expect(screen.getByTestId("year-selector")).toBeInTheDocument();
    expect(screen.getByTestId("reseller-selector")).toBeInTheDocument();
    expect(screen.getByTestId("editable-table")).toBeInTheDocument();
  });

  it("leaves the reseller dropdown unfiltered so invoiced resellers stay reachable", () => {
    renderPage();
    expect(resellerSelectorPropsMock).toHaveBeenCalled();
    const props = resellerSelectorPropsMock.mock.calls[0]![0] as {
      has_orders_without_invoice?: boolean;
    };
    // Narrowing the dropdown to resellers with an OPEN order would strand a
    // fully-invoiced one: the orders table only loads for a selected reseller,
    // and storno / invoice PDF / re-send live nowhere else.
    expect(props.has_orders_without_invoice).toBeUndefined();
  });

  it("passes the orders list to the table as initialData", () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [makeRow(), makeRow({ id: "ord-10" })],
      refetch: vi.fn(),
    });
    renderPage();
    // ``data`` is derived via useMemo from ``ordersData``, so the rows
    // are present on the first render — no waiting needed.
    expect(screen.getByTestId("row-count").textContent).toBe("2");
  });
});

// ── Grouped by week ─────────────────────────────────────────────────────────

describe("grouped by week", () => {
  it("counts each delivery of a summary invoice once in the week's sum", async () => {
    // One summary invoice of 50 € over two deliveries of 25 € in one week.
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({
          id: "ord-1",
          delivery_note_id: "dn-1",
          delivery_note_date: "2026-05-18",
          sum_netto: "50.00",
          delivery_sum_netto: "25.00",
        }),
        makeRow({
          id: "ord-2",
          delivery_note_id: "dn-2",
          delivery_note_date: "2026-05-20",
          sum_netto: "50.00",
          delivery_sum_netto: "25.00",
        }),
      ],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("commissioning.group_by_week"));

    expect(screen.getByText("50.00 €")).toBeInTheDocument();
    expect(screen.queryByText("100.00 €")).not.toBeInTheDocument();
  });

  it("keeps the days around New Year in one week", async () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({ id: "ord-1", delivery_note_date: "2026-12-31" }),
        makeRow({ id: "ord-2", delivery_note_date: "2027-01-01" }),
      ],
      refetch: vi.fn(),
    });
    renderPage();
    await userEvent.click(screen.getByText("commissioning.group_by_week"));

    expect(screen.getAllByText("select-all")).toHaveLength(1);
    expect(screen.getByText("commissioning.week 53, 2026")).toBeInTheDocument();
  });

  it("keeps the ticks of every week", async () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({ id: "ord-1", delivery_note_date: "2026-05-18" }),
        makeRow({ id: "ord-2", delivery_note_date: "2026-05-25" }),
      ],
      refetch: vi.fn(),
    });
    renderPage();
    await userEvent.click(screen.getByText("commissioning.group_by_week"));
    const ticked = () =>
      screen.getAllByTestId("ticked").map((node) => node.textContent);

    const [newerWeek, olderWeek] = screen.getAllByText("select-all");
    await userEvent.click(newerWeek!);
    expect(ticked()).toEqual(["ord-2", ""]);

    await userEvent.click(olderWeek!);
    expect(ticked()).toEqual(["ord-2", "ord-1"]);
  });
});

// ── Bulk send by email ──────────────────────────────────────────────────────

describe("bulk send by email", () => {
  it("sends the selected orders with a finalized invoice and opens the job drawer", async () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow(),
        makeRow({
          id: "ord-10",
          has_finalized_invoice: false,
          invoice_is_finalized: false,
        }),
      ],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(
      screen.getByTestId("bulk-resellers.send_via_email_resellers"),
    );

    await waitFor(() => {
      expect(bulkSendDocsMock).toHaveBeenCalledWith({
        ids: ["ord-9"],
        model: "invoice",
      });
    });
    expect(await screen.findByTestId("job-drawer")).toHaveTextContent("job-1");
  });
});

describe("bulk finalize", () => {
  it("asks before it finalizes or deletes the selected invoices, and only deleting is red", () => {
    renderPage();

    const finalize = screen.getByTestId("bulk-commissioning.finalize_invoices");
    const destroy = screen.getByTestId("bulk-commissioning.delete_invoices");
    expect(finalize).toHaveAttribute("data-confirm", "commissioning.confirm_finalize_invoices 0");
    expect(finalize).not.toHaveAttribute("data-danger");
    expect(destroy).toHaveAttribute("data-confirm", "commissioning.confirm_delete_invoices 0");
    expect(destroy).toHaveAttribute("data-danger", "true");
  });

  it("has nothing to finalize while no selected order has an invoice", async () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [makeRow({ has_invoice: false, has_finalized_invoice: false, invoice_id: null })],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));

    expect(screen.getByTestId("bulk-commissioning.finalize_invoices")).toBeDisabled();
  });

  it("doesn't call an invoice's PDF missing while it is being made", async () => {
    const MISSING = "commissioning.invoice_pdf_missing_tag";
    let rows = [makeRow({ has_finalized_invoice: false, invoice_is_finalized: false })];
    ordersOverviewHookMock.mockImplementation(() => ({ data: rows, refetch: vi.fn() }));
    // The server finalizes the invoice; its PDF is stored only afterwards.
    bulkFinalizeMock.mockImplementation(() => {
      rows = [makeRow({ invoice_has_file: false })];
      return Promise.resolve({
        results: [{ success: true, delivery_note_id: "dn-77", invoice_id: "inv-42" }],
      });
    });
    let failPdf: (reason: Error) => void = () => {};
    vi.mocked(generateAndUploadInvoicePDF).mockReturnValueOnce(
      new Promise<void>((_resolve, reject) => {
        failPdf = reject;
      }),
    );
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId("bulk-commissioning.finalize_invoices"));

    await waitFor(() => expect(generateAndUploadInvoicePDF).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("row-invoice-number")).not.toHaveTextContent(MISSING);

    failPdf(new Error("render failed"));

    await waitFor(() =>
      expect(screen.getByTestId("row-invoice-number")).toHaveTextContent(MISSING),
    );
  });

  it("says how many invoice PDFs could not be generated", async () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({ has_finalized_invoice: false, invoice_is_finalized: false }),
      ],
      refetch: vi.fn(),
    });
    bulkFinalizeMock.mockResolvedValue({
      results: [
        { success: true, delivery_note_id: "dn-77", invoice_id: "inv-42" },
        { success: true, delivery_note_id: "dn-78", invoice_id: "inv-43" },
      ],
    });
    vi.mocked(generateAndUploadInvoicePDF).mockRejectedValueOnce(
      new Error("render failed"),
    );
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(
      screen.getByTestId("bulk-commissioning.finalize_invoices"),
    );

    await waitFor(() => {
      expect(notifyMock.warning).toHaveBeenCalledWith(
        "commissioning.pdf_generation_failed",
      );
    });
    expect(generateAndUploadInvoicePDF).toHaveBeenCalledTimes(2);
    expect(storedDeliveryNotes()).toEqual(["dn-77", "dn-78"]);
    const [, tenant] = vi.mocked(generateAndUploadInvoicePDF).mock.calls[0]!;
    expect(tenant).toEqual({ tenant_language: "fr" });
  });

  it("stores the PDF of every delivery note of a summary invoice", async () => {
    const draft = { has_finalized_invoice: false, invoice_is_finalized: false };
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow(draft),
        makeRow({ ...draft, id: "ord-10", delivery_note_id: "dn-78" }),
        makeRow({
          ...draft,
          id: "ord-11",
          delivery_note_id: "dn-79",
          invoice_id: "inv-43",
        }),
      ],
      refetch: vi.fn(),
    });
    // The first order finalizes the invoice; the second finds it finalized.
    bulkFinalizeMock.mockResolvedValue({
      results: [{ success: true, delivery_note_id: "dn-77", invoice_id: "inv-42" }],
      errors: [{ success: false, order_id: "ord-10", error: "already finalized" }],
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    // The prompts count the two invoices, not the three rows.
    const finalize = screen.getByTestId("bulk-commissioning.finalize_invoices");
    expect(finalize).toHaveAttribute("data-confirm", "commissioning.confirm_finalize_invoices 2");
    expect(screen.getByTestId("bulk-commissioning.delete_invoices")).toHaveAttribute(
      "data-confirm",
      "commissioning.confirm_delete_invoices 2",
    );
    await userEvent.click(finalize);

    await waitFor(() => expect(storedDeliveryNotes()).toEqual(["dn-77", "dn-78"]));
    expect(generateAndUploadInvoicePDF).toHaveBeenCalledTimes(1);
    // The invoice's own PDF comes first.
    expect(
      vi.mocked(generateAndUploadInvoicePDF).mock.invocationCallOrder[0],
    ).toBeLessThan(
      vi.mocked(generateAndUploadDeliveryNotePDF).mock.invocationCallOrder[0]!,
    );
  });

  it.each([
    ["the selected invoices", "bulk-commissioning.finalize_invoices"],
    ["one row's invoice", "bulk-commissioning.finalize_invoice"],
  ])("leaves %s a draft while the farm's language can't be loaded", async (_what, button) => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({ has_finalized_invoice: false, invoice_is_finalized: false }),
      ],
      refetch: vi.fn(),
    });
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(button));

    await waitFor(() => expect(notifyMock.error).toHaveBeenCalledTimes(1));
    expect(bulkFinalizeMock).not.toHaveBeenCalled();
  });
});

// ── Creating invoices ───────────────────────────────────────────────────────

describe("creating invoices", () => {
  const CREATE_ONE = "bulk-commissioning.create_invoice";
  const CREATE_SELECTED = "bulk-commissioning.create_invoice_for_selected";
  const CREATE_SUMMARY = "bulk-commissioning.create_summary_invoice_for_selected";

  beforeEach(() => {
    const notInvoiced = {
      has_invoice: false,
      has_finalized_invoice: false,
      invoice_is_finalized: false,
      invoice_id: null,
      delivery_note_is_finalized: false,
    };
    ordersOverviewHookMock.mockReturnValue({
      data: [makeRow(notInvoiced), makeRow({ ...notInvoiced, id: "ord-10" })],
      refetch: vi.fn(),
    });
  });

  it.each([CREATE_ONE, CREATE_SELECTED])(
    "stores the PDFs of the delivery notes it finalizes, but none of the draft invoice (%s)",
    async (button) => {
      bulkCreateDocsMock.mockResolvedValue({
        results: [
          { success: true, delivery_note_id: "dn-77", invoice_id: "inv-42" },
          { success: false, delivery_note_id: "dn-78" },
        ],
      });
      renderPage();

      await userEvent.click(screen.getByText("select-all"));
      await userEvent.click(screen.getByTestId(button));

      await waitFor(() => expect(storedDeliveryNotes()).toEqual(["dn-77"]));
      expect(bulkCreateDocsMock).toHaveBeenCalledWith({
        ids: button === CREATE_ONE ? ["ord-9"] : ["ord-9", "ord-10"],
        model: "invoice",
      });
      expect(generateAndUploadInvoicePDF).not.toHaveBeenCalled();
    },
  );

  it("stores the PDFs of the delivery notes a summary invoice finalizes", async () => {
    bulkCreateSummaryMock.mockResolvedValue({
      included_orders: [{ delivery_note_id: "dn-77" }, { delivery_note_id: "dn-78" }],
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(CREATE_SUMMARY));

    await waitFor(() => expect(storedDeliveryNotes()).toEqual(["dn-77", "dn-78"]));
    expect(bulkCreateSummaryMock).toHaveBeenCalledWith({ ids: ["ord-9", "ord-10"] });
  });

  it.each([CREATE_ONE, CREATE_SELECTED, CREATE_SUMMARY])(
    "creates nothing while the farm's language can't be loaded (%s)",
    async (button) => {
      loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));
      renderPage();

      await userEvent.click(screen.getByText("select-all"));
      await userEvent.click(screen.getByTestId(button));

      await waitFor(() => expect(notifyMock.error).toHaveBeenCalledTimes(1));
      expect(loadTenantLanguageT).toHaveBeenCalledWith({ tenant_language: "fr" });
      expect(bulkCreateDocsMock).not.toHaveBeenCalled();
      expect(bulkCreateSummaryMock).not.toHaveBeenCalled();
    },
  );
});

// ── Storno happy path ───────────────────────────────────────────────────────

describe("storno flow", () => {
  it("renders the per-row Storno button when invoice is finalized and not yet cancelled", () => {
    renderPage();
    const rowActions = screen.getByTestId("row-actions");
    // Bare t("commissioning.create_storno") → the i18n mock returns the key.
    expect(within(rowActions).getByText("commissioning.create_storno")).toBeInTheDocument();
  });

  it("hides the Storno button when the invoice is already cancelled", () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [makeRow({ invoice_cancelled_by: "u-99" })],
      refetch: vi.fn(),
    });
    renderPage();
    const rowActions = screen.getByTestId("row-actions");
    expect(within(rowActions).queryByText("commissioning.create_storno")).not.toBeInTheDocument();
  });

  it("shows a cancelled invoice with its cancellation tag and PDF but offers no new invoice", () => {
    ordersOverviewHookMock.mockReturnValue({
      data: [
        makeRow({
          invoice_cancelled_by: "st-1",
          invoice_storno_id: "st-1",
          invoice_storno_number: "ST-2026-001",
        }),
      ],
      refetch: vi.fn(),
    });
    renderPage();
    const rowActions = screen.getByTestId("row-actions");
    const stornoPdf = within(rowActions).getByRole("button", {
      name: "commissioning.storno_e_pdf ST-2026-001",
    });
    expect(stornoPdf).toHaveAttribute("data-invoice-id", "st-1");
    // A storno is final: the delivery note isn't invoiced again.
    expect(within(rowActions).queryByText("commissioning.create_invoice")).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("row-invoice-number")).getByText("commissioning.storno_short ST-2026-001"),
    ).toBeInTheDocument();
  });

  it("offers no cancellation PDF for an invoice never cancelled", () => {
    renderPage();
    expect(
      within(screen.getByTestId("row-actions")).queryByRole("button", {
        name: /commissioning\.storno_e_pdf/,
      }),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("row-invoice-number")).toHaveTextContent(/^commissioning\.finalizedRE-2026-001$/);
  });

  it("offers no new invoice while the invoice stands", () => {
    renderPage();
    const rowActions = screen.getByTestId("row-actions");
    expect(within(rowActions).queryByText("commissioning.create_invoice")).not.toBeInTheDocument();
  });

  it("opens the storno modal when the Storno button is clicked", async () => {
    renderPage();
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );
    // The modal renders the create_storno key twice (title + OK button),
    // so we assert on the unambiguous reason textarea instead — it only
    // exists when the modal is open.
    const modal = await screen.findByRole("dialog");
    expect(within(modal).getByRole("textbox")).toBeInTheDocument();
  });

  it("disables the OK button until a reason is typed, then POSTs to /api/commissioning/invoices/{id}/create_storno/ on submit", async () => {
    renderPage();
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );

    // Modal renders. Its OK button reuses the same i18n key as the row
    // trigger, so we scope to the modal's footer.
    const modal = await screen.findByRole("dialog");
    const okBtn = within(modal).getByRole("button", {
      name: /commissioning\.create_storno/,
    });
    // Disabled until the reason field has something non-whitespace.
    expect(okBtn).toBeDisabled();

    // Fill the reason field — the textarea is the modal's only textbox.
    const reasonField = within(modal).getByRole("textbox");
    await userEvent.type(reasonField, "duplicate charge");
    expect(okBtn).not.toBeDisabled();

    await userEvent.click(okBtn);

    await waitFor(() => {
      expect(createStornoMutateAsyncMock).toHaveBeenCalledTimes(1);
    });
    // The component calls the generated mutation hook
    // (``useCommissioningInvoicesCreateStornoCreate``) — assert on the typed
    // ``{ id, data }`` it's invoked with.
    expect(createStornoMutateAsyncMock).toHaveBeenCalledWith({
      id: "inv-42",
      data: { reason: "duplicate charge" },
    });
    await waitFor(() =>
      expect(generateAndUploadInvoicePDF).toHaveBeenCalledTimes(1),
    );
    const [stornoId] = vi.mocked(generateAndUploadInvoicePDF).mock.calls[0]!;
    expect(stornoId).toBe("storno-1");
  });

  it("shows the new storno without waiting for its PDF", async () => {
    vi.mocked(generateAndUploadInvoicePDF).mockReturnValueOnce(
      new Promise<void>(() => {}),
    );
    const client = makeQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderPage(client);
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );
    const modal = await screen.findByRole("dialog");
    await userEvent.type(within(modal).getByRole("textbox"), "duplicate charge");

    await userEvent.click(
      within(modal).getByRole("button", { name: /commissioning\.create_storno/ }),
    );

    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({
        queryKey: ["orders", expect.anything()],
      }),
    );
    expect(generateAndUploadInvoicePDF).toHaveBeenCalledTimes(1);
  });

  it("cancels nothing while the farm's language can't be loaded, and says why", async () => {
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));
    renderPage();
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );
    const modal = await screen.findByRole("dialog");
    await userEvent.type(within(modal).getByRole("textbox"), "duplicate charge");
    await userEvent.click(
      within(modal).getByRole("button", { name: /commissioning\.create_storno/ }),
    );

    await waitFor(() =>
      expect(notifyMock.error).toHaveBeenCalledWith("no farm language"),
    );
    expect(createStornoMutateAsyncMock).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("can't be called off or sent twice while the farm's language loads", async () => {
    let languageLoaded: () => void = () => {};
    loadTenantLanguageT.mockReturnValue(
      new Promise<void>((resolve) => (languageLoaded = resolve)),
    );
    renderPage();
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );
    const modal = await screen.findByRole("dialog");
    await userEvent.type(within(modal).getByRole("textbox"), "duplicate charge");
    const okButton = within(modal).getByRole("button", {
      name: /commissioning\.create_storno/,
    });
    await userEvent.click(okButton);

    expect(within(modal).getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.click(okButton);
    await userEvent.keyboard("{Escape}");
    expect(createStornoMutateAsyncMock).not.toHaveBeenCalled();

    languageLoaded();
    await waitFor(() =>
      expect(createStornoMutateAsyncMock).toHaveBeenCalledTimes(1),
    );
    expect(loadTenantLanguageT).toHaveBeenCalledTimes(1);
  });

  it("surfaces a toast and keeps the modal open when the storno endpoint rejects (the circular-ref / FinalizedError case)", async () => {
    createStornoMutateAsyncMock.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        status: 400,
        data: { code: "CircularStornoChain", message: "circular reference" },
      },
    });
    renderPage();
    await userEvent.click(
      within(screen.getByTestId("row-actions")).getByText("commissioning.create_storno"),
    );
    const modal = await screen.findByRole("dialog");
    await userEvent.type(within(modal).getByRole("textbox"), "x");
    await userEvent.click(
      within(modal).getByRole("button", { name: /commissioning\.create_storno/ }),
    );

    await waitFor(() => {
      expect(createStornoMutateAsyncMock).toHaveBeenCalled();
    });
    // Modal stays open (success path is what closes it) so the office can
    // correct the reason and retry.
    expect(screen.queryByRole("dialog")).toBeInTheDocument();
    // The backend's domain error is surfaced to the office — once: the
    // app-wide mutation toast stays silent for this mutation.
    await waitFor(() => {
      expect(notifyMock.error).toHaveBeenCalledWith("circular reference");
    });
    expect(notifyMock.error).toHaveBeenCalledTimes(1);
    expect(createStornoHookMock).toHaveBeenCalledWith({
      mutation: { meta: { silent: true } },
    });
  });
});
