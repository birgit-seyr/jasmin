import { useEffect, useState } from "react";
import { useParams, useNavigate, Link } from "react-router";
import { useTranslation } from "react-i18next";
import { Card, Form, Input, Button, Alert, Typography, Space } from "antd";
import {
  authInvitationsAcceptCreate,
  authInvitationsRetrieve,
} from "@shared/api/generated/auth/auth";
import type { InvitationVerifyResponse } from "@shared/api/generated/models";
import { PasswordIcon } from "@shared/icons";
import {
  getErrorCode,
  getErrorMessage,
  getErrorStatus,
} from "@shared/utils/apiError";
import { PASSWORD_MIN_LENGTH } from "@shared/utils/passwordPolicy";
import { PasswordStrengthMeter } from "../components/PasswordStrengthMeter";
import { passwordConfirmValidator } from "../utils/password";
import { LanguageSwitcher, LoadFailedAlert, LoadingState } from "@shared/ui";

const { Title, Text } = Typography;

interface SetPasswordValues {
  password: string;
  password_confirm: string;
}

export default function SetPasswordPage() {
  const { t } = useTranslation();
  const params = useParams<{ token: string }>();
  // Snapshot the token once — the URL gets scrubbed below, so later
  // renders must not depend on the route param still being there.
  const [token] = useState(() => params.token);
  const navigate = useNavigate();
  const [form] = Form.useForm<SetPasswordValues>();

  const [loading, setLoading] = useState(Boolean(token));
  const [submitting, setSubmitting] = useState(false);
  const [invitation, setInvitation] =
    useState<InvitationVerifyResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const shownError = token ? error : t("auth.set_password.missing_token");
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [success, setSuccess] = useState(false);
  const [password, setPassword] = useState("");

  // The invitation token in the URL IS the credential — scrub it from
  // the address bar so it doesn't linger in browser history or sync.
  useEffect(() => {
    if (params.token) {
      window.history.replaceState(null, "", "/set-password");
    }
  }, [params.token]);

  useEffect(() => {
    if (!token) return;
    authInvitationsRetrieve(token)
      .then(setInvitation)
      .catch((err: unknown) => {
        // 404 is the server's word on the link: unknown, expired, used, or
        // mangled on its way. Anything else is a passing failure.
        const linkInvalid = getErrorStatus(err) === 404;
        if (linkInvalid) setError(t("auth.set_password.invalid_link"));
        setLoadFailed(!linkInvalid);
      })
      .finally(() => setLoading(false));
  }, [token, t, loadAttempt]);

  // The token is no longer in the address bar, so a reload couldn't retry.
  const retryLoad = () => {
    setLoading(true);
    setLoadFailed(false);
    setLoadAttempt((attempt) => attempt + 1);
  };

  // Redirect to /login after a short success message. Driven by an effect
  // (not a bare setTimeout in the handler) so the timer is cleaned up if the
  // component unmounts first — otherwise navigate() can fire after unmount.
  useEffect(() => {
    if (!success) return;
    const timer = setTimeout(() => {
      void navigate("/login");
    }, 1800);
    return () => clearTimeout(timer);
  }, [success, navigate]);

  const handleSubmit = async (values: SetPasswordValues) => {
    setError(null);
    setSubmitting(true);
    try {
      await authInvitationsAcceptCreate({
        token: token!,
        password: values.password,
      });
      setSuccess(true);
    } catch (err: unknown) {
      if (getErrorCode(err) === "invitation.invalid") {
        // Expired, cancelled or sent again since the page was opened: no
        // password can be set with this link any more.
        setInvitation(null);
        setError(t("auth.set_password.invalid_link"));
      } else {
        setError(getErrorMessage(err, t("auth.set_password.error")));
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="auth-page">
        <LoadingState />
      </div>
    );
  }

  return (
    // Invitation emails land here signed out, so the page offers the language
    // switcher instead of only following the browser.
    <div className="auth-page auth-page--with-language">
      <div className="auth-language-switcher">
        <LanguageSwitcher />
      </div>
      <Card className="auth-card">
        <Space orientation="vertical" size="large" className="w-full">
          <div className="text-center">
            <Title level={3} className="mb-4">
              {t("auth.set_password.welcome")}
              {invitation?.first_name ? `, ${invitation.first_name}` : ""}!
            </Title>
            {invitation?.tenant_name && (
              <Text type="secondary">
                {t("auth.set_password.invited_to", {
                  tenant: invitation.tenant_name,
                })}
              </Text>
            )}
          </div>

          {shownError && <Alert type="error" title={shownError} showIcon />}
          {loadFailed && !invitation && !shownError && (
            <LoadFailedAlert onRetry={retryLoad} />
          )}

          {success ? (
            <Alert
              type="success"
              showIcon
              title={t("auth.set_password.success")}
            />
          ) : invitation ? (
            <Form
              form={form}
              layout="vertical"
              onFinish={handleSubmit}
              autoComplete="off"
            >
              <Form.Item label={t("auth.set_password.email")}>
                <Input
                  value={invitation.email}
                  disabled
                  aria-label={t("auth.set_password.email")}
                />
              </Form.Item>

              <Form.Item
                name="password"
                label={t("auth.set_password.choose_password")}
                rules={[
                  {
                    required: true,
                    message: t("auth.set_password.password_required"),
                  },
                  {
                    min: PASSWORD_MIN_LENGTH,
                    message: t("auth.set_password.password_min", {
                      min: PASSWORD_MIN_LENGTH,
                    }),
                  },
                ]}
              >
                <Input.Password
                  prefix={<PasswordIcon />}
                  onChange={(e) => setPassword(e.target.value)}
                  autoFocus
                />
              </Form.Item>

              <PasswordStrengthMeter
                password={password}
                hint={t("auth.set_password.password_hint", {
                  min: PASSWORD_MIN_LENGTH,
                })}
              />

              <Form.Item
                name="password_confirm"
                label={t("auth.set_password.confirm_password")}
                dependencies={["password"]}
                className="mt-16"
                rules={[
                  {
                    required: true,
                    message: t("auth.set_password.confirm_required"),
                  },
                  ({ getFieldValue }) =>
                    passwordConfirmValidator(
                      getFieldValue,
                      t("auth.set_password.mismatch"),
                    ),
                ]}
              >
                <Input.Password prefix={<PasswordIcon />} />
              </Form.Item>

              <Form.Item className="mb-0">
                <Button
                  type="primary"
                  htmlType="submit"
                  block
                  loading={submitting}
                >
                  {t("auth.set_password.submit")}
                </Button>
              </Form.Item>
            </Form>
          ) : null}

          <div className="text-center">
            <Link to="/login">{t("auth.forgot_password.back_to_login")}</Link>
          </div>
        </Space>
      </Card>
    </div>
  );
}
