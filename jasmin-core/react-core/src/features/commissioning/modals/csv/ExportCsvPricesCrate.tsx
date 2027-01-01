import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCurrency } from "@hooks/index";
import { useCommissioningCrateNetPricesList } from "@shared/api/generated/commissioning/commissioning";
import { crateNetPricesAtDate } from "./crateNetPricesAtDate";
import ExportCsvAtDateModal, { type PriceColumn } from "./ExportCsvAtDateModal";

interface ExportCsvPricesCrateProps {
  open: boolean;
  onClose: () => void;
}

/**
 * Row supplier: the price each crate has on the loaded date. Gated on
 * `loadedDate` so nothing is fetched before Load.
 */
function useCrateRowsAtDate(loadedDate: string | null) {
  const { data, isLoading, isLoadingError, refetch } =
    useCommissioningCrateNetPricesList(
      {},
      { query: { enabled: !!loadedDate } },
    );
  const rows = useMemo(
    () =>
      loadedDate && data
        ? (crateNetPricesAtDate(data, loadedDate) as unknown as Record<
            string,
            unknown
          >[])
        : null,
    [data, loadedDate],
  );
  return {
    rows,
    isLoading,
    loadFailed: isLoadingError,
    refetch: () => void refetch(),
  };
}

export default function ExportCsvPricesCrate({
  open,
  onClose,
}: ExportCsvPricesCrateProps) {
  const { t } = useTranslation();
  const { currencySymbol } = useCurrency();

  const columns: PriceColumn[] = useMemo(
    () => [
      { key: "short_name", label: t("commissioning.name") },
      { key: "name", label: t("commissioning.name") },
      {
        key: "price",
        label: `${t("commissioning.price")} (${currencySymbol})`,
        decimal: true,
      },
      { key: "tax_rate", label: t("commissioning.tax_rate"), decimal: true },
    ],
    [t, currencySymbol],
  );

  return (
    <ExportCsvAtDateModal
      open={open}
      onClose={onClose}
      title={t("commissioning.export_crate_prices_for_date")}
      filenamePrefix={t("commissioning.crate_prices")}
      columns={columns}
      useRows={useCrateRowsAtDate}
    />
  );
}
