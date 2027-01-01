import { Modal } from "antd";
import { useCallback, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

/**
 * Wraps the setters that switch the order shown, so that with amounts typed
 * but not saved the customer is asked first; the switch then drops them.
 * Setters called in one go (a new year sets the year and the week) share one
 * question and all apply on "discard". Closing or reloading the tab asks too,
 * with the browser's own question; leaving for another page of the app
 * doesn't.
 */
export function useDiscardPendingGuard(pendingCount: number) {
  const { t } = useTranslation();
  const [modal, contextHolder] = Modal.useModal();
  const queued = useRef<(() => void)[]>([]);

  const hasPending = pendingCount > 0;
  useEffect(() => {
    if (!hasPending) return;
    const askBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", askBeforeUnload);
    return () => window.removeEventListener("beforeunload", askBeforeUnload);
  }, [hasPending]);

  const guard = useCallback(
    <V,>(apply: (value: V) => void) =>
      (value: V) => {
        if (pendingCount === 0) {
          apply(value);
          return;
        }
        queued.current.push(() => apply(value));
        if (queued.current.length > 1) return;
        void modal.confirm({
          title: t("customer.unsaved_changes", { count: pendingCount }),
          content: t("customer.discard_pending_text"),
          okText: t("customer.discard"),
          cancelText: t("common.cancel"),
          onOk: () => {
            const switches = queued.current;
            queued.current = [];
            switches.forEach((run) => run());
          },
          onCancel: () => {
            queued.current = [];
          },
        });
      },
    [pendingCount, modal, t],
  );

  return { guard, contextHolder };
}
