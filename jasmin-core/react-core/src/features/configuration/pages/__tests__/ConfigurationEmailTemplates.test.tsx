/**
 * ConfigurationEmailTemplates: the tenant's email templates, a card per
 * category. The list hook is a real TanStack query around a spy; the editor
 * modal is stubbed.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { EmailTemplateListItem } from "@shared/api/generated/models";

// A key with a `defaultValue` renders as that value: a template's own label.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { defaultValue?: string }) =>
      options?.defaultValue ?? key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

const listTemplates = vi.hoisted(() =>
  vi.fn<() => Promise<EmailTemplateListItem[]>>(),
);
vi.mock("@shared/api/generated/notifications/notifications", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  return {
    useNotificationsEmailTemplatesList: () =>
      useQuery({
        queryKey: ["email_templates"],
        queryFn: () => listTemplates(),
      }),
  };
});

vi.mock("@features/configuration/modals/EmailTemplateEditorModal", () => ({
  default: () => null,
}));

import ConfigurationEmailTemplates from "../ConfigurationEmailTemplates";

const OFFER: EmailTemplateListItem = {
  slug: "commissioning.offer",
  label: "Weekly offer",
  description: "Sent to the resellers",
  category: "resellers",
  available_languages: ["de"],
  customized_languages: [],
  updated_at: null,
};

const LOAD_FAILED = "table.load_failed_title";
const EMPTY = "email_templates.empty";

function renderPage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false, gcTime: 0 } },
        })
      }
    >
      <ConfigurationEmailTemplates />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  listTemplates.mockReset();
});

describe("ConfigurationEmailTemplates", () => {
  it("says the templates couldn't be loaded, not that there are none, and loads them on retry", async () => {
    listTemplates
      .mockRejectedValueOnce(new Error("templates down"))
      .mockResolvedValue([OFFER]);
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    expect(screen.queryByText(EMPTY)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    expect(await screen.findByText("Weekly offer")).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("says so when there are no templates", async () => {
    listTemplates.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText(EMPTY)).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});
