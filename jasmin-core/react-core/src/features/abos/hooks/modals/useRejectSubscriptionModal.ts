import { commissioningAbosRejectCreate } from "@shared/api/generated/commissioning/commissioning";
import { useRejectModal } from "@hooks/useRejectModal";
import type { SubscriptionRecord } from "@features/abos/pages/types";

/**
 * The subscriptions' reject modal — a thin domain wrapper over the shared
 * ``useRejectModal`` hook. Injects the subscription reject call
 * (``SubscriptionViewSet.reject``) + i18n keys and re-exports the generic
 * surface under the subscription names the page reads.
 */
export const useRejectSubscriptionModal = () => {
  const modal = useRejectModal<SubscriptionRecord>({
    rejectFn: (id, reason) => commissioningAbosRejectCreate(id, { reason }),
    successKey: "members.reject_success",
    errorKey: "members.reject_error",
  });

  return {
    isRejectModalOpen: modal.isOpen,
    selectedSubscriptionForRejection: modal.selectedItem,
    loading: modal.loading,
    reason: modal.reason,
    setReason: modal.setReason,
    handleOpenRejectModal: modal.handleOpen,
    handleCloseRejectModal: modal.handleClose,
    rejectSubscription: modal.reject,
  };
};
