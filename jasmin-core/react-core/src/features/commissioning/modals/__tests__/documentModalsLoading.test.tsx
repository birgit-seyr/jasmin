/**
 * InvoiceModal and DeliveryNoteModal while their document is missing: a
 * spinner until it is in, a message with a retry once the load failed, and
 * the document kept when only a later refresh fails. The tables are stubs;
 * the generated client is the mocking boundary.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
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

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

const api = vi.hoisted(() => ({ retrieve: vi.fn<() => unknown>() }));

vi.mock("@shared/api/generated/commissioning/commissioning", () => {
  const emptyList = () => ({
    data: [],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  return {
    useCommissioningInvoicesRetrieve: () => api.retrieve(),
    useCommissioningDeliveryNotesRetrieve: () => api.retrieve(),
    getCommissioningInvoicesRetrieveQueryKey: (id: string) => [id],
    getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [id],
    useCommissioningCratesList: emptyList,
    useCommissioningShareArticlesList: emptyList,
    commissioningInvoiceContentsCreate: vi.fn(),
    commissioningInvoiceContentsPartialUpdate: vi.fn(),
    commissioningInvoiceContentsDestroy: vi.fn(),
    commissioningCrateContentsInvoiceCreate: vi.fn(),
    commissioningCrateContentsInvoicePartialUpdate: vi.fn(),
    commissioningCrateContentsInvoiceDestroy: vi.fn(),
    commissioningDeliveryNoteContentsCreate: vi.fn(),
    commissioningDeliveryNoteContentsPartialUpdate: vi.fn(),
    commissioningDeliveryNoteContentsDestroy: vi.fn(),
    commissioningCrateContentsDeliveryNoteCreate: vi.fn(),
    commissioningCrateContentsDeliveryNotePartialUpdate: vi.fn(),
    commissioningCrateContentsDeliveryNoteDestroy: vi.fn(),
  };
});

vi.mock("@features/commissioning/components/InvoiceSendStatus", () => ({
  default: () => null,
}));
vi.mock("@features/commissioning/pdfs/forResellers/InvoicePDFButton", () => ({
  default: () => null,
}));

vi.mock("@shared/tables", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/tables")>()),
  EditableTable: () => <table />,
}));

import DeliveryNoteModal from "../DeliveryNoteModal";
import InvoiceModal from "../InvoiceModal";

const LOAD_FAILED = "table.load_failed_title";
const LOADING = "common.loading";

const INVOICE = {
  id: "inv-1",
  prefix: "RE",
  invoice_number: "2026-007",
  reseller_name: "Acme Grocers",
  invoice_date: "2026-03-30",
  is_finalized: false,
  line_items: [],
  crate_items: [],
};
const DELIVERY_NOTE = {
  id: "dn-1",
  prefix: "LS",
  delivery_note_number: "2026-011",
  reseller_name: "Acme Grocers",
  delivery_note_date: "2026-03-30",
  order_prefix: "BE",
  order_number: "2026-005",
  order_date: "2026-03-30",
  is_finalized: false,
  line_items: [],
  crate_items: [],
};

beforeEach(() => {
  api.retrieve.mockReset();
});

describe.each([
  {
    modal: "InvoiceModal",
    element: <InvoiceModal open invoiceId="inv-1" onClose={() => {}} />,
    title: "commissioning.invoice_details",
    document: INVOICE,
  },
  {
    modal: "DeliveryNoteModal",
    element: <DeliveryNoteModal open deliveryNoteId="dn-1" onClose={() => {}} />,
    title: "commissioning.delivery_note_details",
    document: DELIVERY_NOTE,
  },
])("$modal without its document", ({ element, title, document }) => {
  function openWith(query: Record<string, unknown>) {
    api.retrieve.mockReturnValue(query);
    render(
      <QueryClientProvider client={new QueryClient()}>{element}</QueryClientProvider>,
    );
    return within(screen.getByRole("dialog"));
  }

  it("names the dialog and shows a spinner until the document is in", () => {
    const dialog = openWith({ data: undefined, isFetching: true, isError: false });

    expect(dialog.getByText(title)).toBeInTheDocument();
    expect(dialog.getByText(LOADING)).toBeInTheDocument();
    expect(dialog.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("says that the document failed to load and loads it again on request", async () => {
    const refetch = vi.fn().mockResolvedValue({});
    const dialog = openWith({
      data: undefined,
      isFetching: false,
      isError: true,
      refetch,
    });

    expect(dialog.getByText(LOAD_FAILED)).toBeInTheDocument();
    expect(dialog.queryByText(LOADING)).not.toBeInTheDocument();
    expect(dialog.queryByRole("table")).not.toBeInTheDocument();

    await userEvent.click(dialog.getByRole("button", { name: "table.retry" }));

    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("keeps the document when only a later refresh fails", () => {
    const dialog = openWith({ data: document, isFetching: false, isError: true });

    expect(dialog.getByText("Acme Grocers")).toBeInTheDocument();
    expect(dialog.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});
