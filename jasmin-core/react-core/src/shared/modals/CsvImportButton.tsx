import { Button } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useRoles } from "@shared/auth";
import CsvImportModal, { type CsvImportModalProps } from "./CsvImportModal";

export interface CsvImportButtonProps extends Omit<
  CsvImportModalProps,
  "open" | "onClose"
> {
  /**
   * Tenant `allow_upload_for_data_lists`. False renders nothing at all.
   */
  uploadAllowed: boolean;
  /** Button label; defaults to `csv_upload.open`. */
  label?: string;
  /** Appended to the button's own class — for a page needing different spacing. */
  className?: string;
}

/**
 * The list-page trigger: one quiet button that opens {@link CsvImportModal}.
 * Drop-in replacement for a bare `DownloadCsvTemplateButton` on a list page.
 * Offered to the office only, as the import endpoint takes no other role.
 */
export default function CsvImportButton({
  uploadAllowed,
  label,
  className,
  ...modalProps
}: CsvImportButtonProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const [open, setOpen] = useState(false);

  if (!uploadAllowed || !isOffice) return null;

  return (
    <>
      <Button
        size="small"
        className={
          className ? `csv-import-button ${className}` : "csv-import-button"
        }
        onClick={() => setOpen(true)}
      >
        {label ?? t("csv_upload.open")}
      </Button>
      <CsvImportModal
        {...modalProps}
        open={open}
        onClose={() => setOpen(false)}
      />
    </>
  );
}
