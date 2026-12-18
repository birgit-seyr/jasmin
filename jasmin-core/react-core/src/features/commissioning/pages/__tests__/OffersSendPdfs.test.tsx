/**
 * Offers page: the offer emails carry the PDFs the browser uploads, so those
 * are there before the emails are asked for, and no email goes without them.
 *
 * The page's own hooks and the send dialog are real; the generated API client
 * and the PDF builder are the mocking boundary.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { uploadPdfs, sendEmails, notifyMock } = vi.hoisted(() => ({
  uploadPdfs: vi.fn(),
  sendEmails: vi.fn(),
  notifyMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));

vi.mock("@shared/utils/notify", () => ({ default: notifyMock }));

vi.mock("@features/commissioning/pdfs/forResellers/generateOfferPDF", () => ({
  generateAndUploadOfferPDFs: (...args: unknown[]) => uploadPdfs(...args),
}));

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
  const tenant = makeUseTenantMock({ tenant: { tenant_language: "fr" } });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

const IDLE_QUERY = { data: undefined, isFetching: false };
const OFFERS_QUERY = {
  data: [{ id: "offer-1", offer_group: "og-1", is_finalized: true }],
  isFetching: false,
};
const BISTRO = { id: "res-1", name: "Bistro Blau", sent: false, sent_at: null };
const CAFE = { id: "res-2", name: "Cafe Gruen", sent: false, sent_at: null };
const SENDING_STATUS_QUERY = { data: [BISTRO, CAFE], isFetching: false };

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningOffersList: (
    _params: unknown,
    options?: { query?: { enabled?: boolean } },
  ) => (options?.query?.enabled === false ? IDLE_QUERY : OFFERS_QUERY),
  getCommissioningOffersListQueryKey: () => ["/api/commissioning/offers/"],
  useCommissioningOfferSendingStatusList: (
    _params: unknown,
    options?: { query?: { enabled?: boolean } },
  ) => (options?.query?.enabled === false ? IDLE_QUERY : SENDING_STATUS_QUERY),
  getCommissioningOfferSendingStatusListQueryKey: () => [
    "/api/commissioning/offer_sending_status/",
  ],
  useCommissioningOfferGroupsList: () => ({
    data: [{ id: "og-1", number: 1, name: "Restaurants" }],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCommissioningShareArticlesList: () => ({
    data: [],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCommissioningCratesList: () => ({
    data: [],
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  commissioningCreateOffersCreate: vi.fn(),
  commissioningOffersCreate: vi.fn(),
  commissioningOffersPartialUpdate: vi.fn(),
  commissioningOffersDestroy: vi.fn(),
  commissioningBulkSendOffersViaEmailCreate: (...args: unknown[]) =>
    sendEmails(...args),
  commissioningBulkFinalizeCreate: vi.fn(),
  commissioningBulkCopyOffersToNextWeekCreate: vi.fn(),
  commissioningBulkCopyOffersToOfferGroupCreate: vi.fn(),
}));

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  tenantsSettingsUpdateCurrentSettingsUpdate: vi.fn(),
}));

vi.mock("@shared/selectors", () => ({
  WeekSelector: () => null,
}));

vi.mock("@features/commissioning/selectors/OfferGroupSelector", () => ({
  default: ({
    setSelectedOfferGroup,
  }: {
    setSelectedOfferGroup: (id: string) => void;
  }) => (
    <button type="button" onClick={() => setSelectedOfferGroup("og-1")}>
      pick Restaurants
    </button>
  ),
}));

vi.mock("@features/commissioning/components/AddShareArticleEntry", () => ({
  default: () => null,
}));

vi.mock("@features/commissioning/components/OfferSendingStatusTable", () => ({
  default: () => null,
}));

vi.mock("@shared/ui/JobProgressDrawer", () => ({
  JobProgressDrawer: () => null,
}));

vi.mock("@features/commissioning/pdfs/forResellers/OfferPDFGenerator", () => ({
  default: () => null,
}));

vi.mock("@shared/tables", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/tables")>()),
  EditableTable: () => null,
}));

import Offers from "../Offers";

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Offers />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function openSendDialog() {
  await userEvent.click(screen.getByRole("button", { name: "pick Restaurants" }));
  await userEvent.click(
    screen.getByRole("button", { name: /commissioning\.send_offers_via_email/ }),
  );
  return screen.findByRole("dialog");
}

beforeEach(() => {
  vi.clearAllMocks();
  uploadPdfs.mockResolvedValue(undefined);
  sendEmails.mockResolvedValue({ job_id: "job-7", kind: "offers", status: "queued" });
});

describe("Offers sending with PDFs", () => {
  it("uploads the PDFs of the chosen resellers before asking for their emails", async () => {
    renderPage();
    const dialog = await openSendDialog();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Cafe Gruen" }));
    await userEvent.click(
      within(dialog).getByRole("button", { name: /commissioning\.send \(1\)/ }),
    );

    await waitFor(() =>
      expect(sendEmails).toHaveBeenCalledWith(
        expect.objectContaining({ reseller_ids: ["res-1"], offer_group: "og-1" }),
      ),
    );
    expect(uploadPdfs).toHaveBeenCalledWith(
      expect.objectContaining({
        offerGroupId: "og-1",
        resellers: [BISTRO],
        tenant: { tenant_language: "fr" },
      }),
    );
    expect(uploadPdfs.mock.invocationCallOrder[0]).toBeLessThan(
      sendEmails.mock.invocationCallOrder[0]!,
    );
  });

  it("sends no email when a PDF can't be uploaded", async () => {
    uploadPdfs.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 400,
        data: { code: "validation_error", message: "The PDF is too large." },
      },
    });
    renderPage();
    const dialog = await openSendDialog();
    await userEvent.click(
      within(dialog).getByRole("button", { name: /commissioning\.send \(2\)/ }),
    );

    await waitFor(() =>
      expect(notifyMock.error).toHaveBeenCalledWith("The PDF is too large."),
    );
    expect(sendEmails).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  describe("while the PDFs are built", () => {
    let finishUpload: () => void;

    beforeEach(() => {
      uploadPdfs.mockReturnValue(
        new Promise<void>((resolve) => {
          finishUpload = resolve;
        }),
      );
    });

    async function startSending() {
      const page = renderPage();
      const dialog = await openSendDialog();
      expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
      await userEvent.click(
        within(dialog).getByRole("button", { name: /commissioning\.send \(2\)/ }),
      );
      return { page, dialog };
    }

    it("offers no way to close the dialog, as that wouldn't stop the emails", async () => {
      const { dialog } = await startSending();

      expect(
        within(dialog).queryByRole("button", { name: "Close" }),
      ).not.toBeInTheDocument();

      finishUpload();
      await waitFor(() => expect(sendEmails).toHaveBeenCalled());
    });

    it("sends no email once the page was left", async () => {
      const { page } = await startSending();

      page.unmount();
      finishUpload();

      await waitFor(() =>
        expect(notifyMock.error).toHaveBeenCalledWith(
          "commissioning.offers_not_sent_page_left",
        ),
      );
      expect(sendEmails).not.toHaveBeenCalled();
    });
  });
});
