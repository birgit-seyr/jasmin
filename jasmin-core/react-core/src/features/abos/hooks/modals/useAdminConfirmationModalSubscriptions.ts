import { commissioningAbosConfirmCreate } from "@shared/api/generated/commissioning/commissioning";
import { useAdminConfirmationModal } from "@hooks/useAdminConfirmationModal";
import type { SubscriptionRecord } from "@features/abos/pages/types";

/**
 * The subscriptions' admin-confirmation modal — a thin domain wrapper over the
 * shared ``useAdminConfirmationModal`` hook. Injects the subscription confirm
 * call + i18n keys and re-exports the generic surface under the subscription
 * names the page and columns read. The confirm endpoint takes no body
 * (``request=None`` in the backend schema).
 */
export const useAdminConfirmationModalSubscriptions = () => {
  const modal = useAdminConfirmationModal<SubscriptionRecord>({
    confirmFn: (id) => commissioningAbosConfirmCreate(id),
    successKey: "members.admin_confirmation_success",
    errorKey: "members.admin_confirmation_error",
  });

  return {
    isAdminConfirmationModalOpen: modal.isOpen,
    selectedSubscriptionForConfirmation: modal.selectedItem,
    loading: modal.loading,
    handleOpenAdminConfirmationModal: modal.handleOpen,
    handleCloseAdminConfirmationModal: modal.handleClose,
    handleConfirmSubscription: modal.handleConfirm,
    confirmSubscription: modal.confirm,
    getAdminStatus: modal.getAdminStatus,
    getAdminStatusSorter: modal.getAdminStatusSorter,
  };
};
