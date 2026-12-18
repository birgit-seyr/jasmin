import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  commissioningResellersPartialUpdate,
  getCommissioningResellersRetrieveQueryKey,
  useCommissioningResellersRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import { ResellerDocumentsIcon } from "@shared/icons";
import { RecordEditModal, wrapApiFunctions } from "@shared/tables";
import {
  type ResellerRow,
  saveAsReseller,
  useResellerListColumns,
} from "@features/commissioning/hooks/columns/useResellerListColumns";
import { ResellerInvoiceSettingsModal } from "./ResellerInvoiceSettingsModal";

interface ResellerEditModalProps {
  resellerId: string;
  onClose: () => void;
}

/**
 * A reseller's edit dialog, as on the reseller list, opened from a page that
 * shows the reseller, with its invoice settings a click away. A change reloads
 * the page's data, which carries the reseller's name.
 */
export default function ResellerEditModal({
  resellerId,
  onClose,
}: ResellerEditModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: reseller } = useCommissioningResellersRetrieve(resellerId);
  const [invoiceSettingsOpen, setInvoiceSettingsOpen] = useState(false);
  const changed = useRef(false);

  const columns = useResellerListColumns();
  const apiFunctions = useMemo(
    () =>
      wrapApiFunctions<ResellerRow>({
        update: (id, payload) => commissioningResellersPartialUpdate(id, payload),
      }),
    [],
  );

  const close = () => {
    if (changed.current) void queryClient.invalidateQueries();
    onClose();
  };

  return (
    <>
      <RecordEditModal<ResellerRow>
        record={reseller as ResellerRow | undefined}
        columns={columns}
        apiFunctions={apiFunctions}
        customSave={saveAsReseller}
        onClose={close}
        onSaveSuccess={() => {
          changed.current = true;
        }}
        extra={
          <Button
            block
            icon={<ResellerDocumentsIcon />}
            className="record-modal-action"
            onClick={() => setInvoiceSettingsOpen(true)}
          >
            {t("resellers.invoice_settings_title")}
          </Button>
        }
      />
      <ResellerInvoiceSettingsModal
        open={invoiceSettingsOpen && !!reseller}
        reseller={reseller ?? null}
        onClose={() => setInvoiceSettingsOpen(false)}
        onSaved={() => {
          changed.current = true;
          void queryClient.invalidateQueries({
            queryKey: getCommissioningResellersRetrieveQueryKey(resellerId),
          });
        }}
      />
    </>
  );
}
