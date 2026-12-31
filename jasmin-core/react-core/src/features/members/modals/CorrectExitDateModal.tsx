import {
  Alert,
  Checkbox,
  DatePicker,
  Form,
  Modal,
  Space,
  Typography,
} from "antd";
import type { Dayjs } from "dayjs";
import dayjs from "dayjs";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useDateFormat } from "@hooks/index";
import { commissioningMembersCorrectExitDateCreate } from "@shared/api/generated/commissioning/commissioning";
import type { Member } from "@shared/api/generated/models";
import { ModalCancelSaveFooter } from "@shared/modals/shared";
import { notify, toApiDate } from "@shared/utils";
import { getErrorCode, getErrorMessage } from "@shared/utils/apiError";

const { Title, Text } = Typography;

interface CorrectExitDateModalProps {
  open: boolean;
  onClose: () => void;
  memberId?: string | null;
  /** Shown above the form. */
  memberName?: string;
  /** The exit date recorded today, `YYYY-MM-DD`. */
  exitDate?: string | null;
  /** Fires with the updated member once the server answered. The modal closes
   *  itself on success. */
  onCorrected: (member: Member) => void;
}

/** Lets the office correct the exit date of a cancelled membership. */
export default function CorrectExitDateModal({
  open,
  onClose,
  memberId,
  memberName,
  exitDate,
  onCorrected,
}: CorrectExitDateModalProps) {
  const { t } = useTranslation();
  const { dateFormat } = useDateFormat();
  const recordedDate = exitDate ? dayjs(exitDate) : null;
  const [effectiveAt, setEffectiveAt] = useState<Dayjs | null>(recordedDate);
  const [force, setForce] = useState(false);
  const [loading, setLoading] = useState(false);

  // Start from the recorded date, without force, every open.
  const resetKey = JSON.stringify([open, memberId, exitDate]);
  const [previousResetKey, setPreviousResetKey] = useState(resetKey);
  if (resetKey !== previousResetKey) {
    setPreviousResetKey(resetKey);
    if (open) {
      setEffectiveAt(recordedDate);
      setForce(false);
    }
  }

  const handleSubmit = async () => {
    const newDate = toApiDate(effectiveAt);
    if (!memberId || !newDate) return;

    setLoading(true);
    try {
      const member = await commissioningMembersCorrectExitDateCreate(memberId, {
        effective_at: newDate,
        force,
      });
      notify.success(t("members.correct_exit_date_success"));
      onCorrected(member);
      onClose();
    } catch (err) {
      // The server's own texts for these two codes are about cancelling.
      switch (getErrorCode(err)) {
        case "member.has_active_subscriptions":
          notify.error(t("members.correct_exit_date_subs_error"));
          break;
        case "member.subscription_under_notice":
          notify.error(t("members.correct_exit_date_notice_error"));
          break;
        default:
          notify.error(
            getErrorMessage(err, t("members.correct_exit_date_error")),
          );
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal
      title={t("members.correct_exit_date")}
      open={open}
      onCancel={onClose}
      footer={
        <ModalCancelSaveFooter
          onCancel={onClose}
          onPrimary={handleSubmit}
          loading={loading}
          primaryDisabled={!effectiveAt}
        />
      }
      width={560}
      destroyOnHidden
    >
      <Space orientation="vertical" size="medium" className="w-full">
        {memberName && (
          <Title level={5} className="m-0">
            {memberName}
          </Title>
        )}

        <Alert
          type="info"
          showIcon
          title={
            <ul className="mb-0 pl-20">
              <li>{t("members.correct_exit_date_hint_coop")}</li>
              <li>{t("members.correct_exit_date_hint_subs")}</li>
              <li>{t("members.correct_exit_date_hint_email")}</li>
            </ul>
          }
        />

        <Form layout="vertical" disabled={loading}>
          <Form.Item
            label={t("members.cancel_membership_effective_at")}
            required
          >
            <DatePicker
              value={effectiveAt}
              onChange={setEffectiveAt}
              format={dateFormat}
              className="w-full"
              aria-label={t("members.cancel_membership_effective_at")}
              aria-required
            />
          </Form.Item>
          <Form.Item className="mb-0">
            <Checkbox
              checked={force}
              onChange={(e) => setForce(e.target.checked)}
            >
              {t("members.correct_exit_date_force")}
            </Checkbox>
            <Text type="secondary" className="d-block text-12">
              {t("members.correct_exit_date_force_hint")}
            </Text>
          </Form.Item>
        </Form>
      </Space>
    </Modal>
  );
}
