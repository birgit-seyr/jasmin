import { Alert, Button } from "antd";
import { useTranslation } from "react-i18next";

interface LoadFailedAlertProps {
  onRetry: () => void;
  /** Already-translated title, where the page names what failed to load. */
  title?: string;
}

/**
 * The banner a page shows in place of its content when a load failed, so a
 * failure never reads as "nothing here".
 */
export default function LoadFailedAlert({ onRetry, title }: LoadFailedAlertProps) {
  const { t } = useTranslation();
  return (
    <Alert
      type="error"
      showIcon
      title={title ?? t("table.load_failed_title")}
      description={t("table.load_failed_hint")}
      action={
        <Button size="small" onClick={onRetry}>
          {t("table.retry")}
        </Button>
      }
      className="editable-table-banner"
    />
  );
}
