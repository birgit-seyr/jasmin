import {
  Button,
  Descriptions,
  Divider,
  Flex,
  Form,
  Input,
  Typography,
} from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  useCommissioningMyCustomerDataPartialUpdate,
  useCommissioningMyCustomerDataRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  MyCustomerDataRead,
  PatchedMyCustomerDataUpdateRequest,
} from "@shared/api/generated/models";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import StoredOrEditField from "./StoredOrEditField";
import { LoadFailedAlert, LoadingState } from "@shared/ui";

const { Title } = Typography;

const CUSTOMER_EDITABLE_FIELDS = [
  "company_name",
  "first_name",
  "last_name",
  "address",
  "zip_code",
  "city",
  "country",
  "email",
  "email_2",
  "email_3",
  "order_email",
  "phone",
  "phone_2",
  "phone_3",
  "uid",
] as const;

/**
 * Customer-self-edit surface backed by
 * ``commissioning/my_customer_data/``. Edits land on the linked
 * ``ContactEntity`` — Reseller-level fields (customer_number,
 * invoice_*, *_via_email channel flags) stay office-only and
 * appear here only as read-only "Stammdaten".
 *
 * IBAN is the only encrypted field on this surface: it shows as stored or
 * not, never as a value ({@link StoredOrEditField}).
 */
export default function CustomerSection({ onSaved }: { onSaved: () => void }) {
  const { t } = useTranslation();
  const [form] = Form.useForm();
  const [editingIban, setEditingIban] = useState(false);

  const { data, isLoading, refetch } = useCommissioningMyCustomerDataRetrieve();

  const { mutate, isPending } = useCommissioningMyCustomerDataPartialUpdate({
    mutation: {
      meta: { silent: true },
      onSuccess: () => {
        notify.success(t("profile.saved"));
        setEditingIban(false);
        onSaved();
      },
      onError: (error) => {
        notify.error(getErrorMessage(error, t("profile.save_error")));
      },
    },
  });

  if (isLoading) return <LoadingState />;
  // A failed refetch keeps the data, and the form what was typed in it.
  if (!data) {
    return (
      <LoadFailedAlert
        title={t("profile.load_error")}
        onRetry={() => void refetch()}
      />
    );
  }

  const initialValues = Object.fromEntries(
    CUSTOMER_EDITABLE_FIELDS.map((field: keyof MyCustomerDataRead) => [
      field,
      (data[field] ?? "") as string,
    ]),
  );

  const onFinish = (values: PatchedMyCustomerDataUpdateRequest) => {
    const payload = { ...values };
    if (!editingIban) delete payload.iban;
    mutate({ data: payload });
  };

  // Once orders or documents use the customer, the server refuses a change
  // of the name and address, for the office too.
  const nameAndAddressLocked = data.name_and_address_locked;

  return (
    <div>
      <Title level={5} className="mt-0">
        {t("profile.customer_data")}
      </Title>

      <Form
        form={form}
        layout="vertical"
        initialValues={initialValues}
        onFinish={onFinish}
        key={JSON.stringify(initialValues)}
      >
        <Form.Item
          name="company_name"
          label={t("profile.company_name")}
          extra={
            nameAndAddressLocked ? t("profile.name_and_address_locked") : null
          }
        >
          <Input disabled={nameAndAddressLocked} />
        </Form.Item>
        <Flex gap="medium">
          <Form.Item
            name="first_name"
            label={t("profile.first_name")}
            className="flex-1"
          >
            <Input disabled={nameAndAddressLocked} />
          </Form.Item>
          <Form.Item
            name="last_name"
            label={t("profile.last_name")}
            className="flex-1"
          >
            <Input disabled={nameAndAddressLocked} />
          </Form.Item>
        </Flex>

        <Form.Item name="address" label={t("profile.address")}>
          <Input disabled={nameAndAddressLocked} />
        </Form.Item>
        <Flex gap="medium">
          <Form.Item
            name="zip_code"
            label={t("profile.zip_code")}
            className="flex-1"
          >
            <Input disabled={nameAndAddressLocked} />
          </Form.Item>
          <Form.Item
            name="city"
            label={t("profile.city")}
            className="profile-city-field"
          >
            <Input disabled={nameAndAddressLocked} />
          </Form.Item>
        </Flex>
        <Form.Item name="country" label={t("profile.country")}>
          <Input />
        </Form.Item>

        <Title level={5}>
          {t("profile.email_addresses")}
        </Title>
        <Form.Item
          name="email"
          label={t("profile.email")}
          rules={[{ type: "email" }]}
        >
          <Input />
        </Form.Item>
        <Form.Item
          name="email_2"
          label={t("profile.email_2")}
        >
          <Input />
        </Form.Item>
        <Form.Item
          name="email_3"
          label={t("profile.email_3")}
        >
          <Input />
        </Form.Item>
        <Form.Item
          name="order_email"
          label={t("profile.order_email")}
          rules={[{ type: "email" }]}
        >
          <Input />
        </Form.Item>

        <Title level={5}>{t("profile.phone_numbers")}</Title>
        <Form.Item name="phone" label={t("profile.phone")}>
          <Input />
        </Form.Item>
        <Form.Item name="phone_2" label={t("profile.phone_2")}>
          <Input />
        </Form.Item>
        <Form.Item name="phone_3" label={t("profile.phone_3")}>
          <Input />
        </Form.Item>

        <Form.Item name="uid" label={t("gdpr.uid")}>
          <Input />
        </Form.Item>

        <StoredOrEditField
          name="iban"
          label="IBAN"
          stored={Boolean(data.iban_stored)}
          editing={editingIban}
          onStartEdit={() => setEditingIban(true)}
          onCancelEdit={() => {
            form.setFieldValue("iban", "");
            setEditingIban(false);
          }}
        />

        <Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            loading={isPending}
            className="primary-hover-shade-button"
          >
            {t("common.save")}
          </Button>
        </Form.Item>
      </Form>

      <Divider />
      <Title level={5}>{t("profile.customer_facts")}</Title>
      <Descriptions column={1} bordered size="small">
        <Descriptions.Item label={t("gdpr.customer_number")}>
          {data.customer_number ?? "-"}
        </Descriptions.Item>
      </Descriptions>
    </div>
  );
}
