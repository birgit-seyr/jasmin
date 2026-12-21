import { Button, type ButtonProps } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { commissioningInvoicesRetrieve } from "@shared/api/generated/commissioning/commissioning";
import { DownloadIcon } from "@shared/icons";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { downloadInvoiceDocument, invoicePdfFilename } from "./pdfDownload";

/**
 * Lightweight download button for a finalized invoice or storno: its e-PDF,
 * the stored PDF with the invoice's XML embedded (see
 * ``downloadInvoiceDocument`` for when the stored PDF opens instead).
 *
 * Unlike `InvoicePDFGenerator` (which fetches the invoice + builds a QR
 * code + converts the logo on mount so it can show a `<PDFViewer>` in
 * `viewMode`), this component does NO work until the user clicks. Use it
 * inside table rows / lists where each row would otherwise trigger its own
 * per-invoice request.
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
  const [busy, setBusy] = useState(false);

  const handleDownload = async () => {
    if (!invoiceId) return;
    setBusy(true);
    try {
      const invoice = await commissioningInvoicesRetrieve(invoiceId);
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
  );
}
