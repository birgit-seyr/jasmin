import { Button, Checkbox, DatePicker, Modal, Space } from "antd";
import type { Dayjs } from "dayjs";
import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { useDateFormat, useDateRangePresets } from "@hooks/index";
import { DownloadIcon } from "@shared/icons";
import { notify, toApiDate } from "@shared/utils";
import { getServerErrorMessage } from "@shared/utils/apiError";

const { RangePicker } = DatePicker;

/** The picked range, with every option as a flag under its key. */
export type DateRangeParams = {
  date_from: string;
  date_to: string;
} & Record<string, unknown>;

export interface DateRangeExportOption {
  /** Identifier appended to the params object as `{ [key]: boolean }`. */
  key: string;
  /** Visible label next to the checkbox. */
  label: string;
  /** Optional initial checked state. */
  defaultChecked?: boolean;
}

export interface DateRangeExportModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Builds and saves the file. The dialog closes after it, and stays open
   *  with the reason when it fails. */
  onExport: (params: DateRangeParams) => Promise<void>;
  /** Optional list of boolean checkboxes shown below the date picker. */
  options?: DateRangeExportOption[];
  /** Modal width. Defaults to 450. */
  width?: number;
}

/** Asks for a date range and any options, and downloads a file for them. */
export default function DateRangeExportModal({
  open,
  onClose,
  title,
  onExport,
  options = [],
  width = 450,
}: DateRangeExportModalProps) {
  const { t } = useTranslation();
  const { dateFormat } = useDateFormat();
  const presets = useDateRangePresets();
  const [dateRange, setDateRange] = useState<[Dayjs, Dayjs] | null>(null);
  const [optionState, setOptionState] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(options.map((o) => [o.key, o.defaultChecked ?? false])),
  );
  const [loading, setLoading] = useState(false);

  const handleExport = useCallback(async () => {
    if (!dateRange) return;
    const [from, to] = dateRange;
    try {
      setLoading(true);
      await onExport({
        date_from: toApiDate(from)!,
        date_to: toApiDate(to)!,
        ...optionState,
      });
      onClose();
    } catch (error) {
      // A plain call, not a mutation: the app-wide mutation toast never sees it.
      notify.error(getServerErrorMessage(error) ?? t("common.error_exporting"));
    } finally {
      setLoading(false);
    }
  }, [dateRange, optionState, onExport, onClose, t]);

  const handleClose = useCallback(() => {
    setDateRange(null);
    setOptionState(
      Object.fromEntries(options.map((o) => [o.key, o.defaultChecked ?? false])),
    );
    onClose();
  }, [onClose, options]);

  return (
    <Modal
      title={title}
      open={open}
      onCancel={handleClose}
      width={width}
      footer={[
        <Button key="cancel" onClick={handleClose}>
          {t("common.cancel")}
        </Button>,
        <Button
          key="export"
          type="primary"
          icon={<DownloadIcon />}
          disabled={!dateRange}
          loading={loading}
          onClick={handleExport}
        >
          {t("common.download")}
        </Button>,
      ]}
    >
      <Space orientation="vertical" size="medium" className="w-full">
        <div>
          <div className="mb-8">
            {t("common.select_date_range")}
          </div>
          <RangePicker
            value={dateRange}
            onChange={(dates) => setDateRange(dates as [Dayjs, Dayjs] | null)}
            format={dateFormat}
            className="w-full"
            presets={presets}
          />
        </div>

        {options.map((opt) => (
          <Checkbox
            key={opt.key}
            checked={!!optionState[opt.key]}
            onChange={(e) =>
              setOptionState((prev) => ({
                ...prev,
                [opt.key]: e.target.checked,
              }))
            }
          >
            {opt.label}
          </Checkbox>
        ))}
      </Space>
    </Modal>
  );
}
