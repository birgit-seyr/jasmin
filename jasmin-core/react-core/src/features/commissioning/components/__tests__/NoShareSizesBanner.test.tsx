/**
 * NoShareSizesBanner: what stands in for the default quantities while there is
 * no size to enter them for, and who is told to add one where.
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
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

const auth = vi.hoisted(() => ({ roles: ["admin"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

const host = vi.hoisted(() => ({ offersShareTypes: true }));
vi.mock("@shared/hooks/configuration/useCapability", () => ({
  useCapability: () => host.offersShareTypes,
}));

import NoShareSizesBanner from "../NoShareSizesBanner";

function renderBanner() {
  render(
    <MemoryRouter>
      <NoShareSizesBanner />
    </MemoryRouter>,
  );
  return screen.getByRole("alert");
}

beforeEach(() => {
  auth.roles = ["admin"];
  host.offersShareTypes = true;
});

describe("NoShareSizesBanner", () => {
  it("links an admin to the page where the sizes are added", () => {
    const banner = renderBanner();

    expect(banner).toHaveTextContent("commissioning.no_share_sizes.title");
    expect(
      screen.getByRole("link", { name: "commissioning.no_share_sizes.link" }),
    ).toHaveAttribute("href", "/configuration/share-type-variations");
  });

  it("tells the office who can add them, without a link it couldn't open", () => {
    auth.roles = ["office"];
    const banner = renderBanner();

    expect(banner).toHaveTextContent("commissioning.no_share_sizes.ask_admin");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it.each(["admin", "office"])(
    "tells the %s that the sizes come from the host where it syncs them in",
    (role) => {
      auth.roles = [role];
      host.offersShareTypes = false;
      const banner = renderBanner();

      expect(banner).toHaveTextContent("commissioning.no_share_sizes.synced");
      expect(banner).not.toHaveTextContent("commissioning.no_share_sizes.ask_admin");
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
    },
  );
});
