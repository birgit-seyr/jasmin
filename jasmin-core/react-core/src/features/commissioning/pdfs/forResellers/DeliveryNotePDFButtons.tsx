import { useQueryClient } from "@tanstack/react-query";
import { Button, type ButtonProps } from "antd";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningDeliveryNotesRetrieve,
  getCommissioningDeliveryNotesRetrieveQueryKey,
  getCommissioningOrdersOverviewListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import { useRoles } from "@shared/auth";
import { useTenant } from "@hooks/configuration/useTenant";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { downloadBlob, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { deliveryNotePdfFilename, openStoredPdf } from "./pdfDownload";

/**
 * Lightweight button that opens a delivery note's stored PDF.
 *
 * It does no work until the user clicks, so a table can put one in every row
 * without a request per delivery note.
 *
 * For the office it also makes and stores the PDF of a finalized delivery note
 * that has none; a customer's click only ever reads.
 */
interface DeliveryNotePDFButtonsProps {
  deliveryNoteId: string | null;
  buttonText?: string;
  buttonSize?: "small" | "medium" | "large";
  /** Override the AntD button type (defaults to "primary"). */
  buttonType?: ButtonProps["type"];
  /** Optional leading icon; pass buttonText="" for an icon-only button. */
  icon?: ReactNode;
  className?: string;
  /**
   * Accessible name used only in icon-only mode (`buttonText=""`). When a
   * visible `buttonText` is present it already names the button, so this is
   * ignored.
   */
  ariaLabel?: string;
}

export default function DeliveryNotePDFButtons({
  deliveryNoteId,
  buttonText,
  buttonSize = "medium",
  buttonType = "primary",
  icon,
  className,
  ariaLabel,
}: DeliveryNotePDFButtonsProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { tenant, getSetting, logoUrl, bioLogoUrl } = useTenant();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  const [loading, setLoading] = useState(false);

  const handlePDFDownload = async () => {
    if (!deliveryNoteId) return;
    setLoading(true);
    try {
      let deliveryNote = await commissioningDeliveryNotesRetrieve(deliveryNoteId);
      // The PDF is made in this browser right after finalizing. When that
      // never finished, the office's click makes it.
      const makesPdf =
        !deliveryNote.file && deliveryNote.is_finalized && isOffice;
      if (makesPdf) {
        const { generateAndUploadDeliveryNotePDF } =
          await import("./generateDeliveryNotePDF");
        await generateAndUploadDeliveryNotePDF(
          deliveryNoteId,
          tenant,
          getSetting,
          logoUrl,
          bioLogoUrl,
        );
        deliveryNote = await commissioningDeliveryNotesRetrieve(deliveryNoteId);
        void queryClient.invalidateQueries({
          queryKey: getCommissioningDeliveryNotesRetrieveQueryKey(deliveryNoteId),
        });
        void queryClient.invalidateQueries({
          queryKey: getCommissioningOrdersOverviewListQueryKey(),
        });
      }
      if (!deliveryNote.file) {
        notify.error(t("commissioning.pdf_not_available"));
        return;
      }
      // Browsers open a tab only shortly after a click, and making the PDF can
      // take longer. A download needs no click.
      if (makesPdf && navigator.userActivation?.isActive === false) {
        // A lost connection rejects with the browser's own English text.
        const response = await fetch(deliveryNote.file).catch(() => null);
        // An error page is no PDF and must not be saved as one.
        if (!response?.ok) throw new Error(t("common.error_loading_data"));
        downloadBlob(
          await response.blob(),
          deliveryNotePdfFilename(
            tenantT,
            deliveryNote.prefix,
            deliveryNote.number,
          ),
        );
        return;
      }
      openStoredPdf(deliveryNote.file);
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.error_loading_data")));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Button
      type={buttonType}
      size={buttonSize}
      icon={icon}
      className={className}
      aria-label={
        buttonText
          ? undefined
          : (ariaLabel ?? t("commissioning.download_delivery_note"))
      }
      onClick={handlePDFDownload}
      loading={loading}
      disabled={!deliveryNoteId || loading}
    >
      {buttonText ?? t("commissioning.download_pdf")}
    </Button>
  );
}
