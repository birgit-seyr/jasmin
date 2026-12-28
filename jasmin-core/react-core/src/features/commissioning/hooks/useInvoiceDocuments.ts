import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkCreateDocumentsFromOrdersCreate,
  commissioningBulkCreateSummaryInvoiceFromOrdersCreate,
  commissioningBulkFinalizeDocumentsCreate,
  getCommissioningDeliveryNotesRetrieveQueryKey,
  getCommissioningInvoicesRetrieveQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  BulkCreateSummaryInvoiceResponse,
  BulkOperationResponse,
  CombinedOrderOverview,
} from "@shared/api/generated/models";
// Imported from their own files, not the pdfs barrel, so a page using this
// hook doesn't load @react-pdf with it.
import { generateAndUploadDeliveryNotePDF } from "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF";
import { generateAndUploadInvoicePDF } from "@features/commissioning/pdfs/forResellers/generateInvoicePDF";
import { uploadPdfsWarningOnFailure } from "@features/commissioning/pdfs/forResellers/uploadPdfsWarningOnFailure";
import { useTenant } from "@hooks/index";
import { loadTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";

interface OrderIds {
  ids: string[];
}

/**
 * Creating and finalizing the invoices of the selected orders, and storing the
 * PDFs of what that finalized. An invoice finalizes the delivery notes it is
 * made from already when it is created, so their PDFs are stored then.
 *
 * Each request waits for the farm's language, which the PDFs are written in,
 * and isn't sent without it.
 *
 * ``orders`` are the page's rows: they name all delivery notes of a summary
 * invoice, where the answer to finalizing it names one. ``refreshRows``
 * loads them again, and is waited for where it returns a promise.
 *
 * ``storingInvoiceIds`` are the invoices whose PDF is being made right now:
 * finalized already, and without a stored file only until this is through.
 */
export function useInvoiceDocuments(
  orders: CombinedOrderOverview[],
  refreshRows: () => unknown,
) {
  const { t } = useTranslation();
  const { getSetting, tenant, logoUrl, bioLogoUrl } = useTenant();
  const queryClient = useQueryClient();
  const [storingInvoiceIds, setStoringInvoiceIds] = useState<string[]>([]);

  const createInvoices = useCallback(
    async ({ ids }: OrderIds) => {
      await loadTenantLanguageT(tenant);
      return commissioningBulkCreateDocumentsFromOrdersCreate({
        ids,
        model: "invoice",
      });
    },
    [tenant],
  );

  const createSummaryInvoice = useCallback(
    async ({ ids }: OrderIds) => {
      await loadTenantLanguageT(tenant);
      return commissioningBulkCreateSummaryInvoiceFromOrdersCreate({ ids });
    },
    [tenant],
  );

  const finalizeInvoices = useCallback(
    async ({ ids }: OrderIds) => {
      await loadTenantLanguageT(tenant);
      return commissioningBulkFinalizeDocumentsCreate({ ids, model: "invoice" });
    },
    [tenant],
  );

  // A document that already has its PDF keeps it. The invoices come first:
  // storing one also emails it, and this page can't do it again later.
  const storePdfs = useCallback(
    async (deliveryNoteIds: string[], invoiceIds: string[]) => {
      if (invoiceIds.length > 0) {
        setStoringInvoiceIds((ids) => [...ids, ...invoiceIds]);
      }
      try {
        // The rows show the new state while the PDFs are still being made.
        void refreshRows();
        await uploadPdfsWarningOnFailure(
          [
            ...invoiceIds.map(
              (id) => () =>
                generateAndUploadInvoicePDF(
                  id,
                  tenant,
                  getSetting,
                  logoUrl,
                  bioLogoUrl,
                ),
            ),
            ...deliveryNoteIds.map(
              (id) => () =>
                generateAndUploadDeliveryNotePDF(
                  id,
                  tenant,
                  getSetting,
                  logoUrl,
                  bioLogoUrl,
                ),
            ),
          ],
          t,
        );
        // The PDF buttons read a document's stored file from its own query.
        await Promise.all([
          ...invoiceIds.map((id) =>
            queryClient.invalidateQueries({
              queryKey: getCommissioningInvoicesRetrieveQueryKey(id),
            }),
          ),
          ...deliveryNoteIds.map((id) =>
            queryClient.invalidateQueries({
              queryKey: getCommissioningDeliveryNotesRetrieveQueryKey(id),
            }),
          ),
        ]);
        // The rows say whether each PDF is stored before the ids are let go.
        await refreshRows();
      } finally {
        if (invoiceIds.length > 0) {
          setStoringInvoiceIds((ids) =>
            ids.filter((id) => !invoiceIds.includes(id)),
          );
        }
      }
    },
    [t, tenant, getSetting, logoUrl, bioLogoUrl, queryClient, refreshRows],
  );

  const handleInvoicesCreated = useCallback(
    ({ results }: BulkOperationResponse) =>
      storePdfs(
        results.flatMap((r) => (r.success ? [r.delivery_note_id] : [])),
        [],
      ),
    [storePdfs],
  );

  const handleSummaryInvoiceCreated = useCallback(
    ({ included_orders }: BulkCreateSummaryInvoiceResponse) =>
      storePdfs(
        included_orders.map((order) => String(order.delivery_note_id)),
        [],
      ),
    [storePdfs],
  );

  const handleInvoicesFinalized = useCallback(
    ({ results }: BulkOperationResponse) => {
      const finalized = results.filter((r) => r.success);
      const invoiceIds = finalized.flatMap((r) =>
        r.invoice_id ? [r.invoice_id] : [],
      );
      const deliveryNoteIds = new Set([
        ...finalized.map((r) => r.delivery_note_id),
        ...orders.flatMap((order) =>
          order.delivery_note_id &&
          order.invoice_id &&
          invoiceIds.includes(order.invoice_id)
            ? [order.delivery_note_id]
            : [],
        ),
      ]);
      return storePdfs([...deliveryNoteIds], invoiceIds);
    },
    [orders, storePdfs],
  );

  return {
    createInvoices,
    createSummaryInvoice,
    finalizeInvoices,
    handleInvoicesCreated,
    handleSummaryInvoiceCreated,
    handleInvoicesFinalized,
    storingInvoiceIds,
  };
}
