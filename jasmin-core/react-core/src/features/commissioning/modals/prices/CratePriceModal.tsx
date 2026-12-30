import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useActiveStatusColumn, useCurrency, useDefaultTaxRates, useNumberFormat, useTimeBoundColumns } from "@hooks/index";
import {
  useCommissioningCrateNetPricesList,
  getCommissioningCrateNetPricesListQueryKey,
  commissioningCrateNetPricesCreate,
  commissioningCrateNetPricesPartialUpdate,
  commissioningCrateNetPricesDestroy,
} from "@shared/api/generated/commissioning/commissioning";
import type { CrateNetPrice } from "@shared/api/generated/models/crateNetPrice";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import TimeBoundEditorModal, { type TimeBoundModalApi } from "../TimeBoundEditorModal";
import { buildCurrencyPriceColumn, buildTaxRateColumn } from "./priceColumns";

// Module-level so the editor's table keeps the same API functions across
// renders. Each call reads the generated client only when it runs, so loading
// this module never touches it.
const CRATE_NET_PRICE_API: TimeBoundModalApi<CrateNetPrice> = {
  create: (price) => commissioningCrateNetPricesCreate(price),
  partialUpdate: (id, price) =>
    commissioningCrateNetPricesPartialUpdate(id, price),
  destroy: (id) => commissioningCrateNetPricesDestroy(id),
};

interface CratePriceModalProps {
  open: boolean;
  onClose: () => void;
  crate: string | null;
  crate_name: string;
  onSave?: () => void;
}

export default function CratePriceModal({
  open,
  onClose,
  crate,
  crate_name,
  onSave,
}: CratePriceModalProps) {
  const { t } = useTranslation();
  const { currencySymbol } = useCurrency();
  const { locale } = useNumberFormat();
  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
  });
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["crate"],
    width: "9em",
  });

  const { crates: defaultTaxRateCrates } = useDefaultTaxRates();
  const newRowDefaults = useMemo(
    () => ({ tax_rate: defaultTaxRateCrates }),
    [defaultTaxRateCrates],
  );

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () =>
      [
        activeStatusColumn,
        validFromColumn,
        validUntilColumn,
        buildCurrencyPriceColumn({
          title: t("commissioning.price_netto"),
          dataIndex: "price",
          currencySymbol,
          width: "7em",
          wrapInText: false,
          locale,
        }),
        buildTaxRateColumn(t, { locale }),
      ],
    [t, currencySymbol, locale, activeStatusColumn, validFromColumn, validUntilColumn],
  );

  return (
    <TimeBoundEditorModal<CrateNetPrice, CrateNetPrice>
      open={open}
      onClose={onClose}
      title={
        <div>
          {t("commissioning.prices_for_crate")}
          {crate_name}
        </div>
      }
      fkField="crate"
      fkValue={crate}
      newRowDefaults={newRowDefaults}
      intro={t("commissioning.prices_are_netto")}
      columns={columns}
      listHook={useCommissioningCrateNetPricesList}
      getListQueryKey={getCommissioningCrateNetPricesListQueryKey}
      api={CRATE_NET_PRICE_API}
      onSave={onSave}
    />
  );
}
