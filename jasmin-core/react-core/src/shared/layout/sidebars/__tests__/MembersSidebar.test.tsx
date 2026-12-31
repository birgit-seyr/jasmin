/** MembersSidebar: the deletion requests entry shows to the roles that decide them. */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { NavigationProvider } from "@shared/contexts/NavigationContext";

import MembersSidebar from "../MembersSidebar";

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

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant, useCapability: () => true };
});

function renderSidebarAs(role: string) {
  viewer.roles = [role];
  render(
    <MemoryRouter>
      <NavigationProvider>
        <MembersSidebar />
      </NavigationProvider>
    </MemoryRouter>,
  );
}

describe("MembersSidebar", () => {
  it.each(["office", "management", "admin"])(
    "links the deletion requests for the %s role",
    (role) => {
      renderSidebarAs(role);

      expect(
        screen.getByRole("link", { name: "members.dsgvo_deletion" }),
      ).toHaveAttribute("href", "/members/data-protection");
    },
  );

  it("leaves them out for the staff role", () => {
    renderSidebarAs("staff");

    expect(screen.getByText("nav.members")).toBeInTheDocument();
    expect(screen.queryByText("members.dsgvo_deletion")).not.toBeInTheDocument();
  });
});
