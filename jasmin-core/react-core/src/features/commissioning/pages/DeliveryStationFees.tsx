import { Button } from "antd";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  commissioningDeliveryStationFeesList,
  useCommissioningDeliveryStationFeesList,
} from "@shared/api/generated/commissioning/commissioning";
import type { DeliveryStationFees } from "@shared/api/generated/models";
import OpenDeliveryStationButton from "@features/commissioning/components/OpenDeliveryStationButton";
import ExportCsvDateRangeModal from "@features/commissioning/modals/csv/ExportCsvDateRangeModal";
import { DownloadIcon } from "@shared/icons";
import { WeekSelector } from "@shared/selectors";
import { EditableTable, READ_ONLY_PERMISSION } from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, PageHeader } from "@shared/ui";
import {
  buildCsvString,
  csvDecimal,
  mondayOfIsoWeek,
  resolveCsvDialect,
  toApiDate,
} from "@shared/utils";
import { useCurrency, useNumberFormat, useTenant } from "@hooks/index";

type FeeRow = DeliveryStationFees & TableRecord;

// The decimals a billed quantity needs: none for whole boxes or months, up to
// the four the server sends for a prorated month or year.
const quantityDecimals = (quantity: string) =>
  quantity.split(".")[1]?.replace(/0+$/, "").length ?? 0;

// The units the fees endpoint counts a quantity in; a station without a fee
// has none.
const FEE_QUANTITY_UNIT_KEYS: Record<string, string> = {
  boxes: "commissioning.fee_quantity_unit.boxes",
  months: "commissioning.fee_quantity_unit.months",
  years: "commissioning.fee_quantity_unit.years",
};

/** What the solawi owes each fee-carrying delivery station over a period. The
 * on-screen table is driven by a year + week selector ("all weeks" = the whole
 * year); the CSV button still exports an office-chosen date range. */
export default function DeliveryStationFees() {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  const { format: formatNumber } = useNumberFormat();
  const { getSetting } = useTenant();
  const csvDialect = useMemo(
    () => resolveCsvDialect(getSetting("csv_format", "de") as string),
    [getSetting],
  );
  const [csvModalOpen, setCsvModalOpen] = useState(false);
  const [selectedYear, setSelectedYear] = useState(() => dayjs().year());
  // null week = "all delivery weeks" → the whole year (so the table isn't empty
  // on first load).
  const [selectedWeek, setSelectedWeek] = useState<number | null>(null);

  const feeTypeLabel = useCallback(
    (feeType: string) =>
      t(
        {
          per_box: "commissioning.fee_type_per_box",
          per_month: "commissioning.fee_type_per_month",
          per_year: "commissioning.fee_type_per_year",
          none: "commissioning.fee_type_none",
        }[feeType] ?? "commissioning.fee_type_none",
      ),
    [t],
  );

  // The billed quantity, written by ``writeNumber``, with its unit by name:
  // "30 boxes", "1 month", "0.2258 months".
  const quantityLabel = useCallback(
    (
      row: DeliveryStationFees,
      writeNumber: (quantity: string, decimals: number) => string,
    ) => {
      const quantity = row.billed_quantity;
      const text = writeNumber(quantity, quantityDecimals(quantity));
      const unitKey = FEE_QUANTITY_UNIT_KEYS[row.quantity_unit];
      return unitKey ? `${text} ${t(unitKey, { count: Number(quantity) })}` : text;
    },
    [t],
  );

  // (year, week|null) → the inclusive [start_date, end_date] the fees endpoint
  // wants. A specific week is its Mon–Sun ISO span; "all weeks" is the year.
  const { start_date, end_date } = useMemo(() => {
    if (selectedWeek === null) {
      const base = dayjs().year(selectedYear);
      return {
        start_date: toApiDate(base.startOf("year"))!,
        end_date: toApiDate(base.endOf("year"))!,
      };
    }
    const monday = mondayOfIsoWeek(selectedYear, selectedWeek);
    return {
      start_date: toApiDate(monday)!,
      end_date: toApiDate(monday.endOf("isoWeek"))!,
    };
  }, [selectedYear, selectedWeek]);

  // ``isFetching`` drives the spinner (staleTime=0 means a revisited key still
  // refetches).
  const {
    data: rawFees,
    isFetching,
    isError,
    refetch,
  } = useCommissioningDeliveryStationFeesList({ start_date, end_date });

  const data = useMemo<FeeRow[]>(
    () =>
      (rawFees ?? []).map((row, index) => {
        // Report rows have no server ``id``; EditableTable overwrites each row's
        // ``key`` with ``item.id`` on sync, so give every row a stable unique
        // ``id`` (station + fee type + index) or all keys collapse to undefined.
        const id = `${row.delivery_station}-${row.fee_type}-${index}`;
        return { ...row, id, key: id };
      }),
    [rawFees],
  );

  const columns = useMemo<EditableColumnConfig<FeeRow>[]>(
    () => [
      {
        title: t("commissioning.delivery_station"),
        dataIndex: "delivery_station_name",
        key: "delivery_station_name",
        width: "16em",
        render: (value, record) => (
          <>
            {(value as string | null) ?? record.delivery_station}
            <OpenDeliveryStationButton
              deliveryStationId={record.delivery_station}
            />
          </>
        ),
      },

      {
        title: t("commissioning.quantity"),
        dataIndex: "billed_quantity",
        key: "billed_quantity",
        align: "right",
        render: (_, record) => quantityLabel(record, formatNumber),
      },
      {
        title: t("commissioning.rate_net"),
        dataIndex: "rate_net",
        key: "rate_net",
        align: "right",
        render: (value, record) =>
          `${formatCurrency(Number(value))} / ${feeTypeLabel(record.fee_type as string)}`,
      },
      {
        title: t("commissioning.total_net"),
        dataIndex: "total_net",
        key: "total_net",
        align: "right",
        render: (value) => formatCurrency(Number(value)),
      },
    ],
    [t, feeTypeLabel, formatCurrency, formatNumber, quantityLabel],
  );

  const fetchFeesCsv = useCallback(
    async (params: { date_from: string; date_to: string }) => {
      const feeRows = await commissioningDeliveryStationFeesList({
        start_date: params.date_from,
        end_date: params.date_to,
      });
      const headers = [
        t("commissioning.delivery_station"),
        t("commissioning.fee_type"),
        t("commissioning.quantity"),
        t("commissioning.rate_net"),
        t("commissioning.total_net"),
      ];
      const csvRows = feeRows.map((row: DeliveryStationFees) => [
        row.delivery_station_name ?? row.delivery_station,
        feeTypeLabel(row.fee_type),
        quantityLabel(row, (quantity, decimals) =>
          Number(quantity)
            .toFixed(decimals)
            .replace(".", csvDialect.decimalSeparator),
        ),
        csvDecimal(row.rate_net),
        csvDecimal(row.total_net),
      ]);
      return buildCsvString(headers, csvRows, csvDialect);
    },
    [feeTypeLabel, quantityLabel, t, csvDialect],
  );

  return (
    <div>
      <PageHeader
        title={t("commissioning.station_fees")}
        subtitle={t("commissioning.station_fees_subtitle")}
      />

      <div className="mb-1em">
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
          include_null_option
        />
      </div>

      <EditableTable
        columns={columns}
        initialData={data}
        loading={isFetching}
        loadError={isError}
        onRetry={() => void refetch()}
        permissions={READ_ONLY_PERMISSION}
        pagination={false}
        className="custom-jasmin-table delivery-station-fees__table"
      />

      <Button
        className="download-button mt-1em"
        icon={<DownloadIcon />}
        onClick={() => setCsvModalOpen(true)}
      >
        {t("commissioning.download_csv")}
      </Button>

      <ExportCsvDateRangeModal
        open={csvModalOpen}
        onClose={() => setCsvModalOpen(false)}
        title={t("commissioning.station_fees")}
        filenamePrefix="station_fees"
        fetchCsv={fetchFeesCsv}
      />

      <ExplainerText>
        {t("explainers.station_fees")}
      </ExplainerText>
    </div>
  );
}
