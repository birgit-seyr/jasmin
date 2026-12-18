/**
 * Tier-4 seam test for ``CustomerOrderDocuments``.
 *
 * Pinned:
 *   1. a document is fetched only once it is finalized
 *   2. each link is disabled until the document's file has loaded, and
 *      clicking opens it in a new tab
 *   3. a cancelled invoice is not offered; its storno is
 *
 * Boundary mock: the two generated retrieve hooks.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

type RetrieveOptions = { query?: { enabled?: boolean } };
type RetrieveResult = {
  data?:
    | {
        file?: string;
        cancelled_by_invoice?: string | null;
        prefix?: string;
        invoice_number?: string;
      }
    | undefined;
};

const deliveryNoteRetrieveMock =
  vi.fn<(id: string, opts: RetrieveOptions) => RetrieveResult>();
const invoiceRetrieveMock =
  vi.fn<(id: string, opts: RetrieveOptions) => RetrieveResult>();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningDeliveryNotesRetrieve: (id: string, opts: RetrieveOptions) =>
    deliveryNoteRetrieveMock(id, opts),
  useCommissioningInvoicesRetrieve: (id: string, opts: RetrieveOptions) =>
    invoiceRetrieveMock(id, opts),
}));

import CustomerOrderDocuments from "../CustomerOrderDocuments";
import type { OrderDocuments } from "@features/customer/utils/orderDocuments";

// ── Helpers ─────────────────────────────────────────────────────────────────

const NONE: OrderDocuments = { deliveryNote: null, invoice: null };

const originalOpen = window.open;
let windowOpenSpy: ReturnType<typeof vi.fn>;

beforeEach(() => {
  deliveryNoteRetrieveMock.mockReset().mockReturnValue({ data: undefined });
  invoiceRetrieveMock.mockReset().mockReturnValue({ data: undefined });
  windowOpenSpy = vi.fn();
  window.open = windowOpenSpy as unknown as typeof window.open;
});

afterEach(() => {
  window.open = originalOpen;
});

const DELIVERY_NOTE_LINK = /customer\.delivery_note/;
const INVOICE_LINK = /customer\.invoice/;

// ── Nothing issued ──────────────────────────────────────────────────────────

describe("without documents", () => {
  it("fetches nothing and disables both links", () => {
    render(<CustomerOrderDocuments documents={NONE} />);

    expect(deliveryNoteRetrieveMock.mock.calls[0]![1].query?.enabled).toBe(
      false,
    );
    // invoice retrieve + storno retrieve both route through this hook.
    expect(invoiceRetrieveMock.mock.calls[0]![1].query?.enabled).toBe(false);
    expect(invoiceRetrieveMock.mock.calls[1]![1].query?.enabled).toBe(false);
    expect(
      screen.getByRole("button", { name: DELIVERY_NOTE_LINK }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: INVOICE_LINK })).toBeDisabled();
  });
});

// ── Delivery note ───────────────────────────────────────────────────────────

describe("delivery note", () => {
  const deliveryNote = (finalized: boolean): OrderDocuments => ({
    ...NONE,
    deliveryNote: { id: "dn-123", number: "LS2026-001", finalized },
  });

  it("is not fetched while it is a draft", () => {
    render(<CustomerOrderDocuments documents={deliveryNote(false)} />);
    expect(deliveryNoteRetrieveMock.mock.calls[0]![1].query?.enabled).toBe(
      false,
    );
    expect(
      screen.getByRole("button", { name: DELIVERY_NOTE_LINK }),
    ).toBeDisabled();
  });

  it("is fetched once finalized; the link waits for the file", () => {
    render(<CustomerOrderDocuments documents={deliveryNote(true)} />);
    expect(deliveryNoteRetrieveMock.mock.calls[0]![0]).toBe("dn-123");
    expect(deliveryNoteRetrieveMock.mock.calls[0]![1].query?.enabled).toBe(
      true,
    );
    expect(
      screen.getByRole("button", { name: DELIVERY_NOTE_LINK }),
    ).toBeDisabled();
  });

  it("opens the file in a new tab", async () => {
    deliveryNoteRetrieveMock.mockReturnValue({
      data: { file: "https://files.test/dn-123.pdf" },
    });
    render(<CustomerOrderDocuments documents={deliveryNote(true)} />);

    const link = screen.getByRole("button", { name: DELIVERY_NOTE_LINK });
    expect(link).not.toBeDisabled();
    await userEvent.click(link);
    expect(windowOpenSpy).toHaveBeenCalledWith(
      "https://files.test/dn-123.pdf",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("shows its number once finalized", () => {
    render(<CustomerOrderDocuments documents={deliveryNote(true)} />);
    expect(screen.getByText("#LS2026-001")).toBeInTheDocument();
  });

  it("hides a draft's number, which isn't the customer's yet", () => {
    render(<CustomerOrderDocuments documents={deliveryNote(false)} />);
    expect(screen.queryByText("#LS2026-001")).not.toBeInTheDocument();
  });
});

// ── Invoice ─────────────────────────────────────────────────────────────────

describe("invoice", () => {
  const invoice = (finalized: boolean): OrderDocuments => ({
    ...NONE,
    invoice: { id: "inv-555", number: "RE2026-042", finalized },
  });

  it("is not fetched while it is a draft", () => {
    render(<CustomerOrderDocuments documents={invoice(false)} />);
    expect(invoiceRetrieveMock.mock.calls[0]![1].query?.enabled).toBe(false);
    expect(screen.getByRole("button", { name: INVOICE_LINK })).toBeDisabled();
  });

  it("opens the file in a new tab once finalized", async () => {
    invoiceRetrieveMock.mockReturnValue({
      data: { file: "https://files.test/inv-555.pdf" },
    });
    render(<CustomerOrderDocuments documents={invoice(true)} />);

    expect(invoiceRetrieveMock.mock.calls[0]![0]).toBe("inv-555");
    const link = screen.getByRole("button", { name: INVOICE_LINK });
    await userEvent.click(link);
    expect(windowOpenSpy).toHaveBeenCalledWith(
      "https://files.test/inv-555.pdf",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("offers the storno instead of a cancelled invoice", () => {
    invoiceRetrieveMock.mockImplementation((id) =>
      id === "inv-555"
        ? {
            data: {
              file: "https://files.test/inv-555.pdf",
              cancelled_by_invoice: "inv-storno",
            },
          }
        : {
            data: {
              file: "https://files.test/storno.pdf",
              prefix: "ST",
              invoice_number: "7",
            },
          },
    );
    render(<CustomerOrderDocuments documents={invoice(true)} />);

    expect(screen.getByRole("button", { name: INVOICE_LINK })).toBeDisabled();
    expect(screen.getByText("customer.invoice_cancelled")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /customer\.storno/ }),
    ).not.toBeDisabled();
    expect(screen.getByText("#ST7")).toBeInTheDocument();
  });
});
