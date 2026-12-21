import SizeComposition from "@features/commissioning/components/SizeComposition";
import { isComposedSize, possibleComponents } from "@features/commissioning/utils/shareSizeComposition";
import type { ShareSizeComponent } from "@shared/api/generated/models";
import { ComponentsIcon } from "@shared/icons";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { widthForNames } from "@shared/utils/nameColumnWidth";
import { Button, Flex } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { isNewRow } from "@shared/tables";

interface SizeRow extends TableRecord {
  size?: string;
  variation_type?: string;
  valid_from?: string | null;
  valid_until?: string | null;
  is_component?: boolean;
  components?: readonly ShareSizeComponent[];
}

/**
 * The button to the sizes a size is packed from, green for a composed size,
 * with its composition beside it. A size that is part of another one can't be
 * composed itself, and one with no other size beside it has nothing to be
 * packed from: neither gets the button, unless it is composed already and its
 * components may need taking out.
 */
export function useSizeCompositionColumn<T extends SizeRow>(
  rows: T[],
  onOpen: (record: T) => void,
): EditableColumnConfig<T> {
  const { t } = useTranslation();
  return useMemo(() => {
    const canBeComposed = (record: T) =>
      isComposedSize(record) ||
      (!record.is_component && possibleComponents(rows, record).length > 0);
    return {
      title: (
        <div className="text-xs">
          {t("commissioning.variation_type")}
          <ToolTipIcon title={t("tooltip.variation_type")} />
        </div>
      ),
      dataIndex: "variation_type",
      key: "variation_type",
      // Each "2 × name" of a composition stands on one line beside the button.
      width: widthForNames(
        "12em",
        rows.flatMap((row) =>
          (row.components ?? []).map(
            ({ quantity, size_name }) => size_name && `${quantity} × ${size_name}`,
          ),
        ),
        { besideName: 2.5 },
      ),
      readOnly: true,
      disabled: true,
      align: "left",
      render: (_: unknown, record: T) => {
        if (isNewRow(record) || !record.id || !canBeComposed(record)) {
          return null;
        }
        const composed = isComposedSize(record);
        const label = composed
          ? t("commissioning.virtual_components_button.virtual")
          : t("commissioning.virtual_components_button.physical");
        return (
          <Flex align="center" gap={4}>
            <Button
              type="link"
              size="small"
              icon={
                <ComponentsIcon
                  className={composed ? "text-success" : "color-text-primary"}
                />
              }
              onClick={() => onOpen(record)}
              title={label}
              aria-label={label}
            />
            {composed && <SizeComposition components={record.components ?? []} />}
          </Flex>
        );
      },
    };
  }, [rows, onOpen, t]);
}
