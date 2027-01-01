import { DatePicker, Form, Modal } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { paymentsBillingRunsCreate } from "@shared/api/generated/payments-—-billing-runs/payments-—-billing-runs";
import { notify, toApiDate } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { ToolTipIcon } from "@shared/ui";
import { useTenant } from "@hooks/index";
import { useDateFormat } from "@hooks/index";

interface FormValues {
  period_month: Dayjs;
  collection_date: Dayjs;
}

interface CreateBillingRunModalProps {
  open: boolean;
  /** The billing month to start with, if any. */
  initialMonth?: Dayjs | null;
  onClose: () => void;
  /** Called after a run was created successfully (parent refreshes the list). */
  onCreated: () => void;
}

export function CreateBillingRunModal({
  open,
  initialMonth = null,
  onClose,
  onCreated,
}: CreateBillingRunModalProps) {
  const { t } = useTranslation();
  const [form] = Form.useForm<FormValues>();
  const [submitting, setSubmitting] = useState(false);
  const { getSetting } = useTenant();
  const collectionDay = getSetting("sepa_collection_day_of_month", 5) || 5;
  const { dateFormat, monthFormat } = useDateFormat();
  // The SEPA collection date a billing month starts with: the tenant's
  // collection day of that month, never in the past. The office can change it.
  const defaultCollectionDate = (month: Dayjs) => {
    const today = dayjs().startOf("day");
    const candidate = month.date(collectionDay);
    return candidate.isBefore(today) ? today : candidate;
  };

  const handleCreate = async () => {
    let values: FormValues;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setSubmitting(true);
    try {
      const start = values.period_month.startOf("month");
      const end = values.period_month.endOf("month");
      await paymentsBillingRunsCreate({
        period_start: toApiDate(start)!,
        period_end: toApiDate(end)!,
        collection_date: toApiDate(values.collection_date)!,
      });
      notify.success(t("abos.debits_run_created"));
      form.resetFields();
      onClose();
      onCreated();
    } catch (err: unknown) {
      // Surface the backend's specific reason (getErrorMessage reads the Jasmin
      // {code, message} body; the i18n key is only the fallback).
      notify.error(getErrorMessage(err, t("abos.debits_run_create_error")));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      title={t("abos.debits_create_run")}
      open={open}
      onOk={handleCreate}
      onCancel={onClose}
      confirmLoading={submitting}
      okText={t("common.create")}
      cancelText={t("common.cancel")}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        preserve={false}
        initialValues={
          initialMonth
            ? {
                period_month: initialMonth,
                collection_date: defaultCollectionDate(initialMonth),
              }
            : undefined
        }
        onValuesChange={(changed: Partial<FormValues>) => {
          if (changed.period_month) {
            form.setFieldValue(
              "collection_date",
              defaultCollectionDate(changed.period_month),
            );
          }
        }}
      >
        <Form.Item
          name="period_month"
          label={
            <>
              {t("abos.debits_period_month")}
              <ToolTipIcon title={t("abos.debits_period_month_help")} />
            </>
          }
          rules={[{ required: true }]}
        >
          <DatePicker picker="month" format={monthFormat} className="w-full" />
        </Form.Item>
        <Form.Item
          name="collection_date"
          label={
            <>
              {t("abos.debits_collection_date")}
              <ToolTipIcon title={t("abos.debits_collection_date_help")} />
            </>
          }
          rules={[{ required: true }]}
        >
          {/* Disable past dates: a SEPA RequestedCollectionDate can't settle
              before today, so the backend rejects it (billing_run.invalid_
              collection_date). It rejects a date before the billing month too
              (billing_run.collection_before_period). Keep the picker in sync
              with both guards. */}
          <DatePicker
            className="w-full"
            format={dateFormat}
            disabledDate={(current) => {
              const month = form.getFieldValue("period_month") as
                | Dayjs
                | null
                | undefined;
              return (
                current.isBefore(dayjs().startOf("day")) ||
                (!!month && current.isBefore(month.startOf("month")))
              );
            }}
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}
