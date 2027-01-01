import { useMemo, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { CombinedOrderOverview } from "@shared/api/generated/models";
import { DownloadIcon, FinalizedIcon } from "@shared/icons";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { StatusTag, ToolTipIcon } from "@shared/ui";
import { useCurrency, useDateFormat } from "@hooks/index";
import OpenResellerButton from "@features/commissioning/components/OpenResellerButton";
import DeliveryNotePDFButtons from "@features/commissioning/pdfs/forResellers/DeliveryNotePDFButtons";
import InvoicePDFButton from "@features/commissioning/pdfs/forResellers/InvoicePDFButton";

type DocumentOverviewRow = CombinedOrderOverview & TableRecord;
type DocumentColumn = EditableColumnConfig<DocumentOverviewRow>;

interface ResellerDocumentColumnsOptions {
  /** Puts a download button for the delivery note's stored PDF beside its number. */
  withDeliveryNoteDownload?: boolean;
  /** Puts a download button for a finalized invoice's e-PDF beside its number. */
  withInvoiceDownload?: boolean;
  /** The documents whose PDF is being made right now, which isn't missing. */
  storingDocumentIds?: readonly string[];
}

// Shown, sorted, never edited: a row's save leaves these out.
const DISPLAY_ONLY = { readOnly: true, disabled: true, sortable: true } as const;

// One array for every render, which keeps the columns memoized.
const NO_DOCUMENTS: readonly string[] = [];

/**
 * The order overview's columns that the delivery-note, invoice and payment
 * pages share: the reseller, each document's date and number, the net total,
 * and whether the document went to the reseller or to accounting. A page lists
 * the ones it needs.
 */
export const useResellerDocumentColumns = ({
  withDeliveryNoteDownload = false,
  withInvoiceDownload = false,
  storingDocumentIds = NO_DOCUMENTS,
}: ResellerDocumentColumnsOptions = {}) => {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { formatCurrency } = useCurrency();

  return useMemo(() => {
    const dateColumn = (
      dataIndex: "order_date" | "delivery_note_date" | "invoice_date",
      title: string,
    ): DocumentColumn => ({
      title,
      dataIndex,
      key: dataIndex,
      inputType: "date",
      width: "10em",
      align: "center",
      ...DISPLAY_ONLY,
      render: (_: unknown, record) => formatDate(record[dataIndex]),
    });

    const numberColumn = (
      dataIndex: "order_number" | "delivery_note_number" | "invoice_number",
      title: string,
      renderCell: (record: DocumentOverviewRow) => ReactNode,
    ): DocumentColumn => ({
      title,
      dataIndex,
      key: dataIndex,
      inputType: "text",
      width: "12em",
      align: "left",
      ...DISPLAY_ONLY,
      render: (_: unknown, record) => renderCell(record),
    });

    // A document that isn't finalized yet carries a provisional number.
    const numberWithMark = (number: string | null, isFinalized: boolean) => (
      <>
        {isFinalized ? (
          <>
            <FinalizedIcon className="icon-check-success" />
            <span className="sr-only">{t("commissioning.finalized")}</span>
          </>
        ) : (
          <span className="sr-only">{t("commissioning.not_finalized")}</span>
        )}
        {number}
      </>
    );

    // For a finalized document. A row without the field, from an older server,
    // says nothing about the PDF.
    const pdfMissingMark = (
      documentId: string | null,
      hasFile: boolean | undefined,
      tag: string,
      hint: string,
    ) =>
      hasFile === false &&
      !(documentId && storingDocumentIds.includes(documentId)) && (
        <>
          <StatusTag state="failed" variant="filled">
            {tag}
          </StatusTag>
          <ToolTipIcon title={hint} />
        </>
      );

    const sentColumn = (
      dataIndex:
        | "delivery_note_has_been_sent_to_reseller"
        | "invoice_has_been_sent_to_reseller"
        | "invoice_has_been_sent_to_accounting",
      title: ReactNode,
    ): DocumentColumn => ({
      title,
      dataIndex,
      key: dataIndex,
      inputType: "checkbox",
      ...DISPLAY_ONLY,
    });

    const sumNetto: DocumentColumn = {
      title: t("commissioning.invoice_total_amount_netto"),
      dataIndex: "sum_netto",
      key: "sum_netto",
      inputType: "decimal2",
      width: "8em",
      align: "right",
      ...DISPLAY_ONLY,
      render: (_: unknown, record) =>
        formatCurrency(parseFloat(record.sum_netto || "0")),
    };

    const resellerName: DocumentColumn = {
      title: t("resellers.reseller_name"),
      dataIndex: "reseller_name",
      key: "reseller_name",
      inputType: "text",
      width: "15em",
      align: "left",
      ...DISPLAY_ONLY,
      render: (_: unknown, record) => (
        <>
          {record.reseller_name}
          <OpenResellerButton resellerId={record.reseller_id} />
        </>
      ),
    };

    return {
      resellerName,
      orderDate: dateColumn("order_date", t("resellers.order_date")),
      orderNumber: numberColumn(
        "order_number",
        t("resellers.order_number"),
        (record) => numberWithMark(record.order_number, record.order_is_finalized),
      ),
      deliveryNoteDate: dateColumn(
        "delivery_note_date",
        t("resellers.delivery_note_date"),
      ),
      deliveryNoteNumber: numberColumn(
        "delivery_note_number",
        t("resellers.delivery_note_number"),
        (record) => {
          const number = numberWithMark(
            record.delivery_note_number,
            record.delivery_note_is_finalized,
          );
          const missingMark =
            record.delivery_note_is_finalized &&
            pdfMissingMark(
              record.delivery_note_id,
              record.delivery_note_has_file,
              t("commissioning.delivery_note_pdf_missing_tag"),
              t("commissioning.delivery_note_pdf_missing_hint"),
            );
          if (!withDeliveryNoteDownload) {
            return (
              <>
                {number}
                {missingMark}
              </>
            );
          }
          return (
            <>
              <span className="dn-number-cell">
                {number}
                {record.delivery_note_id && (
                  <DeliveryNotePDFButtons
                    deliveryNoteId={record.delivery_note_id}
                    buttonSize="small"
                    buttonType="text"
                    buttonText=""
                    ariaLabel={t("commissioning.download_delivery_note_n", {
                      number: record.delivery_note_number,
                    })}
                    icon={<DownloadIcon />}
                    className="dn-number-download"
                  />
                )}
              </span>
              {missingMark}
            </>
          );
        },
      ),
      invoiceDate: dateColumn(
        "invoice_date",
        t("commissioning.invoice_date_short"),
      ),
      // A cancelled invoice carries its storno's number.
      invoiceNumber: numberColumn(
        "invoice_number",
        t("resellers.invoice_number"),
        (record) => (
          <>
            <span className="dn-number-cell">
              {numberWithMark(record.invoice_number, record.has_finalized_invoice)}
              {withInvoiceDownload && record.has_finalized_invoice && record.invoice_id && (
                <InvoicePDFButton
                  invoiceId={record.invoice_id}
                  buttonSize="small"
                  buttonType="text"
                  buttonText=""
                  ariaLabel={t("commissioning.download_invoice_n", {
                    number: record.invoice_number,
                  })}
                  className="dn-number-download"
                />
              )}
            </span>
            {record.has_finalized_invoice &&
              pdfMissingMark(
                record.invoice_id,
                record.invoice_has_file,
                t("commissioning.invoice_pdf_missing_tag"),
                t("commissioning.invoice_pdf_missing_hint"),
              )}
            {record.invoice_cancelled_by ? (
              <StatusTag state="cancelled" variant="filled">
                {t("commissioning.storno_short")}
                {record.invoice_storno_number
                  ? ` ${record.invoice_storno_number}`
                  : ""}
              </StatusTag>
            ) : null}
          </>
        ),
      ),
      sumNetto,
      deliveryNoteSentToReseller: sentColumn(
        "delivery_note_has_been_sent_to_reseller",
        t("resellers.sent_via_email"),
      ),
      invoiceSentToReseller: sentColumn(
        "invoice_has_been_sent_to_reseller",
        <>
          {t("resellers.sent_via_email")}{" "}
          <ToolTipIcon title={t("tooltip.sent_via_email")} />
        </>,
      ),
      invoiceSentToAccounting: sentColumn(
        "invoice_has_been_sent_to_accounting",
        t("resellers.has_been_sent_to_accounting"),
      ),
    };
  }, [
    t,
    formatDate,
    formatCurrency,
    withDeliveryNoteDownload,
    withInvoiceDownload,
    storingDocumentIds,
  ]);
};
