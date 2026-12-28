import { Input } from "antd";
import type { GetRef } from "antd";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { EditIcon, FinalizedIcon } from "@shared/icons";
import { BulkActionButton, ToolTipIcon, ViewDetailsButton } from "@shared/ui";
import {
  commissioningBulkCreateDocumentsFromOrdersCreate,
  commissioningBulkDeleteDocumentsCreate,
  commissioningBulkFinalizeDocumentsCreate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  BulkDocumentRequest,
  BulkOperationResponse,
} from "@shared/api/generated/models";
import { useTenant } from "@hooks/configuration/useTenant";
import { loadTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import type { OrderState } from "@features/commissioning/hooks/useOrdersData";
import { DeliveryNotePDFButtons, InvoicePDFButton } from "@features/commissioning/pdfs";

interface OrderInfoPanelProps {
  orderState: OrderState;
  formattedOrderNumber: string;
  totalSum: string;
  fetchData: () => void;
  handleFinalizeDeliveryNotesSuccess: (data: BulkOperationResponse) => void;
  handleFinalizeInvoicesSuccess: (data: BulkOperationResponse) => void;
  handleCreateInvoiceSuccess: (data: BulkOperationResponse) => void;
  onOpenDeliveryNoteModal: () => void;
  onOpenInvoiceModal: () => void;
  orderNote: string;
  onOrderNoteChange: (note: string) => void;
}

export function OrderInfoPanel({
  orderState,
  formattedOrderNumber,
  totalSum,
  fetchData,
  handleFinalizeDeliveryNotesSuccess,
  handleFinalizeInvoicesSuccess,
  handleCreateInvoiceSuccess,
  onOpenDeliveryNoteModal,
  onOpenInvoiceModal,
  orderNote,
  onOrderNoteChange,
}: OrderInfoPanelProps) {
  const { t } = useTranslation();
  const { tenant } = useTenant();

  const finalizeDocuments = async (payload: BulkDocumentRequest) => {
    await loadTenantLanguageT(tenant);
    return commissioningBulkFinalizeDocumentsCreate(payload);
  };

  // Creating the invoice finalizes the delivery note it is made from.
  const createInvoice = async (payload: BulkDocumentRequest) => {
    await loadTenantLanguageT(tenant);
    return commissioningBulkCreateDocumentsFromOrdersCreate(payload);
  };

  const {
    orderId,
    orderNumber,
    isOrderFinalized,
    deliveryNoteId,
    deliveryNoteNumber,
    deliveryNotePrefix,
    isDeliveryNoteFinalized,
    invoiceId,
    invoiceNumber,
    invoicePrefix,
    hasFinalizedInvoice,
  } = orderState;

  const [isEditingNote, setIsEditingNote] = useState(false);
  const noteRef = useRef<GetRef<typeof Input.TextArea>>(null);

  return (
    <div className="order-info">
      <div className="order-row">
        <span className="order-label">
          {t("resellers.order_number")}:
          <ToolTipIcon title={t("tooltip.order_number")} />
        </span>
        <span className="order-value">
          {isOrderFinalized ? (
            <>
              <FinalizedIcon className="icon-check-success" />
              <span className="sr-only">{t("commissioning.finalized")}</span>
            </>
          ) : (
            <span className="sr-only">{t("commissioning.not_finalized")}</span>
          )}
          {formattedOrderNumber}
        </span>
      </div>

      <div className="order-row">
        <span className="order-label">{t("resellers.total_sum_brutto")}:</span>
        <span className="order-value">
          {isOrderFinalized ? (
            <>
              <FinalizedIcon className="icon-check-success" />
              <span className="sr-only">{t("commissioning.finalized")}</span>
            </>
          ) : (
            <span className="sr-only">{t("commissioning.not_finalized")}</span>
          )}
          {totalSum}
        </span>
      </div>

      {orderId && (
        <div className="order-row">
          <span className="order-label">
            {t("commissioning.note")}:
            <ToolTipIcon title={t("tooltip.order_note")} />
          </span>
          {isEditingNote ? (
            <Input.TextArea
              ref={noteRef}
              value={orderNote}
              onChange={(e) => onOrderNoteChange(e.target.value)}
              placeholder={t("commissioning.note")}
              autoSize={{ minRows: 1, maxRows: 3 }}
              className="order-note-input"
              maxLength={500}
              autoFocus
              onPressEnter={(e) => {
                e.preventDefault();
                setIsEditingNote(false);
              }}
              onBlur={() => setIsEditingNote(false)}
            />
          ) : (
            <span
              className="order-value order-note"
              role="button"
              tabIndex={0}
              onClick={() => setIsEditingNote(true)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  setIsEditingNote(true);
                }
              }}
            >
              {orderNote || <span className="color-text-tertiary">—</span>}
              <EditIcon
                className="text-label-sm color-text-tertiary"
                role="img"
                aria-label={t("common.edit")}
              />
            </span>
          )}
        </div>
      )}

      <div className="order-row">
        <span className="order-label">
          {t("resellers.delivery_note_number")}:
          <ToolTipIcon title={t("tooltip.delivery_note_number")} />
        </span>
        <span className="order-value">
          {isDeliveryNoteFinalized ? (
            <>
              <FinalizedIcon className="icon-check-success" />
              <span className="sr-only">{t("commissioning.finalized")}</span>
            </>
          ) : (
            <span className="sr-only">{t("commissioning.not_finalized")}</span>
          )}
          {deliveryNotePrefix || ""}-{deliveryNoteNumber || "---"}
        </span>

        <div className="button-row">
          {deliveryNoteNumber && (
            <ViewDetailsButton
              onClick={onOpenDeliveryNoteModal}
              label={t("commissioning.view_details_delivery_note")}
            />
          )}
          {isDeliveryNoteFinalized && (
            <DeliveryNotePDFButtons
              deliveryNoteId={deliveryNoteId}
              buttonText={t("commissioning.pdf")}
              buttonSize="small"
            />
          )}
          {!deliveryNoteNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={(payload) =>
                commissioningBulkCreateDocumentsFromOrdersCreate(payload)
              }
              buttonText={t("commissioning.create_delivery_note")}
              buttonProps={{
                type: "primary",
                className: "bulk-action-button--flush",
              }}
              disabled={!orderNumber}
              onSuccess={fetchData}
              payload={{ model: "delivery_note" }}
            />
          )}
          {!isDeliveryNoteFinalized && deliveryNoteNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={finalizeDocuments}
              buttonText={t("commissioning.finalize_delivery_note")}
              buttonProps={{
                type: "primary",
                className: "bulk-action-button--flush",
              }}
              confirmMessage={t("commissioning.confirm_finalize_delivery_notes", {
                count: 1,
              })}
              onSuccess={handleFinalizeDeliveryNotesSuccess}
              payload={{ model: "delivery_note" }}
            />
          )}
          {!isDeliveryNoteFinalized && deliveryNoteNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={(payload) =>
                commissioningBulkDeleteDocumentsCreate(payload)
              }
              buttonText={t("commissioning.delete_delivery_note")}
              buttonProps={{
                type: "primary",
                danger: true,
                className: "bulk-action-button--flush",
              }}
              confirmMessage={t("commissioning.confirm_delete_delivery_notes", {
                count: 1,
              })}
              onSuccess={fetchData}
              payload={{ model: "delivery_note" }}
            />
          )}
        </div>
        <ToolTipIcon title={t("tooltip.delivery_note_creation")} />
      </div>

      <div className="order-row">
        <span className="order-label">
          {t("resellers.invoice_number")}:
          <ToolTipIcon title={t("tooltip.invoice_number")} />
        </span>
        <span className="order-value">
          {hasFinalizedInvoice ? (
            <>
              <FinalizedIcon className="icon-check-success" />
              <span className="sr-only">{t("commissioning.finalized")}</span>
            </>
          ) : (
            <span className="sr-only">{t("commissioning.not_finalized")}</span>
          )}
          {invoicePrefix || ""}-{invoiceNumber || "---"}
        </span>

        <div className="button-row">
          {invoiceNumber && (
            <ViewDetailsButton
              onClick={onOpenInvoiceModal}
              label={t("commissioning.view_details_invoice")}
            />
          )}
          {hasFinalizedInvoice && (
            <InvoicePDFButton invoiceId={invoiceId} buttonSize="small" />
          )}
          {!invoiceNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={createInvoice}
              buttonText={t("commissioning.create_invoice")}
              buttonProps={{
                type: "primary",
                className: "bulk-action-button--flush",
              }}
              onSuccess={handleCreateInvoiceSuccess}
              disabled={!deliveryNoteNumber}
              payload={{ model: "invoice" }}
            />
          )}
          {!hasFinalizedInvoice && invoiceNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={finalizeDocuments}
              buttonText={t("commissioning.finalize_invoice")}
              buttonProps={{
                type: "primary",
                className: "bulk-action-button--flush",
              }}
              confirmMessage={t("commissioning.confirm_finalize_invoices", {
                count: 1,
              })}
              onSuccess={handleFinalizeInvoicesSuccess}
              payload={{ model: "invoice" }}
            />
          )}
          {!hasFinalizedInvoice && invoiceNumber && (
            <BulkActionButton
              selectedIds={orderId ? [orderId] : []}
              apiFunction={(payload) =>
                commissioningBulkDeleteDocumentsCreate(payload)
              }
              buttonText={t("commissioning.delete_invoice")}
              buttonProps={{
                type: "primary",
                danger: true,
                className: "bulk-action-button--flush",
              }}
              confirmMessage={t("commissioning.confirm_delete_invoices", {
                count: 1,
              })}
              onSuccess={fetchData}
              payload={{ model: "invoice" }}
            />
          )}
        </div>
        <ToolTipIcon title={t("tooltip.invoice_creation")} />
      </div>
    </div>
  );
}
