import { useQueryClient } from "@tanstack/react-query";
import type { Editor } from "@tiptap/react";
import {
  Button,
  Card,
  Col,
  Collapse,
  Input,
  Modal,
  Row,
  Space,
  Tag,
  Typography,
} from "antd";
import { useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  PatchedEmailTemplateUpdateRequest,
  TestSendRequest,
} from "@shared/api/generated/models";
import {
  getNotificationsEmailTemplatesListQueryKey,
  getNotificationsEmailTemplatesRetrieveQueryKey,
  useNotificationsEmailTemplatesPartialUpdate,
  useNotificationsEmailTemplatesReset,
  useNotificationsEmailTemplatesRetrieve,
  useNotificationsEmailTemplatesTestSend,
} from "@shared/api/generated/notifications/notifications";
import { ResetIcon, SendIcon } from "@shared/icons";
import RichTextEditor from "@shared/richText/RichTextEditor";
import {
  chipsToPlaceholders,
  chipsToPlainText,
  placeholdersToChips,
  plainTextToChips,
} from "@shared/richText/templateVariables";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { ClickableTag, LoadingState, ToolTipIcon } from "@shared/ui";

const { Text, Paragraph } = Typography;

interface Props {
  slug: string | null;
  onClose: () => void;
}

export default function EmailTemplateEditorModal({ slug, onClose }: Props) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [subjectHtml, setSubjectHtml] = useState("");
  const [bodyHtml, setBodyHtml] = useState("");
  const [testRecipient, setTestRecipient] = useState("");
  const [activeField, setActiveField] = useState<"subject" | "body_html">(
    "body_html",
  );

  const subjectEditorRef = useRef<Editor | null>(null);
  const bodyEditorRef = useRef<Editor | null>(null);

  const { data: detail, isLoading } = useNotificationsEmailTemplatesRetrieve(
    slug ?? "",
    undefined,
    {
      query: {
        // Modal stays mounted across openings — disable when no slug
        // and don't keep stale detail data between two different
        // templates.
        enabled: !!slug,
        staleTime: 0,
        gcTime: 0,
      },
    },
  );

  const labelByName = useMemo(() => {
    const map: Record<string, string> = {};
    detail?.variables.forEach((v) => {
      map[v.name] = v.label;
    });
    return map;
  }, [detail]);

  // Rendered reference copy of the shipped default — the same content the
  // tenant would get if they hit "Reset to default". Server returns it
  // already resolved to the tenant's language (``_tenant_language()`` in
  // apps/notifications/viewsets.py), so this stays in sync with whatever
  // language the email is actually sent in.
  const defaultSubjectChips = useMemo(
    () => plainTextToChips(detail?.default_subject ?? "", labelByName),
    [detail?.default_subject, labelByName],
  );
  const defaultBodyChips = useMemo(
    () => placeholdersToChips(detail?.default_body_html ?? "", labelByName),
    [detail?.default_body_html, labelByName],
  );

  // Reset all local state whenever the slug changes (or modal closes)
  // so a freshly opened modal never shows the previous template's content.
  const [syncedSlug, setSyncedSlug] = useState(slug);
  if (slug !== syncedSlug) {
    setSyncedSlug(slug);
    setSubjectHtml("");
    setBodyHtml("");
    setTestRecipient("");
  }

  const [syncedDetail, setSyncedDetail] = useState<typeof detail>(undefined);
  if (detail !== syncedDetail) {
    setSyncedDetail(detail);
    if (detail) {
      setSubjectHtml(plainTextToChips(detail.subject, labelByName));
      setBodyHtml(placeholdersToChips(detail.body_html, labelByName));
    }
  }

  const buildPayload = (): PatchedEmailTemplateUpdateRequest => ({
    subject: chipsToPlainText(subjectHtml),
    body_html: chipsToPlaceholders(bodyHtml),
    body_text: detail?.body_text ?? "",
  });

  const saveMutation = useNotificationsEmailTemplatesPartialUpdate({
    mutation: {
      meta: { silent: true },
      onSuccess: (data) => {
        notify.success(t("email_templates.saved"));
        queryClient.setQueryData(
          getNotificationsEmailTemplatesRetrieveQueryKey(slug!),
          data,
        );
        void queryClient.invalidateQueries({
          queryKey: getNotificationsEmailTemplatesListQueryKey(),
        });
      },
      onError: (err) =>
        notify.error(getErrorMessage(err, t("email_templates.save_error"))),
    },
  });

  const resetMutation = useNotificationsEmailTemplatesReset({
    mutation: {
      meta: { silent: true },
      onSuccess: (data) => {
        setSubjectHtml(plainTextToChips(data.subject, labelByName));
        setBodyHtml(placeholdersToChips(data.body_html, labelByName));
        queryClient.setQueryData(
          getNotificationsEmailTemplatesRetrieveQueryKey(slug!),
          data,
        );
        void queryClient.invalidateQueries({
          queryKey: getNotificationsEmailTemplatesListQueryKey(),
        });
        notify.success(t("email_templates.reset_done"));
      },
      onError: (err) =>
        notify.error(getErrorMessage(err, t("email_templates.reset_error"))),
    },
  });

  const testMutation = useNotificationsEmailTemplatesTestSend({
    mutation: {
      meta: { silent: true },
      onSuccess: (data) => notify.success(data.detail),
      onError: (err) =>
        notify.error(getErrorMessage(err, t("email_templates.test_error"))),
    },
  });

  const insertVariable = (name: string, label: string) => {
    const ref = activeField === "subject" ? subjectEditorRef : bodyEditorRef;
    ref.current
      ?.chain()
      .focus()
      .insertContent({ type: "tplVar", attrs: { name, label } })
      .run();
  };

  // Label + description in the registry are hardcoded German. Look up
  // a per-slug translation first, fall back to the backend value if no
  // override exists. Dots in the slug are the i18next nesting
  // separator, so substitute "_" to keep the key flat.
  const slugKey = detail ? detail.slug.replace(/\./g, "_") : "";
  const localizedLabel = detail
    ? t(`email_templates.label.${slugKey}`, { defaultValue: detail.label })
    : "";
  const localizedDescription = detail
    ? t(`email_templates.description.${slugKey}`, {
        defaultValue: detail.description,
      })
    : "";

  return (
    <Modal
      open={!!slug}
      onCancel={onClose}
      destroyOnHidden
      width={1100}
      title={
        detail
          ? t("email_templates.editor_title", { label: localizedLabel })
          : t("email_templates.editor")
      }
      footer={[
        <Button
          key="reset"
          icon={<ResetIcon />}
          danger
          disabled={!detail?.is_customized}
          loading={resetMutation.isPending}
          onClick={() => slug && resetMutation.mutate({ slug })}
        >
          {t("email_templates.reset_to_default")}
        </Button>,
        <Button key="cancel" onClick={onClose}>
          {t("common.cancel")}
        </Button>,
        <Button
          key="save"
          type="primary"
          loading={saveMutation.isPending}
          onClick={() =>
            slug && saveMutation.mutate({ slug, data: buildPayload() })
          }
        >
          {t("common.save")}
        </Button>,
      ]}
    >
      {isLoading || !detail ? (
        <LoadingState />
      ) : (
        <Row gutter={16}>
          <Col span={16}>
            <Space orientation="vertical" size="medium" className="w-full">
              <Paragraph type="secondary" className="mb-0">
                {localizedDescription}
              </Paragraph>

              <div className="email-tpl-subject">
                <Text strong>{t("email_templates.subject")}</Text>
                <RichTextEditor
                  editorRef={subjectEditorRef}
                  singleLine
                  variables
                  value={subjectHtml}
                  onChange={setSubjectHtml}
                  onFocus={() => setActiveField("subject")}
                  placeholder={detail.default_subject}
                  ariaLabel={t("email_templates.subject")}
                />
              </div>

              <div className="email-tpl-editor">
                <RichTextEditor
                  editorRef={bodyEditorRef}
                  variables
                  value={bodyHtml}
                  onChange={setBodyHtml}
                  onFocus={() => setActiveField("body_html")}
                  ariaLabel={t("email_templates.body")}
                  className="mt-4"
                />
              </div>

              <Collapse
                size="small"
                items={[
                  {
                    key: "default",
                    label: (
                      <Space size={8}>
                        <Text strong>{t("email_templates.show_default")}</Text>
                        <Tag>{detail.language.toUpperCase()}</Tag>
                      </Space>
                    ),
                    children: (
                      <Space
                        orientation="vertical"
                        size="small"
                        className="w-full"
                      >
                        <Paragraph type="secondary" className="mb-4 text-12">
                          {t("email_templates.default_reference_help")}
                        </Paragraph>

                        <div className="email-tpl-default-subject">
                          <Text type="secondary" className="text-12">
                            {t("email_templates.subject")}
                          </Text>
                          <RichTextEditor
                            singleLine
                            variables
                            readOnly
                            value={defaultSubjectChips}
                            ariaLabel={t("email_templates.default_subject")}
                          />
                        </div>

                        <div className="email-tpl-default-body">
                          <Text type="secondary" className="text-12">
                            {t("email_templates.body")}
                          </Text>
                          <RichTextEditor
                            variables
                            readOnly
                            value={defaultBodyChips}
                            ariaLabel={t("email_templates.default_body")}
                            className="mt-4"
                          />
                        </div>
                      </Space>
                    ),
                  },
                ]}
              />

              <Space>
                <Input
                  placeholder={t("email_templates.test_recipient")}
                  value={testRecipient}
                  onChange={(e) => setTestRecipient(e.target.value)}
                  className="email-tpl-test-recipient"
                />
                <Button
                  icon={<SendIcon />}
                  onClick={() => {
                    if (!slug) return;
                    const body: TestSendRequest = testRecipient
                      ? { recipient: testRecipient }
                      : {};
                    testMutation.mutate({ slug, data: body });
                  }}
                  loading={testMutation.isPending}
                >
                  {t("email_templates.send_test")}
                </Button>
              </Space>
            </Space>
          </Col>

          <Col span={8}>
            <Card size="small" title={t("email_templates.variables")}>
              <Paragraph type="secondary" className="mb-8 text-12">
                {t("email_templates.variables_help")}
              </Paragraph>
              <Space wrap size={[6, 6]}>
                {detail.variables.map((v) => (
                  <span key={v.name}>
                    <ClickableTag
                      color="geekblue"
                      onClick={() => insertVariable(v.name, v.label)}
                    >
                      {v.label}
                    </ClickableTag>
                    <ToolTipIcon
                      title={`${v.description ? `${v.description} ` : ""}{{ ${v.name} }}`}
                    />
                  </span>
                ))}
              </Space>
            </Card>
          </Col>
        </Row>
      )}
    </Modal>
  );
}
