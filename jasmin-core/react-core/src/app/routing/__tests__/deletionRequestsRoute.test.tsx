/**
 * The deletion requests page is open to the roles that decide them, the
 * office, the management and the admin, and to no other.
 */
import { render, screen } from "@testing-library/react";
import { Suspense } from "react";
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

const viewer = vi.hoisted(() => ({ roles: [] as string[] }));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: viewer.roles } }),
}));

vi.mock("@features/members/pages/GdprDeletionRequests", () => ({
  default: () => <p>page</p>,
}));

import { TenantContext } from "@shared/contexts/TenantContext";
import { membersRoutes } from "../routes/members";

function renderPageAs(role: string) {
  viewer.roles = [role];
  const route = membersRoutes.find(
    (entry) => entry.path === "/members/data-protection",
  );
  if (!route) throw new Error("No route for the deletion requests");
  const value = {
    loading: false,
    tenant: { capabilities: { gdpr: true } },
  } as unknown as React.ComponentProps<typeof TenantContext.Provider>["value"];
  render(
    <MemoryRouter>
      <TenantContext.Provider value={value}>
        <Suspense>{route.element}</Suspense>
      </TenantContext.Provider>
    </MemoryRouter>,
  );
}

describe("route to the deletion requests", () => {
  it.each(["office", "management", "admin"])("opens for the %s role", async (role) => {
    renderPageAs(role);

    expect(await screen.findByText("page")).toBeInTheDocument();
  });

  it.each(["staff", "gardener", "member"])("stays closed to the %s role", (role) => {
    renderPageAs(role);

    expect(screen.getByText("auth.not_authorized.title")).toBeInTheDocument();
    expect(screen.queryByText("page")).not.toBeInTheDocument();
  });
});
