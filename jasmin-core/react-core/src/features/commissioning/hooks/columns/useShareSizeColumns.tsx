import { useCapability, useShareTypeVariationSizeOptions } from "@hooks/index";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { isFieldDisabled } from "@shared/utils";
import { widthForNames } from "@shared/utils/nameColumnWidth";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { isNewRow } from "@shared/tables";

interface SizeRow extends TableRecord {
  size?: string;
  size_name?: string;
  valid_from?: string | null;
}

/** The name of the latest row of ``size``, which a new row of it starts with. */
function latestSizeName(rows: SizeRow[], size: unknown): string {
  let latest: SizeRow | undefined;
  for (const row of rows) {
    if (row.size !== size) continue;
    if (!latest || (row.valid_from ?? "") > (latest.valid_from ?? "")) {
      latest = row;
    }
  }
  return latest?.size_name ?? "";
}

/**
 * The columns that say which size a row of the size table is. Where jasmin
 * offers the share types, the office picks the size and may give the row a
 * name, which is shown in place of the size wherever a person sees it; a new
 * row starts with the name of its size's latest row, until the office types
 * one of its own. Where a host brings the sizes it names them too: the table
 * shows the name read-only, or the size where the host sent none, and never
 * the bare code.
 */
export function useShareSizeColumns<T extends SizeRow>(
  rows: T[],
): EditableColumnConfig<T>[] {
  const { t } = useTranslation();
  const offersShareTypes = useCapability("share_types");
  const { shareTypeVariationSizeOptions, getShareTypeVariationSizeLabel } =
    useShareTypeVariationSizeOptions();

  return useMemo(() => {
    const nameWidth = widthForNames(
      "10em",
      rows.map((row) => row.size_name),
      // The input's own padding, where the name is edited.
      { besideName: 1.5 },
    );
    if (!offersShareTypes) {
      return [
        {
          title: t("commissioning.size_name"),
          dataIndex: "size_name",
          key: "size_name",
          readOnly: true,
          disabled: true,
          align: "center",
          width: nameWidth,
          render: (_: unknown, record: T) => (
            <strong>
              {getShareTypeVariationSizeLabel(record.size ?? "", record.size_name)}
            </strong>
          ),
        },
      ];
    }
    // A name the pick of a size filled in is the latest name of some size;
    // anything else in the field the office typed, and a new pick keeps it.
    const filledInNames = new Set(rows.map((row) => latestSizeName(rows, row.size)));
    return [
      {
        title: t("commissioning.size"),
        dataIndex: "size",
        key: "size",
        inputType: "select",
        options: shareTypeVariationSizeOptions,
        required: true,
        disabled: isFieldDisabled,
        align: "center",
        width: "7em",
        render: (value: unknown) =>
          value ? <strong>{getShareTypeVariationSizeLabel(value as string)}</strong> : "",
        onFieldChange: (size, record, form) => {
          if (!isNewRow(record)) return undefined;
          const name: unknown = form.getFieldValue("size_name");
          if (name && !filledInNames.has(String(name))) return undefined;
          return { size_name: latestSizeName(rows, size) };
        },
      },
      {
        title: (
          <div className="text-xs">
            {t("commissioning.size_name")}
            <ToolTipIcon title={t("tooltip.size_name")} />
          </div>
        ),
        dataIndex: "size_name",
        key: "size_name",
        inputType: "text",
        required: false,
        width: nameWidth,
      },
    ];
  }, [
    offersShareTypes,
    rows,
    shareTypeVariationSizeOptions,
    getShareTypeVariationSizeLabel,
    t,
  ]);
}
