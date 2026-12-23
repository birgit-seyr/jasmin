/**
 * LoginButton: the account menu's button. On a phone it shows only an icon, so
 * its own label is the one name a screen reader gets.
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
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
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "u1", first_name: "Ada" },
    isAuthenticated: true,
    logout: vi.fn(),
  }),
}));
vi.mock("@shared/auth/useRoles", () => ({
  useRoles: () => ({ hasMemberRole: false }),
}));
const viewport = vi.hoisted(() => ({ isMobile: false }));
vi.mock("@hooks/index", () => ({ useIsMobile: () => viewport.isMobile }));
vi.mock("../UserProfileModal", () => ({ default: () => null }));

import LoginButton from "../LoginButton";

function renderButton() {
  render(
    <MemoryRouter>
      <LoginButton />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  viewport.isMobile = false;
});

describe("LoginButton", () => {
  it("names the icon-only button on a phone", () => {
    viewport.isMobile = true;
    renderButton();
    expect(
      screen.getByRole("button", { name: "profile.menu_aria" }),
    ).toBeInTheDocument();
  });

  it("shows the user's first name on a wider screen", () => {
    renderButton();
    expect(screen.getByRole("button", { name: "Ada" })).toBeInTheDocument();
  });
});
