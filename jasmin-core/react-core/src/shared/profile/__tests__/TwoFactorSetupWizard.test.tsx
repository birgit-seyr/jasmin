/**
 * TwoFactorSetupWizard: which refusals of the first code end a set-up started
 * from the login page, and which let the person try the next code.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { enrollConfirm, notify } = vi.hoisted(() => ({
  enrollConfirm: vi.fn(),
  notify: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));

vi.mock("@shared/api/generated/auth-—-two-factor/auth-—-two-factor", () => ({
  authTwoFactorEnrollConfirmCreate: (body: unknown): unknown =>
    enrollConfirm(body),
}));
vi.mock("@shared/utils", () => ({ notify }));
vi.mock("qrcode", () => ({
  default: { toDataURL: () => Promise.resolve("data:image/png;base64,") },
}));

import TwoFactorSetupWizard from "../TwoFactorSetupWizard";

const ENROLMENT = { provisioning_uri: "otpauth://x", secret: "ABC123" };

const refusal = (code: string) => ({
  isAxiosError: true,
  response: { status: 400, data: { code, message: "refused" } },
});

async function submitFirstCode() {
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("button", { name: "profile.two_factor.added_continue" }),
  );
  await user.type(
    screen.getByLabelText("profile.two_factor.code_label"),
    "123456",
  );
  await user.click(
    screen.getByRole("button", { name: "profile.two_factor.activate" }),
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("TwoFactorSetupWizard started from the login page", () => {
  const onEnded = vi.fn();

  function renderFromLogin() {
    render(
      <TwoFactorSetupWizard
        enrolment={ENROLMENT}
        login={{ enrolmentToken: "setup-pass", onEnded }}
        onClose={vi.fn()}
      />,
    );
  }

  it("lets a wrong code be corrected", async () => {
    enrollConfirm.mockRejectedValue(refusal("auth.two_factor.invalid_code"));
    renderFromLogin();

    await submitFirstCode();

    await waitFor(() => expect(notify.error).toHaveBeenCalledOnce());
    expect(onEnded).not.toHaveBeenCalled();
    expect(
      screen.getByLabelText("profile.two_factor.code_label"),
    ).toBeInTheDocument();
  });

  it.each(["auth.two_factor.challenge_invalid", "auth.two_factor.already_enrolled"])(
    "ends on %s",
    async (code) => {
      enrollConfirm.mockRejectedValue(refusal(code));
      renderFromLogin();

      await submitFirstCode();

      await waitFor(() => expect(onEnded).toHaveBeenCalledOnce());
      expect(notify.error).not.toHaveBeenCalled();
    },
  );
});

describe("TwoFactorSetupWizard started from a session", () => {
  it("reports any refusal without a login page to go back to", async () => {
    enrollConfirm.mockRejectedValue(refusal("auth.two_factor.already_enrolled"));
    render(<TwoFactorSetupWizard enrolment={ENROLMENT} onClose={vi.fn()} />);

    await submitFirstCode();

    await waitFor(() => expect(notify.error).toHaveBeenCalledOnce());
  });
});
