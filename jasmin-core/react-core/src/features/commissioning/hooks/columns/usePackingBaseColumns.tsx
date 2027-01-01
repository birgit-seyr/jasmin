import { useCallback, useMemo } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useNoteColumn, useVegetableSizeOptions, useUnitOptions } from "@hooks/index";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import { editableOnlyOnCreate } from "@shared/utils";

import { rowBackups } from "../../utils/packingBackups";
import { useAmountUnitSizeColumns } from "./useAmountUnitSizeColumns";
import { useShareArticleColumn } from "./useShareArticleColumn";

const NO_BREAK_SPACE = "\u00a0";

/** A cell of a row with backups: a grey line per backup under the row's own.
 *  An empty line keeps its height, so a backup reads across the columns. */
export function withBackupSublines(
  main: ReactNode,
  sublines: ReactNode[],
): ReactNode {
  if (sublines.length === 0) return main ?? "";
  return (
    <>
      <div>{main || NO_BREAK_SPACE}</div>
      {sublines.map((subline, index) => (
        <div key={index} className="text-subline">
          {subline || NO_BREAK_SPACE}
        </div>
      ))}
    </>
  );
}

const HARVEST_ARTICLE_FILTERS = {
  is_harvest_share_article: true,
  is_active: true,
};

// Article, unit and size are fixed once a row is saved.
const CREATE_ONLY_UNIT_AND_SIZE = {
  unit: { disabled: editableOnlyOnCreate },
  size: { disabled: editableOnlyOnCreate },
};

interface UsePackingBaseColumnsOptions {
  /** Which share articles the article-column selector may pick from. */
  shareArticleFilters?: Record<string, unknown>;
}

export function usePackingBaseColumns(
  options: UsePackingBaseColumnsOptions = {},
) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { getUnitLabel } = useUnitOptions();
  const { getVegetableSizeLabel } = useVegetableSizeOptions();
  const { noteColumn } = useNoteColumn({ disabled: true });

  const { shareArticleColumn } = useShareArticleColumn({
    filters: options.shareArticleFilters ?? HARVEST_ARTICLE_FILTERS,
    showFruitsAndVegs: true,
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    overrides: CREATE_ONLY_UNIT_AND_SIZE,
    showAmount: false,
  });

  const baseColumns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      {
        ...shareArticleColumn,
        disabled: editableOnlyOnCreate,
        render: (value: unknown, record: TableRecord, index: number) => {
          const original = shareArticleColumn.render
            ? shareArticleColumn.render(value, record, index)
            : ((record.share_article_name as ReactNode) ??
              (value as ReactNode) ??
              "");
          return withBackupSublines(
            original,
            rowBackups(record).map(
              (backup) => `${t("commissioning.backup")}: ${backup.share_article_name}`,
            ),
          );
        },
      },
      ...amountUnitSizeColumns.map((col): EditableColumnConfig<TableRecord> => {
        const isUnit = col.dataIndex === "unit";
        return {
          ...col,
          render: (value: unknown, record: TableRecord, index: number) => {
            const original = col.render
              ? col.render(value, record, index)
              : ((value as ReactNode) ?? "");
            return withBackupSublines(
              original,
              rowBackups(record).map(({ unit, size }) =>
                isUnit
                  ? unit && getUnitLabel(unit)
                  : size && getVegetableSizeLabel(size),
              ),
            );
          },
        };
      }),
    ],
    [shareArticleColumn, amountUnitSizeColumns, getUnitLabel, getVegetableSizeLabel, t],
  );

  // The labels the printed list shows, in the farm's language.
  const withUnitSizeLabels = useCallback(
    <T extends object>(rows: T[]) => {
      const labelsOf = (labelled: object) => {
        const { unit, size } = labelled as { unit?: string | null; size?: string | null };
        return {
          unit_label: unit ? getUnitLabelPure(unit, tenantT) : "",
          size_label: size ? getVegetableSizeLabelPure(size, tenantT) : "",
        };
      };
      return rows.map((item) => ({
        ...item,
        ...labelsOf(item),
        backups: rowBackups(item).map((backup) => ({ ...backup, ...labelsOf(backup) })),
      }));
    },
    [tenantT],
  );

  return { baseColumns, noteColumn, withUnitSizeLabels };
}
