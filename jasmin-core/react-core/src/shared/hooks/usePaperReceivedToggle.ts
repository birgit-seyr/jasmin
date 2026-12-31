import { useState } from "react";
import { useTranslation } from "react-i18next";
import { notify, todayApiDate } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

interface UsePaperReceivedToggleOptions {
  /** Current stored value (true once the ``*_paper_received_at`` field is set). */
  initialValue: boolean;
  /** Record id, or undefined while it loads (the toggle is a no-op then). */
  id: string | undefined;
  /** Persist the new value — the caller builds its own typed Orval mutation.
   *  ``value`` is the ISO date (paper received) or null (un-received). Its
   *  mutation sets ``meta: { silent: true }``, as this hook shows the error. */
  patch: (id: string, value: string | null) => Promise<unknown>;
  /** Run after a successful patch — typically a query invalidation. */
  onPatched: () => void;
}

/**
 * Optimistic "paper signature received" Switch handler, shared by the Members
 * (membership declaration) and Subscriptions (SEPA mandate) admin-confirmation modals.
 * Owns the local state + optimistic-set / revert-on-error + the error toast; the
 * feature passes in its own mutation, field, and invalidation, so this hook
 * stays in ``src/shared`` and imports no feature.
 */
export function usePaperReceivedToggle({
  initialValue,
  id,
  patch,
  onPatched,
}: UsePaperReceivedToggleOptions) {
  const { t } = useTranslation();
  const [paperReceived, setPaperReceived] = useState(initialValue);
  // A new stored value replaces the optimistic one.
  const [storedValue, setStoredValue] = useState(initialValue);
  if (initialValue !== storedValue) {
    setStoredValue(initialValue);
    setPaperReceived(initialValue);
  }

  const handlePaperToggle = async (checked: boolean) => {
    if (!id) return;
    setPaperReceived(checked); // optimistic
    try {
      await patch(id, checked ? todayApiDate() : null);
      onPatched();
    } catch (error) {
      setPaperReceived(!checked); // revert on failure
      notify.error(getErrorMessage(error, t("common.error")));
    }
  };

  return { paperReceived, handlePaperToggle };
}
