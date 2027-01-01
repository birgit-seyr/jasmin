/**
 * useDeliveryNoteDocuments: finalizing the delivery notes of the selected
 * orders on the Delivery notes and Orders pages, and storing their PDFs.
 *
 * The generated commissioning client and the PDF generator are the mocking
 * boundary; the hook runs inside a real QueryClient.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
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

const { notifyMock, loadTenantLanguageT, bulkFinalizeMock } = vi.hoisted(
  () => ({
    notifyMock: { warning: vi.fn() },
    loadTenantLanguageT: vi.fn(),
    bulkFinalizeMock: vi.fn(),
  }),
);

vi.mock("@shared/utils", () => ({ notify: notifyMock }));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: { tenant_language: "fr" } });
  return { useTenant: () => tenant };
});

vi.mock("@hooks/configuration/useTenantLanguageT", () => ({
  loadTenantLanguageT,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningBulkFinalizeDocumentsCreate: (...args: unknown[]) =>
    bulkFinalizeMock(...args),
  getCommissioningDeliveryNotesRetrieveQueryKey: (id: string) => [
    `/api/commissioning/delivery_notes/${id}/`,
  ],
}));

vi.mock(
  "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF",
  () => ({ generateAndUploadDeliveryNotePDF: vi.fn() }),
);

import { generateAndUploadDeliveryNotePDF } from "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF";
import { useDeliveryNoteDocuments } from "../useDeliveryNoteDocuments";

const FARM = { tenant_language: "fr" };

// One order's row in the finalize answer.
const RESULT = {
  order_id: "ord-1",
  order_number: "2026-031",
  delivery_note_id: "dn-1",
  delivery_note_number: "LS-2026-031",
  success: true,
};

function renderDocuments() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidateQueries = vi.spyOn(queryClient, "invalidateQueries");
  const invalidateData = vi.fn();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(
    () => useDeliveryNoteDocuments(invalidateData),
    { wrapper },
  );
  return { result, invalidateQueries, invalidateData };
}

beforeEach(() => {
  vi.mocked(generateAndUploadDeliveryNotePDF).mockReset();
  notifyMock.warning.mockReset();
  bulkFinalizeMock.mockReset().mockResolvedValue({ results: [] });
  loadTenantLanguageT.mockReset().mockResolvedValue((key: string) => key);
});

describe("useDeliveryNoteDocuments finalizing", () => {
  it("finalizes the delivery notes once the farm's language is loaded", async () => {
    const { result } = renderDocuments();

    await act(async () => {
      await result.current.finalizeDeliveryNotes({ ids: ["ord-1", "ord-2"] });
    });

    expect(loadTenantLanguageT).toHaveBeenCalledWith(FARM);
    expect(bulkFinalizeMock).toHaveBeenCalledWith({
      ids: ["ord-1", "ord-2"],
      model: "delivery_note",
    });
  });

  it("finalizes nothing while the farm's language can't be loaded", async () => {
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));
    const { result } = renderDocuments();

    await expect(
      result.current.finalizeDeliveryNotes({ ids: ["ord-1"] }),
    ).rejects.toThrow("no farm language");
    expect(bulkFinalizeMock).not.toHaveBeenCalled();
  });
});

describe("useDeliveryNoteDocuments PDFs", () => {
  it("reads the rows again, stores the PDFs of the delivery notes that finalized, then reads both again", async () => {
    const { result, invalidateQueries, invalidateData } = renderDocuments();

    await act(async () => {
      await result.current.handleDeliveryNotesFinalized({
        total_processed: 2,
        successful: 1,
        failed: 1,
        results: [
          { ...RESULT, delivery_note_id: "dn-1", success: true },
          { ...RESULT, delivery_note_id: "dn-2", success: false },
        ],
      });
    });

    const stored = vi
      .mocked(generateAndUploadDeliveryNotePDF)
      .mock.calls.map(([id, tenant]) => [id, tenant]);
    expect(stored).toEqual([["dn-1", FARM]]);
    // The PDF buttons read the stored file from the delivery note's query.
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: ["/api/commissioning/delivery_notes/dn-1/"],
    });
    expect(invalidateQueries).toHaveBeenCalledTimes(1);
    // The rows show as finalized while the PDFs are still being made.
    expect(invalidateData).toHaveBeenCalledTimes(2);
    const [beforePdfs, afterPdfs] = invalidateData.mock.invocationCallOrder;
    const [pdfMade] = vi.mocked(generateAndUploadDeliveryNotePDF).mock
      .invocationCallOrder;
    expect(beforePdfs).toBeLessThan(pdfMade!);
    expect(afterPdfs).toBeGreaterThan(pdfMade!);
    expect(notifyMock.warning).not.toHaveBeenCalled();
  });

  it("stores every PDF and says how many failed", async () => {
    vi.mocked(generateAndUploadDeliveryNotePDF).mockRejectedValueOnce(
      new Error("render failed"),
    );
    const { result, invalidateData } = renderDocuments();

    await act(async () => {
      await result.current.handleDeliveryNotesFinalized({
        total_processed: 2,
        successful: 2,
        failed: 0,
        results: [
          { ...RESULT, delivery_note_id: "dn-1" },
          { ...RESULT, delivery_note_id: "dn-2" },
        ],
      });
    });

    expect(generateAndUploadDeliveryNotePDF).toHaveBeenCalledTimes(2);
    expect(notifyMock.warning).toHaveBeenCalledTimes(1);
    expect(notifyMock.warning).toHaveBeenCalledWith(
      "commissioning.pdf_generation_failed",
    );
    expect(invalidateData).toHaveBeenCalledTimes(2);
  });

  it("names the delivery notes whose PDF is being made until the rows were read again, also when one fails", async () => {
    let failPdf: (reason: Error) => void = () => {};
    vi.mocked(generateAndUploadDeliveryNotePDF).mockReturnValueOnce(
      new Promise<void>((_resolve, reject) => {
        failPdf = reject;
      }),
    );
    const { result, invalidateData } = renderDocuments();
    let rowsRead: () => void = () => {};
    invalidateData.mockReturnValueOnce(undefined).mockReturnValueOnce(
      new Promise<void>((resolve) => {
        rowsRead = resolve;
      }),
    );
    expect(result.current.storingDocumentIds).toEqual([]);

    let finished: Promise<void> = Promise.resolve();
    await act(async () => {
      finished = result.current.handleDeliveryNotesFinalized({
        total_processed: 1,
        successful: 1,
        failed: 0,
        results: [RESULT],
      });
    });
    expect(result.current.storingDocumentIds).toEqual(["dn-1"]);

    await act(async () => failPdf(new Error("render failed")));
    expect(invalidateData).toHaveBeenCalledTimes(2);
    expect(result.current.storingDocumentIds).toEqual(["dn-1"]);

    await act(async () => {
      rowsRead();
      await finished;
    });
    expect(result.current.storingDocumentIds).toEqual([]);
  });
});
