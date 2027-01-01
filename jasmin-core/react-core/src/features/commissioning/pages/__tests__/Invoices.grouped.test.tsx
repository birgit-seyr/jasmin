/**
 * The resellers ``Invoices`` page grouped by week or month, and what it shows
 * when its list can't be loaded: the retry banner stands above the view, since
 * a grouped view without rows has no card to carry it.
 */

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

// ── Mocks ───────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// vi.hoisted for the spy that ends up as a *direct property value* inside a
// vi.mock factory.
const { notifyMock } = vi.hoisted(() => ({
  notifyMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));

vi.mock("@hooks/configuration/useTenantLanguageT", () => {
  const farmT = (key: string) => key;
  return { useTenantLanguageT: () => farmT, loadTenantLanguageT: vi.fn() };
});

vi.mock("@shared/utils", () => ({
  notify: notifyMock,
  getErrorMessage: (err: unknown, fallback?: string) => {
    const e = err as { response?: { data?: { message?: string } } };
    return e?.response?.data?.message ?? fallback ?? "Action failed";
  },
}));

vi.mock("@shared/services/api", () => ({
  axiosService: vi.fn(),
  default: vi.fn(),
}));

// The stubs of the hook barrel, the UI barrel and the table are shared with
// the page's other tests. Each factory loads them when the mocked module is
// first imported, so nothing here reads the helpers at hoisting time.
vi.mock("@hooks/index", async () => {
  const { hooksStubs } = await import("./invoices.helpers");
  return hooksStubs();
});

vi.mock("@shared/ui", async () => {
  const { sharedUiStubs } = await import("./invoices.helpers");
  return sharedUiStubs(notifyMock);
});

vi.mock("@shared/tables", async () => {
  const { sharedTablesStubs } = await import("./invoices.helpers");
  return sharedTablesStubs();
});

// ── Generated API mocks ─────────────────────────────────────────────────────

// Both are read lazily, when the page calls its hooks, so plain module-scope
// consts are safe here.
const ordersOverviewHookMock =
  vi.fn<(params: unknown, options?: unknown) => unknown>();
const createStornoMutateAsyncMock = vi.fn();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningOrdersOverviewList: (params: unknown, options?: unknown) =>
    ordersOverviewHookMock(params, options),
  useCommissioningInvoicesCreateStornoCreate: () => ({
    mutateAsync: createStornoMutateAsyncMock,
    isPending: false,
  }),
  commissioningBulkFinalizeDocumentsCreate: vi.fn(),
  commissioningBulkCreateDocumentsFromOrdersCreate: vi.fn(),
  commissioningBulkCreateSummaryInvoiceFromOrdersCreate: vi.fn(),
  commissioningBulkDeleteDocumentsCreate: vi.fn(),
  commissioningBulkSendDocumentsViaEmailCreate: vi.fn(),
  getCommissioningOrdersOverviewListQueryKey: (p?: unknown) => ["orders", p],
  getCommissioningInvoicesRetrieveQueryKey: (id: string) => ["invoice", id],
  getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [
    "delivery_note",
    id,
  ],
}));

// ── Sub-component stubs ─────────────────────────────────────────────────────

vi.mock("@features/commissioning/modals", () => ({
  InvoiceModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="invoice-modal" /> : null,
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

// The delivery note's number cell imports its download from its own file.
vi.mock("@features/commissioning/pdfs/forResellers/DeliveryNotePDFButtons", () => ({
  default: () => null,
}));

vi.mock("@shared/ui/JobProgressDrawer", () => ({
  JobProgressDrawer: ({ jobId }: { jobId: string | null }) =>
    jobId ? <div data-testid="job-drawer">{jobId}</div> : null,
}));

// The page and its document hook deep-import the PDF helpers, past the barrel
// stubbed above.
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

import Invoices from "../Invoices";
import { makeQueryClient, makeRow } from "./invoices.helpers";

// ── Helpers ─────────────────────────────────────────────────────────────────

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
  resellerSelectorPropsMock.mockReset();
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

// ── Load failure ────────────────────────────────────────────────────────────

describe("load failure", () => {
  const BANNER = "table.load_failed_title";
  const failed = { data: undefined, isFetching: false, isError: true };

  beforeEach(() => {
    ordersOverviewHookMock.mockReturnValue(failed);
  });

  // The list is only read for a reseller, so the page reports a failure only
  // once one is picked.
  function pickReseller() {
    const { setSelectedReseller } = resellerSelectorPropsMock.mock.calls[0]![0] as {
      setSelectedReseller: (id: string) => void;
    };
    act(() => setSelectedReseller("res-1"));
  }

  it.each([
    "commissioning.table_view",
    "commissioning.group_by_week",
    "commissioning.group_by_month",
  ])("shows the retry banner above the view (%s)", async (view) => {
    const client = makeQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderPage(client);
    pickReseller();
    await userEvent.click(screen.getByText(view));

    expect(screen.getByText(BANNER)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ["orders", expect.objectContaining({ reseller: "res-1" })],
    });
  });

  it("shows no banner before a reseller is picked", () => {
    renderPage();

    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
  });

  it("shows no banner while the list is read again", () => {
    ordersOverviewHookMock.mockReturnValue({ ...failed, isFetching: true });
    renderPage();
    pickReseller();

    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
  });
});
