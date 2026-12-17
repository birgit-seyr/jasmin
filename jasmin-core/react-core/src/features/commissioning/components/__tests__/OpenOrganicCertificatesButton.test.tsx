/**
 * The arrow that opens a supplier's organic certificates from a page showing
 * the supplier: for the office, and reloading the page's data once closed.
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

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
const auth = vi.hoisted(() => ({ roles: ["office"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

vi.mock("../../modals/OrganicCertificatesModal", () => ({
  default: (props: { reseller: string; reseller_name: string; onClose: () => void }) => (
    <div role="dialog">
      {`certificates of ${props.reseller_name} (${props.reseller})`}
      <button type="button" onClick={props.onClose}>close</button>
    </div>
  ),
}));

import OpenOrganicCertificatesButton from "../OpenOrganicCertificatesButton";

function renderButton(sellerId: string | null) {
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <OpenOrganicCertificatesButton sellerId={sellerId} sellerName="Riverside Growers" />
    </QueryClientProvider>,
  );
  return { invalidate };
}

beforeEach(() => {
  auth.roles = ["office"];
});

describe("OpenOrganicCertificatesButton", () => {
  it("opens the supplier's certificates and reloads the page's data once they are closed", async () => {
    const { invalidate } = renderButton("rs-1");
    await userEvent.click(screen.getByRole("button", { name: "resellers.organic_certificates" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("certificates of Riverside Growers (rs-1)");
    expect(invalidate).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "close" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith();
  });

  it("shows nothing without a supplier, or to a user outside the office", () => {
    renderButton(null);
    auth.roles = ["gardener"];
    renderButton("rs-1");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
