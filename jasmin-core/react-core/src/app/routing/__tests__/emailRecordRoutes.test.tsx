/**
 * The email template editor and the email log open only where the deployment
 * keeps those records (``email_templates``); elsewhere their API doesn't exist.
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The other guards are covered on their own; behind them stands the page.
vi.mock("@shared/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/auth")>()),
  RequireRole: () => <p>page</p>,
  RequireMembersAndSubscriptions: ({
    children,
  }: {
    children: React.ReactNode;
  }) => <>{children}</>,
}));

import { TenantContext } from "@shared/contexts/TenantContext";
import { configurationRoutes } from "../routes/configuration";
import { membersRoutes } from "../routes/members";

const routes = [...configurationRoutes, ...membersRoutes];

function renderRoute(path: string, offersRecords: boolean) {
  const route = routes.find((entry) => entry.path === path);
  if (!route) throw new Error(`No route for ${path}`);
  const value = {
    loading: false,
    tenant: { capabilities: { email_templates: offersRecords } },
  } as unknown as React.ComponentProps<typeof TenantContext.Provider>["value"];
  render(
    <MemoryRouter>
      <TenantContext.Provider value={value}>{route.element}</TenantContext.Provider>
    </MemoryRouter>,
  );
}

const RECORD_PATHS = [
  "/configuration/email-templates",
  "/configuration/email-templates/general",
  "/configuration/email-templates/resellers",
  "/configuration/email-templates/members",
  "/members/email-log",
];

describe("routes to the email templates and the email log", () => {
  it.each(RECORD_PATHS)("opens %s where the records are kept", (path) => {
    renderRoute(path, true);

    expect(screen.getByText("page")).toBeInTheDocument();
  });

  it.each(RECORD_PATHS)("says %s isn't available without them", (path) => {
    renderRoute(path, false);

    expect(screen.queryByText("page")).not.toBeInTheDocument();
    expect(
      screen.getByText("auth.not_authorized.unavailable_here"),
    ).toBeInTheDocument();
  });

  it("keeps the mail server page open without them", () => {
    renderRoute("/configuration/email", false);

    expect(screen.getByText("page")).toBeInTheDocument();
  });
});
