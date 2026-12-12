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
// Straight from the module, not the hooks barrel (see ShareArticlePriceModal).
import { useOfferTiers } from "@features/commissioning/hooks/useOfferTiers";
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

interface ShareArticleExtraPriceModalProps {
  visible: boolean;
  onClose: () => void;
  share_article: string | null;
  share_article_name: string;
  onSave?: () => void;
}

/**
 * Price modal for "extra" share articles (``ShareArticle.is_extra=True``).
 *
 * Extras are constrained to ``PCS`` so we only expose the three pieces
 * reseller-tier prices, backed by ``ShareArticleNetPrice``.
 */
export default function ShareArticleExtraPriceModal({
  visible,
  onClose,
  share_article,
  share_article_name,
  onSave,
}: ShareArticleExtraPriceModalProps) {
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

  // Single-tier mode when the tenant hasn't configured tier thresholds:
  // one price column using ``price_1`` only. No silent default to
  // [1, 3, 5] — that bumped non-tier tenants into multi-tier pricing.
  const offerTiers = useOfferTiers();

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () =>
      [
        activeStatusColumn,
        validFromColumn,
        validUntilColumn,
        ...offerTiers.map((tier, i) =>
          buildCurrencyPriceColumn({
            title: (
              <span className="text-preline">
                {t(`commissioning.reseller_pieces_tier${i + 1}`, {
                  tier,
                  currencySymbol,
                })}
              </span>
            ),
            dataIndex: `net_price_for_orders_pieces_${i + 1}`,
            currencySymbol,
            width: "9em",
            locale,
          }),
        ),
        buildTaxRateColumn(t, { locale }),
      ],
    [
      t,
      currencySymbol,
      locale,
      offerTiers,
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
    ],
  );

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
      width="50%"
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
