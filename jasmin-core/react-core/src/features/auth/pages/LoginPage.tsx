import { useSubscriptionTerm, useTenant } from "@hooks/index";
import FriendlyCaptcha, {
  type FriendlyCaptchaHandle,
} from "@shared/auth/FriendlyCaptcha";
import { useAuth } from "@shared/contexts/AuthContext";
import { PasswordIcon, TwoFactorIcon, UserIcon } from "@shared/icons";
import { AboutModal } from "@shared/modals";
import { LanguageSwitcher } from "@shared/ui";
import {
  getErrorCode,
  getErrorDetails,
  getErrorMessage,
} from "@shared/utils/apiError";
import {
  Alert,
  Button,
  Card,
  Flex,
  Form,
  Input,
  Space,
  Typography,
} from "antd";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { HomeScreenSignInNotice } from "../components/HomeScreenSignInNotice";
import { LoginTwoFactorSetup } from "../components/LoginTwoFactorSetup";
import { SessionNoticeAlert } from "../components/SessionNoticeAlert";
import { useLoginTwoFactorSetup } from "../hooks/useLoginTwoFactorSetup";

const { Title, Text } = Typography;

interface LoginFormValues {
  username: string;
  password: string;
}

/** The token a login refused for want of two-factor hands out for setting it
 *  up, or `null` for any other failure. */
function enrolmentTokenOf(err: unknown): string | null {
  if (getErrorCode(err) !== "auth.two_factor.enrolment_required") return null;
  const token = getErrorDetails(err)?.enrolment_token;
  return typeof token === "string" ? token : null;
}

const LoginPage = () => {
  const [form] = Form.useForm<LoginFormValues>();
  const [codeForm] = Form.useForm<{ code: string }>();
  const [localError, setLocalError] = useState("");

  // Two-step state. Default ``credentials``. When the server responds
  // with ``{ requires_2fa: true, challenge_token }`` we flip to
  // ``code`` and ask for the 6-digit TOTP. A role that needs 2FA and has none
  // goes through ``setup`` instead, then signs in from ``credentials`` again.
  const [step, setStep] = useState<"credentials" | "code" | "setup">(
    "credentials",
  );
  const [challengeToken, setChallengeToken] = useState<string | null>(null);

  // Friendly Captcha solution. Empty string when FC is disabled
  // (sitekey absent) or while the widget is still solving. The
  // backend ignores the field when FRIENDLY_CAPTCHA_ENABLED=False.
  const [captchaSolution, setCaptchaSolution] = useState("");
  const captchaRef = useRef<FriendlyCaptchaHandle>(null);
  const [aboutOpen, setAboutOpen] = useState(false);

  const { tenant, logoUrl, loading: tenantLoading } = useTenant();
  const { login, verifyTwoFactor, loading, error } = useAuth();
  const { t } = useTranslation();

  // Determine if we're on super admin domain
  const isSuperAdminDomain =
    tenant?.schema_name === "public" ||
    window.location.hostname === "admin.localhost";

  // Whether to show the trial-subscription card. A public trial registrant is
  // created as a trial member, so the card must respect BOTH trial flags — the
  // wholesale switch AND the "trials only for full members" restriction (which
  // disables the trial-member concept). Mirrors the backend derived predicate
  // ``allows_trial_subscriptions AND allows_trial_subscriptions_for_trial_members``.
  // Both ride on the anonymous /tenants/current/ payload; show by default, hide
  // only when the tenant explicitly opted out of either.
  const showTrialCard =
    tenant?.allows_trial_subscriptions !== false &&
    tenant?.allows_trial_subscriptions_for_trial_members !== false;
  // Public self-registration gate, from the anonymous /tenants/current/
  // payload; the register buttons enable only when the tenant opted in. The
  // server-side ``SelfRegistrationEnabled`` permission enforces the same flag
  // on /api/register/*, so this is convenience, not the boundary.
  const allowSelfRegistration = tenant?.allows_self_registration === true;
  // Trial length (in deliveries/weeks) for the trial card subtitle — read from
  // the anonymous tenant payload via the shared term hook.
  const { trialDurationInDeliveries } = useSubscriptionTerm();

  // The form keeps what was typed, so signing in again takes one click.
  const leaveTwoFactorSetup = (message = "") => {
    setStep("credentials");
    setLocalError(message);
  };
  const twoFactorSetup = useLoginTwoFactorSetup(leaveTwoFactorSetup);

  const handleLogin = async (values: LoginFormValues) => {
    setLocalError("");

    try {
      const response = await login({
        email: values.username,
        password: values.password,
        frc_captcha_solution: captchaSolution,
      });
      // Narrow the LoginOrChallengeResponse union: the 2FA branch is the
      // only member carrying requires_2fa/challenge_token.
      if ("requires_2fa" in response && response.challenge_token) {
        setChallengeToken(response.challenge_token);
        setStep("code");
        return;
      }
      // Navigation is handled by the auth context on the normal path.
    } catch (err: unknown) {
      const enrolmentToken = enrolmentTokenOf(err);
      if (enrolmentToken) {
        setStep("setup");
        void twoFactorSetup.start(enrolmentToken);
      } else {
        setLocalError(getErrorMessage(err, t("auth.login_card.login_failed")));
      }
    } finally {
      // The captcha token is spent either way; a retry needs a fresh one.
      captchaRef.current?.reset();
    }
  };

  const handleVerify = async (values: { code: string }) => {
    if (!challengeToken) return;
    setLocalError("");
    try {
      await verifyTwoFactor({
        challenge_token: challengeToken,
        code: values.code.trim(),
      });
      // Navigation is handled by the auth context.
    } catch (err: unknown) {
      setLocalError(getErrorMessage(err, t("auth.two_factor.error_verify")));
    }
  };

  const handleBackToCredentials = () => {
    setStep("credentials");
    setChallengeToken(null);
    setLocalError("");
    codeForm.resetFields();
  };

  if (tenantLoading) {
    return (
      <div className="flex-center h-screen">
        <div>{t("auth.login_card.loading_tenant")}</div>
      </div>
    );
  }

  // Show error from auth context or local error
  const displayError = error || localError;

  return (
    <div className="auth-page auth-page--with-language">
      <div className="auth-language-switcher">
        <LanguageSwitcher />
      </div>
      <div
        className={`auth-stack ${
          isSuperAdminDomain
            ? "auth-stack--single"
            : showTrialCard
              ? "auth-stack--triple"
              : "auth-stack--double"
        }`}
      >
        {/* Header banner: the tenant logo (or name), spanning the full
            width of the card row below. */}
        {(logoUrl || tenant?.name) && (
          <Card className="auth-card--shadow auth-banner">
            {logoUrl ? (
              <img
                src={logoUrl}
                alt={tenant?.name ?? t("common.logo")}
                width={200}
                height={75}
                fetchPriority="high"
                className="auth-banner-logo"
              />
            ) : (
              <Title level={3} className="m-0">
                {tenant?.name}
              </Title>
            )}
          </Card>
        )}

        <Flex
          className="auth-cards-row"
          justify="center"
          align="start"
          wrap
          gap="large"
        >
          {/* Login Card */}

          <Card className="auth-card auth-card--narrow auth-card--shadow">
            <Space orientation="vertical" size="large" className="w-full">
              <div className="text-center">
                <Title level={2}>
                  {isSuperAdminDomain
                    ? t("auth.login_card.super_admin")
                    : t("commissioning.welcome")}
                </Title>
                {tenant && (
                  <Text type="secondary">
                    {isSuperAdminDomain
                      ? t("auth.login_card.global_admin_access")
                      : `${t("auth.login_card.sign_in_to")} ${tenant.name}`}
                  </Text>
                )}
              </div>

              <SessionNoticeAlert />
              <HomeScreenSignInNotice />

              {displayError && (
                <Alert
                  title={displayError}
                  type="error"
                  showIcon
                  closable={{ onClose: () => setLocalError("") }}
                />
              )}

              {step === "credentials" && (
                <Form
                  form={form}
                  name="login"
                  onFinish={handleLogin}
                  layout="vertical"
                  size="large"
                >
                  <Form.Item
                    name="username"
                    // label={t("auth.login_card.email")}
                    rules={[
                      {
                        required: true,
                        message: t("auth.login_card.please_enter_email"),
                      },
                      {
                        type: "email",
                        message: t("auth.login_card.please_enter_valid_email"),
                      },
                    ]}
                  >
                    <Input
                      // Visible label is commented out (placeholder-only design)
                      // — give the field an accessible name for SR users.
                      aria-label={t("auth.login_card.email")}
                      prefix={<UserIcon />}
                      placeholder={
                        isSuperAdminDomain
                          ? `${t("auth.login_card.super_admin")} ${t("auth.login_card.email")}`
                          : t("auth.login_card.email")
                      }
                      autoComplete="username"
                    />
                  </Form.Item>

                  <Form.Item
                    name="password"
                    // label={t("auth.login_card.password")}
                    rules={[
                      {
                        required: true,
                        message: t("auth.login_card.please_enter_password"),
                      },
                    ]}
                  >
                    <Input.Password
                      aria-label={t("auth.login_card.password")}
                      prefix={<PasswordIcon />}
                      placeholder={t("auth.login_card.password")}
                      autoComplete="current-password"
                    />
                  </Form.Item>

                  <div className="auth-forgot-password">
                    <Link to="/forgot-password" className="text-13">
                      {t("auth.login_card.forgot_password")}
                    </Link>
                  </div>

                  <FriendlyCaptcha
                    ref={captchaRef}
                    onSolution={setCaptchaSolution}
                  />

                  <Form.Item>
                    <Button
                      type="primary"
                      htmlType="submit"
                      loading={loading}
                      block
                    >
                      {isSuperAdminDomain
                        ? t("auth.login_card.admin_sign_in")
                        : t("auth.login_card.sign_in")}
                    </Button>
                  </Form.Item>
                </Form>
              )}

              {step === "code" && (
                <Form
                  form={codeForm}
                  name="two-factor-code"
                  onFinish={handleVerify}
                  layout="vertical"
                  size="large"
                >
                  <Text strong>{t("auth.two_factor.prompt_title")}</Text>
                  <Text type="secondary" className="d-block">
                    {t("auth.two_factor.prompt_subtitle")}
                  </Text>
                  <Form.Item
                    name="code"
                    label={t("auth.two_factor.code_label")}
                    className="mt-16"
                    rules={[
                      {
                        required: true,
                        message: t("auth.two_factor.please_enter_code"),
                      },
                    ]}
                  >
                    <Input
                      prefix={<TwoFactorIcon />}
                      placeholder="123456"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      autoFocus
                      maxLength={20}
                    />
                  </Form.Item>
                  <Text type="secondary" className="text-12">
                    {t("auth.two_factor.recovery_hint")}
                  </Text>
                  <Form.Item className="mt-16">
                    <Button
                      type="primary"
                      htmlType="submit"
                      loading={loading}
                      block
                    >
                      {t("auth.two_factor.verify")}
                    </Button>
                  </Form.Item>
                  <Button type="link" block onClick={handleBackToCredentials}>
                    {t("auth.two_factor.back_to_password")}
                  </Button>
                </Form>
              )}

              {step === "setup" && (
                <LoginTwoFactorSetup
                  setup={twoFactorSetup.setup}
                  onLeave={leaveTwoFactorSetup}
                />
              )}
            </Space>
          </Card>
          {/* Registration Card */}
          {!isSuperAdminDomain && (
            <Card className="auth-card auth-card--narrow auth-card--shadow">
              <Space orientation="vertical" size="large" className="w-full">
                <div className="text-center">
                  <Title level={2}>{t("auth.registration.card_title")}</Title>
                  <p className="auth-card-subtitle">
                    {t("auth.registration.card_sub_title")}
                  </p>
                </div>
                <div className="auth-overview">
                  <ul className="auth-overview-list">
                    <li>{t("auth.registration.overview.tell_us")}</li>
                    <li>{t("auth.registration.overview.verify_email")}</li>
                    <li>{t("auth.registration.overview.choose_shares")}</li>
                    <li>{t("auth.registration.overview.order_variation")}</li>
                  </ul>
                </div>

                <Link to="/register">
                  <Button
                    type="primary"
                    size="large"
                    block
                    disabled={!allowSelfRegistration}
                  >
                    {t("auth.registration.start")}
                  </Button>
                </Link>
              </Space>
            </Card>
          )}
          {/* Trial Subscription Card */}
          {!isSuperAdminDomain && showTrialCard && (
            <Card className="auth-card auth-card--narrow auth-card--shadow">
              <Space orientation="vertical" size="large" className="w-full">
                <div className="text-center">
                  <Title level={2}>
                    {t("auth.registration.card_title_trial")}
                  </Title>
                  {trialDurationInDeliveries != null && (
                    <p className="auth-card-subtitle">
                      {t("auth.registration.card_sub_title_trial", {
                        weeks: trialDurationInDeliveries,
                      })}
                    </p>
                  )}
                </div>
                <div className="auth-overview">
                  <ul className="auth-overview-list">
                    <li>{t("auth.registration.overview.tell_us_trial")}</li>
                    <li>{t("auth.registration.overview.verify_email")}</li>
                    <li>
                      {t("auth.registration.overview.order_trial_variation")}
                    </li>
                  </ul>
                </div>

                <Link to="/register?trial=1">
                  <Button
                    type="primary"
                    size="large"
                    block
                    disabled={!allowSelfRegistration}
                  >
                    {t("auth.registration.start_trial")}
                  </Button>
                </Link>
              </Space>
            </Card>
          )}
        </Flex>

        {/* Footer banner: tenant name, privacy, impressum, about — spans
            the same width as the header. */}
        <Card
          className="auth-card--shadow auth-banner"
          styles={{ body: { padding: "12px 24px" } }}
        >
          {tenant && (
            <Text type="secondary" className="text-12">
              {isSuperAdminDomain
                ? t("auth.login_card.super_admin_portal")
                : tenant.name}
            </Text>
          )}
          <div className="mt-4">
            <Space separator={<Text type="secondary">·</Text>} wrap>
              <Link to="/privacy-policy" className="text-12">
                {t("privacy.title")}
              </Link>
              <Link to="/impressum" className="text-12">
                {t("impressum.link")}
              </Link>
              <Text
                role="button"
                tabIndex={0}
                aria-haspopup="dialog"
                onClick={() => setAboutOpen(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setAboutOpen(true);
                  }
                }}
                className="text-12 cursor-pointer color-primary"
              >
                2026 created by Chance
              </Text>
            </Space>
          </div>
        </Card>
      </div>
      <AboutModal open={aboutOpen} onClose={() => setAboutOpen(false)} />
    </div>
  );
};

export default LoginPage;
