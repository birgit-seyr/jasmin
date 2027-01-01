/**
 * Tier-4 integration smoke for the resellers ``DeliveryNotes`` page.
 *
 * Focused on the two things the page actually owns (everything else
 * lives in separately-tested seams: BulkActionButton, EditableTable,
 * the API client, etc.):
 *
 *   1. The query fires with the right ``year/delivery_week/reseller``
 *      params and the page mounts cleanly.
 *   2. The bulk-finalize button wires through to
 *      ``commissioningBulkFinalizeDocumentsCreate`` with the right
 *      ``{ ids, model }`` payload — and when that call rejects with a
 *      409 ``FinalizedError``, the
 *      shared ``notify.error`` toast fires via ``BulkActionButton``'s
 *      built-in catch path.
 *   3. Bulk send by email — only the selected orders with a finalized
 *      delivery note are sent, and the job opens in the progress drawer.
 *
 * Everything below the action bar (EditableTable rows, per-row action
 * cell, modal contents) is stubbed — covering it again here would
 * duplicate seam tests.
 */

import { render, screen, waitFor } from "@testing-library/react";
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

// Notify must come from vi.hoisted — the factory references it as a
// direct property value (see CustomerOrderPage test for the canonical
// case where lazy wrapping wasn't possible).
const { notifyMock, loadTenantLanguageT } = vi.hoisted(() => ({
  notifyMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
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

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  // Real implementation — it's a pure React-state hook (no API/tenant deps),
  // and these tests exercise actual row-selection behaviour.
  const { useTableRowSelection } = await import(
    "@hooks/useTableRowSelection"
  );
  // Pure React-state hook — use the real implementation so year/week
  // selection behaves as in production.
  const { useYearWeekState } = await import("@hooks/useYearWeekState");
  const tenant = makeUseTenantMock({
    tenant: { tenant_language: "fr" },
    logoUrl: "https://example.test/logo.png",
  });
  return {
    useTenant: () => tenant,
    useDateFormat: () => ({
      formatDate: (iso?: string | null) => iso ?? "",
    }),
    useCurrency: () => ({
      formatCurrency: (amount: number) => `${amount.toFixed(2)} €`,
    }),
    useTableRowSelection,
    useYearWeekState,
  };
});

vi.mock("@shared/services/api", () => ({
  default: vi.fn(),
}));

// ── Generated API mocks ─────────────────────────────────────────────────────

const ordersOverviewListHookMock = vi.fn();
const ordersOverviewListFnMock = vi.fn();
const bulkFinalizeMock = vi.fn();
const bulkCreateDocsMock = vi.fn();
const bulkDeleteDocsMock = vi.fn();
const bulkSendDocsMock = vi.fn();
const dnContentsCreateMock = vi.fn();
const dnContentsPatchMock = vi.fn();
const dnDestroyMock = vi.fn();
const sendToResellerMock = vi.fn();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningOrdersOverviewList: (params: unknown, opts?: unknown) =>
    ordersOverviewListHookMock(params, opts),
  commissioningOrdersOverviewList: (...args: unknown[]) =>
    ordersOverviewListFnMock(...args),
  commissioningBulkFinalizeDocumentsCreate: (...args: unknown[]) =>
    bulkFinalizeMock(...args),
  commissioningBulkCreateDocumentsFromOrdersCreate: (...args: unknown[]) =>
    bulkCreateDocsMock(...args),
  commissioningBulkDeleteDocumentsCreate: (...args: unknown[]) =>
    bulkDeleteDocsMock(...args),
  commissioningBulkSendDocumentsViaEmailCreate: (...args: unknown[]) =>
    bulkSendDocsMock(...args),
  commissioningDeliveryNoteContentsCreate: (...args: unknown[]) =>
    dnContentsCreateMock(...args),
  commissioningDeliveryNoteContentsPartialUpdate: (...args: unknown[]) =>
    dnContentsPatchMock(...args),
  commissioningDeliveryNotesDestroy: (...args: unknown[]) =>
    dnDestroyMock(...args),
  commissioningDeliveryNotesSendToResellerCreate: (...args: unknown[]) =>
    sendToResellerMock(...args),
  getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [
    "delivery_note",
    id,
  ],
}));

// ── Sub-component stubs ─────────────────────────────────────────────────────

vi.mock("@features/commissioning/modals", () => ({
  DeliveryNoteModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="delivery-note-modal" /> : null,
}));

vi.mock("@features/commissioning/pdfs", () => ({
  DeliveryNotePDFButtons: () => <div data-testid="dn-pdf-buttons" />,
}));

vi.mock(
  "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF",
  () => ({
    generateAndUploadDeliveryNotePDF: vi.fn().mockResolvedValue(undefined),
  }),
);

vi.mock("@shared/ui/JobProgressDrawer", () => ({
  JobProgressDrawer: ({ jobId }: { jobId: string | null }) =>
    jobId ? <div data-testid="job-drawer">{jobId}</div> : null,
}));

vi.mock("@shared/selectors", () => ({
  WeekSelector: () => <div data-testid="week-selector" />,
  ResellerSelector: () => <div data-testid="reseller-selector" />,
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  // Keep ExplainerText and ViewDetailsButton tiny — they're presentational.
  ExplainerText: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="explainer">{children}</div>
  ),
  ViewDetailsButton: () => <button>view-details</button>,
  ToolTipIcon: () => null,
  StatusTag: ({ children }: { children?: React.ReactNode }) => (
    <span>{children}</span>
  ),
  // The page renders ``BulkActionButton`` directly with apiFunction +
  // selectedIds. We mirror just enough of its real behaviour to surface
  // the catch → notify.error path — that's the FinalizedError plan item.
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
          notifyMock.error(
            e?.response?.data?.message ?? "Action failed",
          );
        }
      }}
    >
      {buttonText}
    </button>
  ),
}));

// EditableTable stub: expose a "select-first-row" button so we can drive
// rowSelection without dragging the real table behaviour into this test, and
// render each row's delivery note number and action buttons.
vi.mock("@shared/tables", async () => {
  // wrapApiFunctions is pure (type-only deps) — use the real one.
  const { wrapApiFunctions } = await import(
    "@shared/tables/BasicEditableTable/wrapApiFunctions"
  );
  return {
    READ_ONLY_PERMISSION: {},
    wrapApiFunctions,
    EditableTable: ({
      onSelectedRowsChange,
      initialData,
      columns,
    }: {
      onSelectedRowsChange?: (ids: (string | number)[]) => void;
      initialData?: Array<{ id: string | number }>;
      columns?: Array<{
        dataIndex?: string;
        render?: (value: unknown, record: unknown) => React.ReactNode;
      }>;
    }) => (
      <div data-testid="editable-table">
        <button
          onClick={() =>
            onSelectedRowsChange?.(initialData?.map((r) => r.id) ?? [])
          }
        >
          select-all
        </button>
        <span data-testid="row-count">{initialData?.length ?? 0}</span>
        {initialData?.map((row) => (
          <div key={row.id}>
            <div data-testid="delivery-note-number">
              {columns
                ?.find((column) => column.dataIndex === "delivery_note_number")
                ?.render?.(undefined, row)}
            </div>
            {columns
              ?.find((column) => column.dataIndex === "actions")
              ?.render?.(undefined, row)}
          </div>
        ))}
      </div>
    ),
  };
});

import { generateAndUploadDeliveryNotePDF } from "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF";
import DeliveryNotes from "../DeliveryNotes";

// ── Helpers ─────────────────────────────────────────────────────────────────

function makeRow(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    id: "ord-1",
    order_date: "2026-05-20",
    order_number: "BE-2026-001",
    order_is_finalized: false,
    reseller_name: "Acme Co",
    has_delivery_note: true,
    delivery_note_id: "dn-7",
    delivery_note_date: "2026-05-21",
    delivery_note_number: "LS-2026-001",
    delivery_note_is_finalized: false,
    delivery_note_has_been_sent_to_reseller: false,
    ...overrides,
  };
}

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  });
}

function renderPage() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <DeliveryNotes />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  ordersOverviewListHookMock.mockReset().mockReturnValue({
    data: [makeRow()],
    refetch: vi.fn(),
  });
  ordersOverviewListFnMock.mockReset();
  bulkFinalizeMock.mockReset().mockResolvedValue({ results: [] });
  bulkCreateDocsMock.mockReset().mockResolvedValue({ results: [] });
  bulkDeleteDocsMock.mockReset().mockResolvedValue({ results: [] });
  bulkSendDocsMock.mockReset().mockResolvedValue({ job_id: "job-1" });
  dnContentsCreateMock.mockReset();
  dnContentsPatchMock.mockReset();
  dnDestroyMock.mockReset();
  sendToResellerMock.mockReset();
  loadTenantLanguageT.mockReset().mockResolvedValue((key: string) => key);
  notifyMock.success.mockReset();
  notifyMock.error.mockReset();
  notifyMock.warning.mockReset();
  notifyMock.info.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

// ── Tests ───────────────────────────────────────────────────────────────────

describe("DeliveryNotes (render-loop smoke)", () => {
  it("does not re-render in a loop on initial mount (Profiler smoke test)", async () => {
    const profiler = profileRenders();
    render(
      <QueryClientProvider client={makeQueryClient()}>
        {profiler.wrap(<DeliveryNotes />, "delivery-notes")}
      </QueryClientProvider>,
    );
    await screen.findByTestId("editable-table");
    await flushMicrotasks(50);
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });
});

describe("DeliveryNotes mount", () => {
  it("queries the orders overview with year + delivery_week (current ISO week defaults)", () => {
    renderPage();
    expect(ordersOverviewListHookMock).toHaveBeenCalled();
    const [params] = ordersOverviewListHookMock.mock.calls[0]!;
    const p = params as { year: number; delivery_week?: number };
    // The year and week are today's, read when the page mounts.
    // We don't pin the values — just verify the shape.
    expect(typeof p.year).toBe("number");
    expect(typeof p.delivery_week).toBe("number");
  });

  it("renders the page header, the selectors, the table, and the explainer", () => {
    renderPage();
    expect(screen.getByText("commissioning.delivery_notes")).toBeInTheDocument();
    expect(screen.getByTestId("week-selector")).toBeInTheDocument();
    expect(screen.getByTestId("reseller-selector")).toBeInTheDocument();
    expect(screen.getByTestId("editable-table")).toBeInTheDocument();
    expect(screen.getByTestId("explainer")).toBeInTheDocument();
  });

  it("hands the orders list into the EditableTable as initialData", () => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [makeRow(), makeRow({ id: "ord-2" })],
      refetch: vi.fn(),
    });
    renderPage();
    expect(screen.getByTestId("row-count").textContent).toBe("2");
  });
});

// ── Bulk finalize button wiring ─────────────────────────────────────────────

describe("bulk finalize button", () => {
  // The "Finalize delivery notes" bulk button uses the page's
  // ``bulkFinalizeDocuments`` callback which wraps
  // ``commissioningBulkFinalizeDocumentsCreate``. The disabled state is
  // computed from the row-selection + finalized flag.
  const FINALIZE_BUTTON_TESTID = "bulk-commissioning.finalize_delivery_notes";

  it("is disabled until at least one row is selected", () => {
    renderPage();
    expect(screen.getByTestId(FINALIZE_BUTTON_TESTID)).toBeDisabled();
  });

  it("asks before it finalizes the selected delivery notes, and isn't red", () => {
    renderPage();

    const finalize = screen.getByTestId(FINALIZE_BUTTON_TESTID);
    expect(finalize).toHaveAttribute("data-confirm", "commissioning.confirm_finalize_delivery_notes 0");
    expect(finalize).not.toHaveAttribute("data-danger");
  });

  it("counts the delivery notes in the prompt, not the orders without one", async () => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [
        makeRow(),
        makeRow({ id: "ord-2", has_delivery_note: false, delivery_note_id: null }),
      ],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));

    expect(screen.getByTestId(FINALIZE_BUTTON_TESTID)).toHaveAttribute(
      "data-confirm",
      "commissioning.confirm_finalize_delivery_notes 1",
    );
  });

  it("has nothing to finalize while no selected order has a delivery note", async () => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [makeRow({ has_delivery_note: false, delivery_note_id: null })],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));

    expect(screen.getByTestId(FINALIZE_BUTTON_TESTID)).toBeDisabled();
  });

  it("stays disabled when the selection contains an already-finalized row", async () => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [makeRow({ delivery_note_is_finalized: true })],
      refetch: vi.fn(),
    });
    renderPage();
    await userEvent.click(screen.getByText("select-all"));
    expect(screen.getByTestId(FINALIZE_BUTTON_TESTID)).toBeDisabled();
  });

  it("calls commissioningBulkFinalizeDocumentsCreate with { ids, model: delivery_note } when fired with a fresh row selected", async () => {
    renderPage();
    await userEvent.click(screen.getByText("select-all"));
    const btn = screen.getByTestId(FINALIZE_BUTTON_TESTID);
    expect(btn).not.toBeDisabled();
    await userEvent.click(btn);

    await waitFor(() => {
      expect(bulkFinalizeMock).toHaveBeenCalledTimes(1);
    });
    const arg = bulkFinalizeMock.mock.calls[0]![0] as {
      ids: (string | number)[];
      model: string;
    };
    expect(arg.ids).toEqual(["ord-1"]);
    expect(arg.model).toBe("delivery_note");
  });

  it("stores the finalized delivery note's PDF", async () => {
    bulkFinalizeMock.mockResolvedValue({
      results: [{ success: true, delivery_note_id: "dn-7" }],
    });
    renderPage();
    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(FINALIZE_BUTTON_TESTID));

    await waitFor(() =>
      expect(generateAndUploadDeliveryNotePDF).toHaveBeenCalledTimes(1),
    );
    const [id, tenant] = vi.mocked(generateAndUploadDeliveryNotePDF).mock.calls[0]!;
    expect(id).toBe("dn-7");
    expect(tenant).toEqual({ tenant_language: "fr" });
    expect(loadTenantLanguageT).toHaveBeenCalledWith({ tenant_language: "fr" });
  });

  it("calls a delivery note's PDF missing once making it failed, not while it is being made", async () => {
    const MISSING = "commissioning.delivery_note_pdf_missing_tag";
    let rows = [makeRow()];
    ordersOverviewListHookMock.mockImplementation(() => ({ data: rows, refetch: vi.fn() }));
    // The server finalizes the delivery note; its PDF is stored only afterwards.
    bulkFinalizeMock.mockImplementation(() => {
      rows = [makeRow({ delivery_note_is_finalized: true, delivery_note_has_file: false })];
      return Promise.resolve({ results: [{ success: true, delivery_note_id: "dn-7" }] });
    });
    let failPdf: (reason: Error) => void = () => {};
    vi.mocked(generateAndUploadDeliveryNotePDF).mockReturnValueOnce(
      new Promise<void>((_resolve, reject) => {
        failPdf = reject;
      }),
    );
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(FINALIZE_BUTTON_TESTID));

    await waitFor(() => expect(generateAndUploadDeliveryNotePDF).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("delivery-note-number")).toHaveTextContent("commissioning.finalized");
    expect(screen.getByTestId("delivery-note-number")).not.toHaveTextContent(MISSING);

    failPdf(new Error("render failed"));

    await waitFor(() =>
      expect(screen.getByTestId("delivery-note-number")).toHaveTextContent(MISSING),
    );
  });

  it.each([
    ["the selected delivery notes", FINALIZE_BUTTON_TESTID],
    ["one row's delivery note", "bulk-commissioning.finalize_delivery_note"],
  ])("leaves %s a draft while the farm's language can't be loaded", async (_what, button) => {
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));
    renderPage();
    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(button));

    await waitFor(() => expect(notifyMock.error).toHaveBeenCalledTimes(1));
    expect(bulkFinalizeMock).not.toHaveBeenCalled();
  });

  it("surfaces a notify.error toast when the backend bounces with a 409 FinalizedError", async () => {
    // Mimic the axios error shape that getErrorMessage understands.
    const finalizedError = {
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          code: "FinalizedError",
          message: "Already finalized — unfinalize the invoice first.",
        },
      },
    };
    bulkFinalizeMock.mockRejectedValueOnce(finalizedError);

    renderPage();
    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(screen.getByTestId(FINALIZE_BUTTON_TESTID));

    await waitFor(() => {
      expect(notifyMock.error).toHaveBeenCalledWith(
        "Already finalized — unfinalize the invoice first.",
      );
    });
    expect(notifyMock.success).not.toHaveBeenCalled();
  });
});

// ── Bulk send by email ──────────────────────────────────────────────────────

describe("bulk send by email", () => {
  it("sends the selected orders with a finalized delivery note and opens the job drawer", async () => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [
        makeRow({ delivery_note_is_finalized: true }),
        makeRow({ id: "ord-2" }),
      ],
      refetch: vi.fn(),
    });
    renderPage();

    await userEvent.click(screen.getByText("select-all"));
    await userEvent.click(
      screen.getByTestId("bulk-commissioning.send_delivery_notes_bulk_via_email"),
    );

    await waitFor(() => {
      expect(bulkSendDocsMock).toHaveBeenCalledWith({
        ids: ["ord-1"],
        model: "delivery_note",
      });
    });
    expect(await screen.findByTestId("job-drawer")).toHaveTextContent("job-1");
  });
});

// ── Sending one delivery note to its reseller ───────────────────────────────

describe("send to reseller", () => {
  beforeEach(() => {
    ordersOverviewListHookMock.mockReturnValue({
      data: [makeRow({ delivery_note_is_finalized: true })],
      refetch: vi.fn(),
    });
  });

  const sendButton = () =>
    screen.getByRole("button", {
      name: /commissioning.send_delivery_note_to_reseller/,
    });

  it("confirms a sent delivery note", async () => {
    sendToResellerMock.mockResolvedValue({ sent: true });
    renderPage();

    await userEvent.click(sendButton());

    await waitFor(() =>
      expect(notifyMock.success).toHaveBeenCalledWith(
        "commissioning.delivery_note_sent_to_reseller",
      ),
    );
    expect(sendToResellerMock).toHaveBeenCalledWith("dn-7");
  });

  it("warns when the server did not send the delivery note", async () => {
    sendToResellerMock.mockResolvedValue({ sent: false });
    renderPage();

    await userEvent.click(sendButton());

    await waitFor(() =>
      expect(notifyMock.warning).toHaveBeenCalledWith(
        "commissioning.delivery_note_send_failed",
      ),
    );
    expect(notifyMock.success).not.toHaveBeenCalled();
  });

  it("shows the server's message when sending is refused", async () => {
    sendToResellerMock.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 400,
        data: { code: "no_invoice_email", message: "No invoice email." },
      },
    });
    renderPage();

    await userEvent.click(sendButton());

    await waitFor(() =>
      expect(notifyMock.error).toHaveBeenCalledWith("No invoice email."),
    );
  });

  it("says the delivery note could not be sent when the server gives no reason", async () => {
    sendToResellerMock.mockRejectedValue(
      Object.assign(new Error("Request failed with status code 503"), {
        isAxiosError: true,
        response: { status: 503, data: "" },
      }),
    );
    renderPage();

    await userEvent.click(sendButton());

    await waitFor(() =>
      expect(notifyMock.error).toHaveBeenCalledWith(
        "commissioning.delivery_note_send_failed",
      ),
    );
  });
});
