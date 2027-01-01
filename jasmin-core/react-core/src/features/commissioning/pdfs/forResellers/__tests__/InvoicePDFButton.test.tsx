/**
 * InvoicePDFButton: downloads a finalized invoice's stored PDF, and for the
 * office makes the PDF first when the invoice has none.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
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

const { retrieve, generate, download, notify, authState } = vi.hoisted(() => ({
  retrieve: vi.fn(),
  generate: vi.fn(),
  download: vi.fn(),
  notify: { error: vi.fn(), info: vi.fn(), warning: vi.fn() },
  authState: { roles: ["office"] as string[] },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningInvoicesRetrieve: retrieve,
  getCommissioningInvoicesRetrieveQueryKey: (id: string) => ["invoice", id],
  getCommissioningOrdersOverviewListQueryKey: () => ["orders-overview"],
}));

// ``useRoles`` is real; it reads the roles of the logged-in user from here.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: authState.roles } }),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

vi.mock("@hooks/configuration/useTenantLanguageT", () => ({
  useTenantLanguageT: () => (key: string) => key,
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify,
}));

vi.mock("../generateInvoicePDF", () => ({
  generateAndUploadInvoicePDF: generate,
}));

vi.mock("../pdfDownload", () => ({
  downloadInvoiceDocument: download,
  invoicePdfFilename: () => "invoice.pdf",
}));

import InvoicePDFButton from "../InvoicePDFButton";

const stored = {
  id: "inv-1",
  is_finalized: true,
  file: "https://media.test/invoice.pdf",
  xml_file: "https://media.test/invoice.xml",
};
const withoutFile = { ...stored, file: null, xml_file: null };

function renderButton() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <InvoicePDFButton invoiceId="inv-1" />
    </QueryClientProvider>,
  );
  return { invalidate };
}

const click = () =>
  userEvent.click(
    screen.getByRole("button", { name: "commissioning.download_zugferd" }),
  );

const agree = async () =>
  userEvent.click(
    await screen.findByRole("button", {
      name: "commissioning.invoice_pdf_missing_create",
    }),
  );

beforeEach(() => {
  vi.clearAllMocks();
  authState.roles = ["office"];
  download.mockResolvedValue(false);
  generate.mockResolvedValue(undefined);
});

describe("InvoicePDFButton", () => {
  it("downloads the stored PDF without making one", async () => {
    retrieve.mockResolvedValue(stored);
    renderButton();

    await click();

    await waitFor(() =>
      expect(download).toHaveBeenCalledWith(
        "inv-1",
        stored.file,
        true,
        "invoice.pdf",
      ),
    );
    expect(generate).not.toHaveBeenCalled();
  });

  it("makes the missing PDF of a finalized invoice once the office agrees, then downloads it", async () => {
    retrieve.mockResolvedValueOnce(withoutFile).mockResolvedValueOnce(stored);
    const { invalidate } = renderButton();

    await click();
    expect(
      await screen.findByText("commissioning.invoice_pdf_missing_text"),
    ).toBeInTheDocument();
    expect(generate).not.toHaveBeenCalled();
    await agree();

    await waitFor(() => expect(download).toHaveBeenCalledTimes(1));
    expect(generate).toHaveBeenCalledTimes(1);
    expect(generate.mock.calls[0]![0]).toBe("inv-1");
    expect(download.mock.calls[0]![1]).toBe(stored.file);
    // The rows' "sent" marks changed with the upload.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["orders-overview"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["invoice", "inv-1"] });
  });

  it("makes and sends nothing when the office declines", async () => {
    retrieve.mockResolvedValue(withoutFile);
    renderButton();

    await click();
    await userEvent.click(
      await screen.findByRole("button", { name: "common.cancel" }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "commissioning.download_zugferd" }),
      ).toBeEnabled(),
    );
    expect(generate).not.toHaveBeenCalled();
    expect(download).not.toHaveBeenCalled();
    expect(notify.error).not.toHaveBeenCalled();
  });

  it("makes nothing for a customer, who is told the PDF is missing", async () => {
    authState.roles = ["customer"];
    retrieve.mockResolvedValue(withoutFile);
    renderButton();

    await click();

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith(
        "commissioning.pdf_not_available",
      ),
    );
    expect(generate).not.toHaveBeenCalled();
    expect(download).not.toHaveBeenCalled();
  });

  it("makes nothing for an invoice that isn't finalized", async () => {
    retrieve.mockResolvedValue({ ...withoutFile, is_finalized: false });
    renderButton();

    await click();

    await waitFor(() => expect(notify.error).toHaveBeenCalledTimes(1));
    expect(generate).not.toHaveBeenCalled();
  });

  it("reports a PDF that couldn't be made and downloads nothing", async () => {
    retrieve.mockResolvedValue(withoutFile);
    generate.mockRejectedValue(new Error("Please reload the page."));
    renderButton();

    await click();
    await agree();

    await waitFor(() => expect(notify.error).toHaveBeenCalledTimes(1));
    expect(notify.error).toHaveBeenCalledWith("Please reload the page.");
    expect(download).not.toHaveBeenCalled();
  });
});
