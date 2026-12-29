import { LoadFailedAlert } from "@/shared/ui";

/**
 * The banner above the grid when the page's query failed and can be retried;
 * not while a retry is under way.
 */
export default function TableLoadFailed({
  failed,
  loading,
  onRetry,
}: {
  failed?: boolean;
  loading: boolean;
  onRetry?: () => void;
}) {
  if (!failed || loading || !onRetry) return null;
  return <LoadFailedAlert onRetry={onRetry} />;
}
