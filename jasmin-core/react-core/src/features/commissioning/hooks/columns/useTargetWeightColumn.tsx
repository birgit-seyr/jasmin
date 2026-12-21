import { useNumberFormat, useShareTypeVariationSizeOptions } from "@hooks/index";
import type { ShareTypeVariation } from "@shared/api/generated/models";
import { EditIcon } from "@shared/icons";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import { Button, Space } from "antd";
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import ShareTypeVariationTargetWeightModal from "../../modals/ShareTypeVariationTargetWeightModal";
import { isComposedSize } from "../../utils/shareSizeComposition";
import { isNewRow } from "@shared/tables";

type SizeRecord = TableRecord &
  Partial<
    Pick<
      ShareTypeVariation,
      | "size"
      | "size_name"
      | "variation_type"
      | "active_target_weight"
      | "valid_from"
      | "valid_until"
    >
  >;

/**
 * The target weight column of the size table — the weight in effect on the
 * list's date and the button to the size's target weights — and the modal
 * they are edited in. A virtual size weighs what the sizes it is made of
 * weigh, so it has none of its own. ``onSave`` runs after a target weight is
 * saved, for the size list behind it, whose rows carry the weight in effect.
 */
export function useTargetWeightColumn<T extends SizeRecord>(
  onSave: () => void,
): { column: EditableColumnConfig<T>; modal: ReactNode } {
  const { t } = useTranslation();
  const { format } = useNumberFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const [selected, setSelected] = useState<T | null>(null);
  const close = useCallback(() => setSelected(null), []);

  const column = useMemo<EditableColumnConfig<T>>(
    () => ({
      title: t("commissioning.target_weight"),
      dataIndex: "active_target_weight",
      key: "active_target_weight",
      inputType: "text",
      disabled: true,
      readOnly: true,
      width: "9em",
      align: "center",
      render: (weight: unknown, record: T) => {
        if (isNewRow(record)) return null;
        if (isComposedSize(record)) return "—";
        return (
          <Space size="small">
            <span className="table-value-before-button">
              {weight != null && weight !== ""
                ? `${format(Number(weight), 3)} kg`
                : null}
            </span>
            <Button
              type="primary"
              size="small"
              icon={<EditIcon />}
              title={t("commissioning.configure_target_weights")}
              aria-label={t("commissioning.configure_target_weights")}
              onClick={() => setSelected(record)}
            />
          </Space>
        );
      },
    }),
    [t, format],
  );

  const modal = (
    <ShareTypeVariationTargetWeightModal
      visible={selected !== null}
      onClose={close}
      share_type_variation={selected?.id ? String(selected.id) : null}
      share_type_variation_name={
        selected
          ? getShareTypeVariationSizeLabel(selected.size ?? "", selected.size_name)
          : ""
      }
      sizeValidity={selected}
      onSave={onSave}
    />
  );
  return { column, modal };
}
