import { loadTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { commissioningDeliveryNotesRetrieve } from "@shared/api/generated/commissioning/commissioning";
import axiosService from "@shared/services/api";
import { deliveryNotePdfFilename } from "./pdfDownload";
import { buildResellerPdfContext } from "./resellerPdfContext";
import { buildDeliveryNotePdfData } from "./resellerPdfData";

/** The PDFs being made right now, by delivery note id. */
const runningByDeliveryNoteId = new Map<string, Promise<void>>();

/**
 * Standalone function to generate delivery note PDF and upload to the
 * backend. Called after finalization succeeds, and by the download button of
 * a delivery note whose PDF is missing.
 *
 * A second call for a delivery note whose PDF is still being made waits for
 * that one: an upload replaces the stored file, so two at once would overwrite
 * each other's.
 *
 * Lazy-loading note: ``@react-pdf/renderer`` and the
 * ``DeliveryNotePDF`` document component are dynamic-imported inside
 * ``makeAndUpload``. The exported file therefore does NOT carry
 * @react-pdf at parse time — consumers that only import this helper
 * keep the ~450 kB gzip PDF chunk out of their eager bundle.
 */
export function generateAndUploadDeliveryNotePDF(
  ...args: Parameters<typeof makeAndUpload>
): Promise<void> {
  const [deliveryNoteId] = args;
  const running = runningByDeliveryNoteId.get(deliveryNoteId);
  if (running) return running;
  // Removed after a failure too, so that a later call tries again.
  const started = makeAndUpload(...args).finally(() =>
    runningByDeliveryNoteId.delete(deliveryNoteId),
  );
  runningByDeliveryNoteId.set(deliveryNoteId, started);
  return started;
}

async function makeAndUpload(
  deliveryNoteId: string,
  tenant: Record<string, unknown> | null,
  getSetting: (key: string) => unknown,
  logoUrl: string | null | undefined,
  bioLogoUrl?: string | null,
): Promise<void> {
  const deliveryNoteData = await commissioningDeliveryNotesRetrieve(deliveryNoteId);

  // Skip if already has stored file
  if (deliveryNoteData.file) return;

  const t = await loadTenantLanguageT(tenant);
  const { tenantSettings, footerSettings, currencySymbol, lineSettings } =
    await buildResellerPdfContext({
      tenant,
      getSetting,
      logoUrl,
      bioLogoUrl,
      docType: "delivery_note",
    });

  const deliveryNotePdfData = buildDeliveryNotePdfData(deliveryNoteData);
  const dateFormat = (getSetting("date_format") as string) || "DD.MM.YYYY";

  // LAZY IMPORTS — see generateInvoicePDF.tsx docstring for rationale.
  const [{ pdf }, { default: DeliveryNotePDF }] = await Promise.all([
    import("@react-pdf/renderer"),
    import("./DeliveryNotePDF"),
  ]);

  const pdfDocument = (
    <DeliveryNotePDF
      data={deliveryNotePdfData}
      t={t}
      footerSettings={footerSettings}
      lineSettings={lineSettings}
      tenantSettings={tenantSettings}
      currencySymbol={currencySymbol}
      dateFormat={dateFormat}
    />
  );

  const { prefix, delivery_note_number } = deliveryNotePdfData.deliveryNote;
  const fileName = deliveryNotePdfFilename(t, prefix, delivery_note_number);

  const pdfBlob = await pdf(pdfDocument).toBlob();

  const formData = new FormData();
  formData.append("file", pdfBlob, fileName);
  await axiosService.post(
    `/api/commissioning/delivery_notes/${deliveryNoteId}/upload_pdf/`,
    formData,
    { headers: { "Content-Type": "multipart/form-data" } },
  );
}
