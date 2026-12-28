import { useQueryClient } from "@tanstack/react-query";
import { Button, type ButtonProps, Modal } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningInvoicesRetrieve,
  getCommissioningInvoicesRetrieveQueryKey,
  getCommissioningOrdersOverviewListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import { useRoles } from "@shared/auth";
import { DownloadIcon } from "@shared/icons";
import { useTenant } from "@hooks/configuration/useTenant";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { downloadInvoiceDocument, invoicePdfFilename } from "./pdfDownload";

/**
 * Lightweight download button for a finalized invoice or storno: its e-PDF,
 * the stored PDF with the invoice's XML embedded (see
 * ``downloadInvoiceDocument`` for when the stored PDF opens instead).
 *
 * It does no work until the user clicks, so a table can put one in every row
 * without a request per invoice.
 *
 * For the office it also offers to make and store the PDF of a finalized
 * invoice that has none; a customer's click only ever reads.
 */
interface InvoicePDFButtonProps {
  invoiceId: string | null;
  /** Pass "" for an icon-only button, named by ``ariaLabel``. */
  buttonText?: string;
  buttonSize?: "small" | "medium" | "large";
  buttonType?: ButtonProps["type"];
  className?: string;
  ariaLabel?: string;
}

export default function InvoicePDFButton({
  invoiceId,
  buttonText,
  buttonSize = "medium",
  buttonType = "primary",
  className,
  ariaLabel,
}: InvoicePDFButtonProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { tenant, getSetting, logoUrl, bioLogoUrl } = useTenant();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  const [modal, confirmHolder] = Modal.useModal();
  const [busy, setBusy] = useState(false);

  const handleDownload = async () => {
    if (!invoiceId) return;
    setBusy(true);
    try {
      let invoice = await commissioningInvoicesRetrieve(invoiceId);
      // The PDF is made in this browser right after finalizing. When that
      // never finished, the office's download makes it. Storing it also sends
      // an invoice that never went out, so the office is asked first.
      if (!invoice.file && invoice.is_finalized && isOffice) {
        const agreed = await modal.confirm({
          title: t("commissioning.invoice_pdf_missing_title"),
          content: t("commissioning.invoice_pdf_missing_text"),
          okText: t("commissioning.invoice_pdf_missing_create"),
          cancelText: t("common.cancel"),
        });
        if (!agreed) return;
        const { generateAndUploadInvoicePDF } =
          await import("./generateInvoicePDF");
        await generateAndUploadInvoicePDF(
          invoiceId,
          tenant,
          getSetting,
          logoUrl,
          bioLogoUrl,
        );
        invoice = await commissioningInvoicesRetrieve(invoiceId);
        void queryClient.invalidateQueries({
          queryKey: getCommissioningInvoicesRetrieveQueryKey(invoiceId),
        });
        void queryClient.invalidateQueries({
          queryKey: getCommissioningOrdersOverviewListQueryKey(),
        });
      }
      if (!invoice.file) {
        notify.error(t("commissioning.pdf_not_available"));
        return;
      }
      const fellBack = await downloadInvoiceDocument(
        invoiceId,
        invoice.file,
        !!invoice.xml_file,
        invoicePdfFilename(tenantT, invoice.prefix, invoice.number, invoice.document_type),
      );
      if (fellBack) notify.warning(t("commissioning.e_pdf_fallback"));
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.error_loading_data")));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {confirmHolder}
      <Button
        type={buttonType}
        size={buttonSize}
        className={className}
        aria-label={buttonText === "" ? ariaLabel : undefined}
        onClick={handleDownload}
        loading={busy}
        disabled={!invoiceId || busy}
        icon={<DownloadIcon />}
      >
        {buttonText ?? t("commissioning.download_zugferd")}
      </Button>
    </>
  );
}
