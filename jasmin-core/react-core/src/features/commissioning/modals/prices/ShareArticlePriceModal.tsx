import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareArticleNetPricesCreate,
  commissioningShareArticleNetPricesDestroy,
  commissioningShareArticleNetPricesPartialUpdate,
  getCommissioningShareArticleNetPricesListQueryKey,
  useCommissioningShareArticleNetPricesList,
} from "@shared/api/generated/commissioning/commissioning";
import type { ShareArticleNetPrice } from "@shared/api/generated/models/shareArticleNetPrice";
import {
  useActiveStatusColumn,
  useCurrency,
  useDefaultTaxRates,
  useNumberFormat,
  useTimeBoundColumns,
} from "@hooks/index";
// Straight from the modules, not the hooks barrel: it re-exports
// useShareArticleColumn, which opens this modal, and the loop splits the build
// into circular chunks.
import { useOfferTiers } from "@features/commissioning/hooks/useOfferTiers";
import { useTaxesArticles } from "@features/commissioning/hooks/useTaxesArticles";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import TimeBoundEditorModal, { type TimeBoundModalApi } from "../TimeBoundEditorModal";
import { buildCurrencyPriceColumn, buildTaxRateColumn } from "./priceColumns";

// Module-level so the editor's table keeps the same API functions across
// renders. Each call reads the generated client only when it runs, so loading
// this module never touches it.
const SHARE_ARTICLE_NET_PRICE_API: TimeBoundModalApi<ShareArticleNetPrice> = {
  create: (price) => commissioningShareArticleNetPricesCreate(price),
  partialUpdate: (id, price) =>
    commissioningShareArticleNetPricesPartialUpdate(id, price),
  destroy: (id) => commissioningShareArticleNetPricesDestroy(id),
};

interface ShareArticlePriceModalProps {
  visible: boolean;
  onClose: () => void;
  share_article: string | null;
  share_article_name: string;
  onSave?: () => void;
}

type Unit = "kg" | "pieces" | "bunch";
const UNITS: Unit[] = ["kg", "pieces", "bunch"];

export default function ShareArticlePriceModal({
  visible,
  onClose,
  share_article,
  share_article_name,
  onSave,
}: ShareArticlePriceModalProps) {
  const { t } = useTranslation();
  const { currencySymbol } = useCurrency();
  const { locale } = useNumberFormat();
  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
  });
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["share_article"],
    width: "9em",
  });

  const { articles: defaultTaxRateArticles } = useDefaultTaxRates();
  const newRowDefaults = useMemo(
    () => ({ tax_rate: defaultTaxRateArticles }),
    [defaultTaxRateArticles],
  );
  // A farm that charges no tax on articles leaves every price at the default
  // rate.
  const showsTaxRate = useTaxesArticles();

  // Single-tier mode when the tenant hasn't configured tier thresholds:
  // one column per unit using ``price_1`` only. No silent default to
  // [1, 3, 5] — that bumped non-tier tenants into multi-tier pricing.
  const offerTiers = useOfferTiers();

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    const tiers: Array<{ tier: number; idx: 1 | 2 | 3 }> = offerTiers.map(
      (tier, i) => ({ tier, idx: (i + 1) as 1 | 2 | 3 }),
    );

    const boxChildren = UNITS.map((unit, i) =>
      buildCurrencyPriceColumn({
        title: <>{t(`commissioning.box_price_${unit}`, { currencySymbol })}</>,
        dataIndex: `net_price_for_boxes_${unit}`,
        currencySymbol,
        className: i === 0 ? "column-group-start" : undefined,
        locale,
      }),
    );

    const resellerChildren: EditableColumnConfig<TableRecord>[] = [];
    for (const unit of UNITS) {
      tiers.forEach(({ tier, idx }, tierIndex) => {
        resellerChildren.push(
          buildCurrencyPriceColumn({
            title: (
              <span className="text-preline">
                {t(`commissioning.reseller_${unit}_tier${idx}`, {
                  tier,
                  currencySymbol,
                })}
              </span>
            ),
            dataIndex: `net_price_for_orders_${unit}_${idx}`,
            currencySymbol,
            // First column of each unit block gets the group-start marker
            // to mirror the original visual grouping.
            className: tierIndex === 0 ? "column-group-start" : undefined,
            locale,
          }),
        );
      });
    }

    return [
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
      ...(showsTaxRate ? [buildTaxRateColumn(t, { locale })] : []),
      {
        title: t("commissioning.for_shares"),
        key: "for_shares",
        dataIndex: "for_shares",
        className: "column-group-start",
        children: boxChildren,
      },
      {
        title: t("commissioning.for_resellers"),
        key: "for_resellers",
        dataIndex: "for_resellers",
        className: "column-group-start",
        children: resellerChildren,
      },
    ];
  }, [
    t,
    currencySymbol,
    locale,
    offerTiers,
    activeStatusColumn,
    validFromColumn,
    validUntilColumn,
    showsTaxRate,
  ]);

  return (
    <TimeBoundEditorModal<ShareArticleNetPrice, ShareArticleNetPrice>
      visible={visible}
      onClose={onClose}
      title={
        <div>
          {t("commissioning.prices_for_article")}
          {share_article_name}
        </div>
      }
      width="65%"
      fkField="share_article"
      fkValue={share_article}
      newRowDefaults={newRowDefaults}
      intro={t("commissioning.prices_are_netto")}
      columns={columns}
      listHook={useCommissioningShareArticleNetPricesList}
      getListQueryKey={getCommissioningShareArticleNetPricesListQueryKey}
      api={SHARE_ARTICLE_NET_PRICE_API}
      onSave={onSave}
    />
  );
}
