/**
 * What the invoices page tests share: an order row of the overview, a query
 * client, and the stubs their ``vi.mock`` factories hand out for the hook
 * barrel, the UI barrel and the table. A stub that needs a real module loads
 * it inside the function, so importing this file pulls in nothing a test mocks.
 */
import { QueryClient } from "@tanstack/react-query";
import { vi } from "vitest";

export function makeRow(overrides: Partial<Record<string, unknown>> = {}) {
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

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  });
}

/** The ``@hooks/index`` the page reads its tenant, formats and selection from. */
export async function hooksStubs() {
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
  };
}

/**
 * The ``@shared/ui`` of the page. A bulk button runs its action at once and
 * reports the outcome to `notify`; the load-failure banner is the real one.
 */
export async function sharedUiStubs(notify: {
  success: (message: string) => void;
  error: (message: string) => void;
}) {
  return {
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
    LoadFailedAlert: (
      await vi.importActual<typeof import("@shared/ui/LoadFailedAlert")>(
        "@shared/ui/LoadFailedAlert",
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
            notify.success("done");
            await onSuccess?.(res, selectedIds);
          } catch (err) {
            const e = err as { response?: { data?: { message?: string } } };
            notify.error(e?.response?.data?.message ?? "Action failed");
          }
        }}
      >
        {buttonText}
      </button>
    ),
  };
}

/**
 * The ``@shared/tables`` of the page. The EditableTable stub renders the FIRST
 * row's actions column so the per-row Storno button (and any other row-level
 * controls) are reachable from the test, and its invoice and delivery note
 * numbers, and exposes a "select-all" button for bulk wiring tests.
 */
export async function sharedTablesStubs() {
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
      const deliveryNoteNumberCol = columns?.find(
        (c) => c.key === "delivery_note_number",
      );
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
          {rows[0] && deliveryNoteNumberCol?.render && (
            <div data-testid="row-delivery-note-number">
              {deliveryNoteNumberCol.render(rows[0].delivery_note_number, rows[0])}
            </div>
          )}
        </div>
      );
    },
  };
}
