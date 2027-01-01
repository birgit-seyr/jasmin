/**
 * DeliveryNotePDFButtons: opens a delivery note's stored PDF, and for the
 * office makes the PDF first when a finalized delivery note has none.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { retrieve, generate, open, download, notify, authState } = vi.hoisted(
  () => ({
    retrieve: vi.fn(),
    generate: vi.fn(),
    open: vi.fn(),
    download: vi.fn(),
    notify: { error: vi.fn(), info: vi.fn(), warning: vi.fn() },
    authState: { roles: ["office"] as string[] },
  }),
);

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningDeliveryNotesRetrieve: retrieve,
  getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [
    "delivery-note",
    id,
  ],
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
  useTenantLanguageT: () => (key: string) => `farm:${key}`,
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify,
  downloadBlob: download,
  openStoredPdf: open,
}));

vi.mock("../generateDeliveryNotePDF", () => ({
  generateAndUploadDeliveryNotePDF: generate,
}));

import DeliveryNotePDFButtons from "../DeliveryNotePDFButtons";

const stored = {
  id: "dn-1",
  prefix: "LS",
  number: 31,
  is_finalized: true,
  file: "https://media.test/delivery-note.pdf",
};
const withoutFile = { ...stored, file: null };

function renderButton() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <DeliveryNotePDFButtons deliveryNoteId="dn-1" />
    </QueryClientProvider>,
  );
  return { invalidate };
}

const click = () => userEvent.click(screen.getByRole("button"));

/** Whether the browser still counts the click; jsdom lacks the property. */
function setUserActivation(isActive: boolean) {
  Object.defineProperty(navigator, "userActivation", {
    configurable: true,
    value: { isActive },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  authState.roles = ["office"];
  retrieve.mockReset();
  generate.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "userActivation");
});

describe("DeliveryNotePDFButtons", () => {
  it("opens the stored PDF without making one", async () => {
    // A tab for a stored PDF is never replaced by a download.
    setUserActivation(false);
    retrieve.mockResolvedValue(stored);
    renderButton();

    await click();

    await waitFor(() => expect(open).toHaveBeenCalledWith(stored.file));
    expect(generate).not.toHaveBeenCalled();
    expect(download).not.toHaveBeenCalled();
  });

  it.each([
    ["the browser still counts the click", () => setUserActivation(true)],
    ["the browser doesn't say whether it does", () => {}],
  ])("makes the missing PDF for the office and opens it while %s", async (_case, arrange) => {
    arrange();
    retrieve.mockResolvedValueOnce(withoutFile).mockResolvedValueOnce(stored);
    const { invalidate } = renderButton();

    await click();

    await waitFor(() => expect(open).toHaveBeenCalledWith(stored.file));
    expect(generate).toHaveBeenCalledTimes(1);
    expect(generate.mock.calls[0]![0]).toBe("dn-1");
    expect(download).not.toHaveBeenCalled();
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ["delivery-note", "dn-1"],
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["orders-overview"] });
  });

  it("downloads the PDF it made once the browser would block a new tab", async () => {
    setUserActivation(false);
    const pdf = new Blob(["pdf"]);
    const fetchFile = vi
      .fn()
      .mockResolvedValue({ ok: true, blob: () => Promise.resolve(pdf) });
    vi.stubGlobal("fetch", fetchFile);
    retrieve.mockResolvedValueOnce(withoutFile).mockResolvedValueOnce(stored);
    renderButton();

    await click();

    await waitFor(() =>
      expect(download).toHaveBeenCalledWith(
        pdf,
        "farm:commissioning.delivery_note-LS-31.pdf",
      ),
    );
    expect(fetchFile).toHaveBeenCalledWith(stored.file);
    expect(open).not.toHaveBeenCalled();
  });

  it.each([
    ["an error page", () => Promise.resolve({ ok: false, status: 502 })],
    ["a lost connection", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("saves nothing and says so in its own words on %s", async (_case, answer) => {
    setUserActivation(false);
    vi.stubGlobal("fetch", vi.fn(answer));
    retrieve.mockResolvedValueOnce(withoutFile).mockResolvedValueOnce(stored);
    renderButton();

    await click();

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith("common.error_loading_data"),
    );
    expect(download).not.toHaveBeenCalled();
  });

  it("takes no second click while the PDF is being made", async () => {
    let finish = () => {};
    generate.mockReturnValue(
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
    );
    retrieve.mockResolvedValueOnce(withoutFile).mockResolvedValue(stored);
    renderButton();

    await click();
    await waitFor(() => expect(generate).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("button")).toBeDisabled();
    await click();
    finish();

    await waitFor(() => expect(open).toHaveBeenCalledTimes(1));
    expect(generate).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a customer", ["customer"], withoutFile],
    ["a draft", ["office"], { ...withoutFile, is_finalized: false }],
  ])("makes nothing for %s and says the PDF is missing", async (_case, roles, note) => {
    authState.roles = roles;
    retrieve.mockResolvedValue(note);
    renderButton();

    await click();

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith(
        "commissioning.pdf_not_available",
      ),
    );
    expect(generate).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
  });

  it("reports a PDF that couldn't be made and can be clicked again", async () => {
    retrieve.mockResolvedValue(withoutFile);
    generate.mockRejectedValue(new Error("Please reload the page."));
    renderButton();

    await click();

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith("Please reload the page."),
    );
    await waitFor(() => expect(screen.getByRole("button")).toBeEnabled());
    expect(open).not.toHaveBeenCalled();
  });
});
