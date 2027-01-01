import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useVegetableSizeOptions } from "@hooks/index";
import type { RowBackup } from "@features/commissioning/utils/packingBackups";
import { getSizeLabelOrEmpty } from "@features/commissioning/utils/sizeLabel";

import { MobileCardMetricsRow } from "./primitives";

interface MobileCardBackupProps {
  backup: RowBackup;
  /** The backup's amounts, as metrics. */
  children: ReactNode;
}

/** A backup of a packing list's article, below the article's own amounts. */
export function MobileCardBackup({ backup, children }: MobileCardBackupProps) {
  const { t } = useTranslation();
  const { getVegetableSizeLabel } = useVegetableSizeOptions();
  const size = getSizeLabelOrEmpty(backup.size, getVegetableSizeLabel);
  return (
    <div>
      <div className="text-subline">
        {t("commissioning.backup")}: {backup.share_article_name}
        {size && ` ${size}`}
      </div>
      <MobileCardMetricsRow gap={16}>{children}</MobileCardMetricsRow>
    </div>
  );
}
