import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkFinalizeDocumentsCreate,
  getCommissioningDeliveryNotesRetrieveQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import type { BulkOperationResponse } from "@shared/api/generated/models";
// Imported from its own file, not the pdfs barrel, so a page using this hook
// doesn't load @react-pdf with it.
import { generateAndUploadDeliveryNotePDF } from "@features/commissioning/pdfs/forResellers/generateDeliveryNotePDF";
import { uploadPdfsWarningOnFailure } from "@features/commissioning/pdfs/forResellers/uploadPdfsWarningOnFailure";
import { useTenant } from "@hooks/index";
import { loadTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";

interface OrderIds {
  ids: string[];
}

/**
 * Finalizing the delivery notes of the selected orders, and storing the PDFs
 * of those that finalized.
 *
 * The request waits for the farm's language, which the PDFs are written in,
 * and isn't sent without it. ``refreshRows`` loads the page's rows again, and is
 * waited for where it returns a promise.
 *
 * ``storingDocumentIds`` are the delivery notes whose PDF is being made right
 * now: finalized already, and without a stored file only until this is through.
 */
export function useDeliveryNoteDocuments(refreshRows: () => unknown) {
  const { t } = useTranslation();
  const { getSetting, tenant, logoUrl, bioLogoUrl } = useTenant();
  const queryClient = useQueryClient();
  const [storingDocumentIds, setStoringDocumentIds] = useState<string[]>([]);

  const finalizeDeliveryNotes = useCallback(
    async ({ ids }: OrderIds) => {
      await loadTenantLanguageT(tenant);
      return commissioningBulkFinalizeDocumentsCreate({
        ids,
        model: "delivery_note",
      });
    },
    [tenant],
  );

  const handleDeliveryNotesFinalized = useCallback(
    async ({ results }: BulkOperationResponse) => {
      const deliveryNoteIds = results.flatMap((r) =>
        r.success ? [r.delivery_note_id] : [],
      );
      setStoringDocumentIds((ids) => [...ids, ...deliveryNoteIds]);
      try {
        // The rows show the new state while the PDFs are still being made.
        void refreshRows();
        await uploadPdfsWarningOnFailure(
          deliveryNoteIds.map(
            (id) => () =>
              generateAndUploadDeliveryNotePDF(
                id,
                tenant,
                getSetting,
                logoUrl,
                bioLogoUrl,
              ),
          ),
          t,
        );
        // The PDF buttons read a delivery note's stored file from its own query.
        await Promise.all(
          deliveryNoteIds.map((id) =>
            queryClient.invalidateQueries({
              queryKey: getCommissioningDeliveryNotesRetrieveQueryKey(id),
            }),
          ),
        );
        // The rows say whether each PDF is stored before the ids are let go.
        await refreshRows();
      } finally {
        setStoringDocumentIds((ids) =>
          ids.filter((id) => !deliveryNoteIds.includes(id)),
        );
      }
    },
    [t, tenant, getSetting, logoUrl, bioLogoUrl, queryClient, refreshRows],
  );

  return {
    finalizeDeliveryNotes,
    handleDeliveryNotesFinalized,
    storingDocumentIds,
  };
}
