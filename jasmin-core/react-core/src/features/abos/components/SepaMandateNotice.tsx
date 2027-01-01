import { Alert, Button } from "antd";
import { useTranslation } from "react-i18next";
import type { LoadState } from "@features/members/utils/loadState";
import { LoadFailedAlert } from "@shared/ui";

interface SepaMandateNoticeProps {
  /** Whether the member's billing profiles are known yet. */
  loadState: LoadState;
  /** The member subscribes for themselves. */
  selfService: boolean;
  onRetry: () => void;
  onSetUp: () => void;
}

/**
 * Shown while no usable SEPA mandate is known: that it is missing, with its
 * setup, or that it couldn't be looked up. Nothing while that is loading.
 */
export default function SepaMandateNotice({
  loadState,
  selfService,
  onRetry,
  onSetUp,
}: SepaMandateNoticeProps) {
  const { t } = useTranslation();

  if (loadState === "loading") return null;
  if (loadState === "failed") return <LoadFailedAlert onRetry={onRetry} />;
  return (
    <Alert
      type="warning"
      showIcon
      className="mt-12"
      title={t(
        selfService
          ? "abos.sepa_mandate_missing_self"
          : "abos.sepa_mandate_missing",
      )}
      action={
        <Button size="small" type="primary" onClick={onSetUp}>
          {t("abos.set_up_sepa_mandate")}
        </Button>
      }
    />
  );
}
