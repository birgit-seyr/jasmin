import {
  Alert,
  Button,
  Descriptions,
  Form,
  Input,
  Modal,
  Space,
  Tabs,
  Typography,
} from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { authPartialUpdate } from "@shared/api/generated/auth/auth";
import { gdprRequestDeletionCreate } from "@shared/api/generated/gdpr/gdpr";
import { useAuth } from "@shared/contexts/AuthContext";
import { RoleTags, useRoles } from "@shared/auth";
import { useCapability } from "@hooks/index";
import { UserIcon, WarningIcon } from "@shared/icons";
import { notify } from "@shared/utils";
import { getServerErrorMessage } from "@shared/utils/apiError";
import TwoFactorPanel from "@shared/profile/TwoFactorPanel";
import MyDataTab from "./MyDataTab";

const { Paragraph } = Typography;

/** AntD's ``validateFields`` rejects with ``{ errorFields, ... }``; the form
 * already marks those fields, so a toast on top would only repeat them. */
function isFormValidationError(err: unknown): boolean {
  return (
    typeof err === "object" &&
    err !== null &&
    Array.isArray((err as { errorFields?: unknown }).errorFields)
  );
}

export type UserProfileTab = "profile" | "my_data" | "two_factor";

interface UserProfileModalProps {
  open: boolean;
  onClose: () => void;
  /**
   * Tab to land on when the modal opens. ``"profile"`` shows the
   * basic user data + edit; ``"my_data"`` jumps to the role-aware
   * editable surface (address, payment, consents, JSON-Export/Delete).
   */
  initialTab?: UserProfileTab;
}

export default function UserProfileModal({
  open,
  onClose,
  initialTab = "profile",
}: UserProfileModalProps) {
  const { t } = useTranslation();
  const { user, logout, updateUser } = useAuth();
  const { roles } = useRoles();
  const offersUserAccounts = useCapability("user_accounts");
  const offersGdpr = useCapability("gdpr");

  const [editMode, setEditMode] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const [deleteConfirmVisible, setDeleteConfirmVisible] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const handleSaveProfile = async () => {
    if (!user) return;
    setSaving(true);
    try {
      const values = await form.validateFields();
      await authPartialUpdate(String(user.id), values);
      updateUser({
        first_name: values.first_name,
        last_name: values.last_name,
      });
      notify.success(t("profile.saved"));
      setEditMode(false);
    } catch (err) {
      if (!isFormValidationError(err)) {
        notify.error(getServerErrorMessage(err) ?? t("profile.save_error"));
      }
    } finally {
      setSaving(false);
    }
  };

  const handleRequestDeletion = async () => {
    setDeleting(true);
    try {
      await gdprRequestDeletionCreate();
      setDeleteConfirmVisible(false);
      onClose();
      await logout();
    } catch (err) {
      notify.error(
        getServerErrorMessage(err) ?? t("gdpr.request_deletion_failed"),
      );
      setDeleting(false);
    }
  };

  const profileTab = (
    <div>
      {!editMode ? (
        <Descriptions column={1} bordered size="small">
          <Descriptions.Item label={t("profile.email")}>
            {user?.email}
          </Descriptions.Item>
          <Descriptions.Item label={t("profile.first_name")}>
            {user?.first_name}
          </Descriptions.Item>
          <Descriptions.Item label={t("profile.last_name")}>
            {user?.last_name}
          </Descriptions.Item>
          <Descriptions.Item label={t("profile.role")}>
            <RoleTags roles={roles} />
          </Descriptions.Item>
        </Descriptions>
      ) : (
        // The form exists only while editing: each edit starts from the
        // current name, and a cancelled edit leaves nothing behind.
        <Form
          form={form}
          layout="vertical"
          preserve={false}
          initialValues={{
            first_name: user?.first_name ?? "",
            last_name: user?.last_name ?? "",
          }}
        >
          <Form.Item
            name="first_name"
            label={t("profile.first_name")}
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            name="last_name"
            label={t("profile.last_name")}
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
        </Form>
      )}
      <div className="flex-end mt-16">
        {editMode ? (
          <Space>
            <Button onClick={() => setEditMode(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              type="primary"
              onClick={handleSaveProfile}
              loading={saving}
              className="primary-hover-shade-button"
            >
              {t("common.save")}
            </Button>
          </Space>
        ) : (
          <Button onClick={() => setEditMode(true)}>{t("common.edit")}</Button>
        )}
      </div>
    </div>
  );

  return (
    <Modal
      title={
        <span className="icon-title-row">
          <UserIcon />
          {t("profile.title")}
        </span>
      }
      open={open}
      onCancel={onClose}
      width={720}
      footer={null}
    >
      <Tabs
        // Re-key on open + initialTab so reopening the modal jumps to
        // the right tab without us having to mirror the state in
        // a useEffect.
        activeKey={undefined}
        defaultActiveKey={initialTab}
        key={`${open ? "open" : "closed"}-${initialTab}`}
        items={[
          ...(offersUserAccounts
            ? [
                {
                  key: "profile",
                  label: t("profile.tab_profile"),
                  children: profileTab,
                },
              ]
            : []),
          ...(offersGdpr
            ? [
                {
                  key: "my_data",
                  label: t("profile.tab_my_data"),
                  children: (
                    <MyDataTab
                      onRequestDeletion={() => setDeleteConfirmVisible(true)}
                      onLeave={onClose}
                    />
                  ),
                },
              ]
            : []),
          ...(offersUserAccounts
            ? [
                {
                  key: "two_factor",
                  label: t("profile.tab_two_factor"),
                  children: <TwoFactorPanel />,
                },
              ]
            : []),
        ]}
      />

      {/* Deletion Confirmation Modal */}
      <Modal
        title={
          <span className="icon-title-row">
            <WarningIcon className="text-error" />
            {t("gdpr.confirm_deletion_title")}
          </span>
        }
        open={deleteConfirmVisible}
        onCancel={() => setDeleteConfirmVisible(false)}
        footer={[
          <Button key="cancel" onClick={() => setDeleteConfirmVisible(false)}>
            {t("common.cancel")}
          </Button>,
          <Button
            key="delete"
            danger
            type="primary"
            loading={deleting}
            onClick={handleRequestDeletion}
          >
            {t("gdpr.confirm_delete")}
          </Button>,
        ]}
      >
        <Alert
          title={t("gdpr.deletion_warning")}
          description={t("gdpr.deletion_warning_description")}
          type="error"
          showIcon
          className="mb-16"
        />
        <Paragraph>{t("gdpr.deletion_consequences")}</Paragraph>
      </Modal>
    </Modal>
  );
}
