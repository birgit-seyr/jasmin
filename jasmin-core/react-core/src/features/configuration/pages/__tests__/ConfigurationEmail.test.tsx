/**
 * ConfigurationEmail: the hourly limit shows only where the deployment logs its
 * emails, since the limit counts the logged ones. The form, which saves itself
 * as a whole, shows only once the stored settings are loaded.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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

const capabilities = vi.hoisted(() => ({}) as Record<string, boolean>);
vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: (name: string) => capabilities[name] ?? true,
}));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: { id: "t-1", name: "Hof" } });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { email: "office@example.com" } }),
}));

const CONFIG = vi.hoisted(() => ({
  smtp_host: "mail.example.com",
  smtp_port: 587,
  from_email: "hof@example.com",
  from_name: "Hof",
  max_emails_per_hour: 1000,
  is_active: true,
  has_smtp_password: true,
  is_verified: true,
}));
// The answer to the request for the settings, per test.
const load = vi.hoisted(() => ({
  data: undefined as object | undefined,
  isError: false,
  refetch: vi.fn(),
}));
const saveConfig = vi.hoisted(() => vi.fn());
vi.mock("@shared/api/generated/tenants/tenants", () => ({
  getTenantsEmailConfigListQueryKey: () => ["email-config"],
  useTenantsEmailConfigList: () => load,
  useTenantsEmailConfigSavePartialUpdate: () => ({ mutateAsync: saveConfig }),
  useTenantsEmailConfigTestCreate: () => ({
    mutateAsync: vi.fn(),
    isPending: false,
  }),
}));

import ConfigurationEmail from "../ConfigurationEmail";

const renderPage = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ConfigurationEmail />
    </QueryClientProvider>,
  );

beforeEach(() => {
  load.data = CONFIG;
  load.isError = false;
  load.refetch.mockReset().mockResolvedValue(undefined);
  saveConfig.mockReset().mockResolvedValue(undefined);
});

describe("ConfigurationEmail loading", () => {
  it("says the settings could not be loaded and offers a retry, never an empty form", async () => {
    load.data = undefined;
    load.isError = true;
    const user = userEvent.setup();
    const { unmount } = renderPage();

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "table.retry" }));
    expect(load.refetch).toHaveBeenCalledTimes(1);

    unmount();
    expect(saveConfig).not.toHaveBeenCalled();
  });

  it("shows no form while the settings are still missing, also offline without an error", () => {
    load.data = undefined;
    renderPage();

    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });

  it("keeps the form when a later refresh fails", () => {
    load.isError = true;
    renderPage();

    expect(screen.getByDisplayValue("mail.example.com")).toBeInTheDocument();
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });
});

describe("ConfigurationEmail hourly limit", () => {
  beforeEach(() => {
    delete capabilities.email_templates;
  });

  it("shows the limit where the emails are logged", () => {
    renderPage();

    expect(screen.getByText("email_config.rate_limit_title")).toBeInTheDocument();
  });

  it("leaves it out where they aren't, and keeps the mail server settings", () => {
    capabilities.email_templates = false;
    renderPage();

    expect(
      screen.queryByText("email_config.rate_limit_title"),
    ).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("mail.example.com")).toBeInTheDocument();
    expect(
      screen.getByText("email_config.invoice_settings_title"),
    ).toBeInTheDocument();
  });
});
