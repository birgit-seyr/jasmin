import { useTranslation } from "react-i18next";
import { EmptyHint } from "@/shared/ui";

/**
 * What a table without rows says. Nothing after a failed load: whether there
 * are rows isn't known then, and the banner above the table says so.
 */
export default function TableNoData({
  failed,
  loading,
}: {
  failed?: boolean;
  loading: boolean;
}) {
  const { t } = useTranslation();
  if (failed && !loading) return null;
  return <EmptyHint>{t("table.no_data")}</EmptyHint>;
}
