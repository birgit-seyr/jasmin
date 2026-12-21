import { Button } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { commissioningInvoicesRetrieve } from "@shared/api/generated/commissioning/commissioning";
import { DownloadIcon } from "@shared/icons";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { notify } from "@shared/utils";
import { getErrorMessage, readBlobErrorBody } from "@shared/utils/apiError";
import { downloadZugferd, invoicePdfFilename, openStoredPdf } from "./pdfDownload";

/**
 * Lightweight invoice download buttons.
 *
 * Unlike `InvoicePDFGenerator` (which fetches the invoice + builds a QR
 * code + converts the logo on mount so it can show a `<PDFViewer>` in
 * `viewMode`), this component does NO work until the user actually clicks
 * a button. Use it inside table rows / lists where each row would
 * otherwise trigger its own per-invoice request.
 *
 * Renders two buttons:
 *   - "PDF"     → opens the already-stored file URL in a new tab
 *   - "e-PDF"   → downloads the ZUGFeRD e-invoice PDF the server keeps
 */
interface InvoicePDFButtonsProps {
  invoiceId: string | null;
  buttonText?: string;
  buttonSize?: "small" | "middle" | "large";
}

export default function InvoicePDFButtons({
  invoiceId,
  buttonText,
  buttonSize = "middle",
}: InvoicePDFButtonsProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const [busy, setBusy] = useState<"none" | "pdf" | "zugferd">("none");

  const handlePDFDownload = async () => {
    if (!invoiceId) return;
    setBusy("pdf");
    try {
      const invoice = await commissioningInvoicesRetrieve(invoiceId);
      if (!invoice.file) {
        notify.error(t("commissioning.pdf_not_available"));
        return;
      }
      openStoredPdf(invoice.file);
    } catch {
      notify.error(t("common.error_loading_data"));
    } finally {
      setBusy("none");
    }
  };

  const handleZUGFeRDDownload = async () => {
    if (!invoiceId) return;
    setBusy("zugferd");
    try {
      const invoice = await commissioningInvoicesRetrieve(invoiceId);
      if (!invoice.file || !invoice.xml_file) {
        notify.error(t("commissioning.zugferd_not_available"));
        return;
      }

      await downloadZugferd(
        invoiceId,
        invoicePdfFilename(tenantT, invoice.prefix, invoice.number, invoice.document_type),
      );
    } catch (error) {
      notify.error(
        getErrorMessage(await readBlobErrorBody(error), t("common.error_loading_data")),
      );
    } finally {
      setBusy("none");
    }
  };

  const disabled = !invoiceId || busy !== "none";

  return (
    <div style={{ display: "flex", gap: 8 }}>
      <Button
        type="primary"
        size={buttonSize}
        onClick={handlePDFDownload}
        loading={busy === "pdf"}
        disabled={disabled}
        icon={<DownloadIcon />}
      >
        {buttonText || t("commissioning.download_pdf")}
      </Button>
      <Button
        type="primary"
        size={buttonSize}
        onClick={handleZUGFeRDDownload}
        loading={busy === "zugferd"}
        disabled={disabled}
        icon={<DownloadIcon />}
      >
        {t("commissioning.download_zugferd")}
      </Button>
    </div>
  );
}
