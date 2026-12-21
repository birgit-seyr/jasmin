import { Modal } from "antd";

import { SendIcon } from "@shared/icons";
import { ModalCancelSaveFooter } from "@shared/modals/shared";
import { CheckboxMultiSelectList } from "@shared/ui";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useCapability } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { OfferSendingStatus } from "@shared/api/generated/models";

type Reseller = Pick<OfferSendingStatus, "id" | "sent" | "sent_at"> & {
  name: string;
};

interface SendOffersModalProps {
  open: boolean;
  onClose: () => void;
  resellers: Reseller[];
  onSend: (resellerIds: string[]) => Promise<void>;
  year: number;
  week: number;
  offerGroupName?: string;
}

export default function SendOffersModal({
  open,
  onClose,
  resellers,
  onSend,
  year,
  week,
  offerGroupName,
}: SendOffersModalProps) {
  const { t } = useTranslation();
  const [sending, setSending] = useState(false);
  // Without email records no job is queued either: the first emails are out
  // when ``onSend`` returns.
  const queuesTheSend = useCapability("email_templates");

  // Initialize with all resellers selected (not already sent)
  const [selectedIds, setSelectedIds] = useState<string[]>(() =>
    resellers.filter((r) => !r.sent).map((r) => r.id)
  );

  // Reset to "all unsent selected" each time the modal OPENS — not on
  // every ``resellers`` array-identity change. The parent passes a new array
  // every render, so keying on ``resellers`` would wipe the office's manual
  // de-selections mid-session. ``resellers`` is read as of the open.
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setSelectedIds(resellers.filter((r) => !r.sent).map((r) => r.id));
    }
  }

  const notSentResellers = useMemo(
    () => resellers.filter((r) => !r.sent),
    [resellers]
  );

  const noneSelected = selectedIds.length === 0;

  const selectableItems = useMemo(
    () => notSentResellers.map((r) => ({ key: r.id, label: r.name })),
    [notSentResellers]
  );

  const handleSend = useCallback(async () => {
    if (selectedIds.length === 0) {
      notify.warning(t("commissioning.no_resellers_selected"));
      return;
    }

    setSending(true);
    try {
      await onSend(selectedIds);
      // The queued send is ASYNC (a Huey ``BackgroundJob``) so this toast
      // must NOT claim the work is done. The real status — per-reseller
      // success / failure / "already sent" — is shown by the
      // JobProgressDrawer that ``Offers.tsx`` opens on the parent side.
      if (queuesTheSend) notify.info(t("commissioning.offers_send_queued"));
      onClose();
    } catch (error) {
      notify.error(
        getErrorMessage(
          error,
          t("commissioning.failed_to_send_offers"),
        ),
      );
    } finally {
      setSending(false);
    }
  }, [selectedIds, onSend, onClose, queuesTheSend, t]);

  return (
    <Modal
      title={t("commissioning.send_offers_via_email")}
      open={open}
      onCancel={onClose}
      // Closing wouldn't stop the send, so the dialog stays until it is under way.
      closable={!sending}
      mask={{ closable: !sending }}
      keyboard={!sending}
      width={500}
      footer={
        <ModalCancelSaveFooter
          onCancel={onClose}
          onPrimary={handleSend}
          loading={sending}
          primaryDisabled={noneSelected}
          primaryIcon={<SendIcon />}
          primaryLabel={`${t("commissioning.send")} (${selectedIds.length})`}
        />
      }
    >
      <div className="mb-16">
        <p>
          {t(
            "commissioning.send_offers_description",
            { week, year }
          )}
          {offerGroupName && ` (${offerGroupName})`}
        </p>
      </div>

      {notSentResellers.length > 0 && (
        <CheckboxMultiSelectList
          items={selectableItems}
          selectedKeys={selectedIds}
          onChange={setSelectedIds}
          withSelectAll
        />
      )}

      {notSentResellers.length === 0 && (
        <div className="send-offers-modal__all-sent">
          {t("commissioning.all_offers_already_sent")}
        </div>
      )}

      {resellers.filter((r) => r.sent).length > 0 && (
        <div className="send-offers-modal__already-sent">
          <strong>
            {t("commissioning.already_sent")} (
            {resellers.filter((r) => r.sent).length}):
          </strong>
          <ul className="mt-8 mb-0 pl-20">
            {resellers
              .filter((r) => r.sent)
              .map((r) => (
                <li key={r.id}>{r.name}</li>
              ))}
          </ul>
        </div>
      )}
    </Modal>
  );
}
