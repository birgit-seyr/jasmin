import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  useAggregatedVariationsTotals,
  type VariationsTotalsFilters,
} from "@features/commissioning/hooks/useAggregatedVariationsTotals";
import { getShareTypeVariationSizeLabelPure } from "@hooks/index";
import LoadFailedAlert from "@shared/ui/LoadFailedAlert";
import ToolTipIcon from "@shared/ui/ToolTipIcon";

interface VariationsTotalsCardProps {
  /** Filters used to fetch totals internally. */
  filters?: VariationsTotalsFilters;
  /** What the caller builds the filters from failed to load. */
  loadError?: boolean;
  /** Loads again what ``loadError`` stands for. */
  onRetry?: () => void;
  /** Only the sizes of share types in these share options. */
  shareOptions?: ReadonlySet<string> | null;
  title?: string;
  tooltip?: string;
  /** When true, only entries with totalQuantity > 0 are rendered. Default: true. */
  hideZero?: boolean;
  /** Text shown when there are no entries to display. */
  emptyText?: string;
  className?: string;
}

/**
 * Small reusable summary card listing variation sizes and their totals.
 * Always renders (even when empty) so surrounding layout doesn't shift.
 *
 * Always autonomous: pass `filters` and the card fetches its own data via
 * :func:`useAggregatedVariationsTotals`. If ``filters.delivery_day`` is an
 * array of IDs, totals are aggregated across them — useful for the
 * harvesting view where one harvest day serves multiple delivery days. When
 * one of them fails to load, the card says so rather than list partial sums.
 */
export default function VariationsTotalsCard({
  filters,
  loadError,
  onRetry,
  shareOptions,
  title,
  tooltip,
  hideZero = true,
  emptyText,
  className,
}: VariationsTotalsCardProps) {
  const { t } = useTranslation();
  // The entries come grouped by share type, its sizes in their configured
  // order — all "Ernteanteil" sizes together.
  const {
    entries: aggregated,
    failed,
    retry,
  } = useAggregatedVariationsTotals(filters, shareOptions);

  const entries = useMemo(
    () =>
      hideZero ? aggregated.filter((v) => v.totalQuantity > 0) : aggregated,
    [aggregated, hideZero],
  );

  const cardClassName = ["variations-totals-card", className]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cardClassName}>
      <div className="variations-totals-card-header">
        <strong>{title ?? t("commissioning.variations_totals")}</strong>
        {tooltip && <ToolTipIcon title={tooltip} />}
      </div>
      {loadError || failed ? (
        <LoadFailedAlert
          onRetry={() => {
            onRetry?.();
            retry();
          }}
        />
      ) : entries.length === 0 ? (
        <div className="variations-totals-card-empty">
          {emptyText ?? t("common.no_data")}
        </div>
      ) : (
        <ul className="variations-totals-card-list">
          {entries.map((variation) => (
            <li key={String(variation.id)}>
              {variation.shareTypeName && (
                <span className="variations-totals-card-share-type">
                  {variation.shareTypeName}{" "}
                </span>
              )}
              {getShareTypeVariationSizeLabelPure(
                variation.size,
                t,
                variation.sizeName,
              )}
              :{" "}
              {variation.totalQuantity}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
