/**
 * EditUserRolesModal: whom the data-protection actions below the roles are
 * offered for, and what follows an erasure. The erase dialog is a stub; its own
 * test covers it.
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

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "AdMiN0000001", roles: ["admin"] } }),
}));

vi.mock("@shared/api/generated/auth/auth", () => ({
  authAdminUsersPartialUpdate: vi.fn(),
}));

vi.mock("@shared/selectors/ResellerSelector", () => ({
  default: () => <div data-testid="reseller-selector" />,
}));

vi.mock("@features/members/modals/EraseSubjectModal", () => ({
  default: ({
    open,
    onErased,
  }: {
    open: boolean;
    onErased?: () => void;
  }) =>
    open ? (
      <button type="button" onClick={onErased}>
        Finish erasing
      </button>
    ) : null,
}));

import EditUserRolesModal, {
  type EditUserRolesModalUser,
} from "../EditUserRolesModal";

const GARDENER: EditUserRolesModalUser = {
  id: "LoGiN0000001",
  first_name: "Gail",
  last_name: "Former",
  roles: ["gardener"],
  reseller_id: null,
  member_id: null,
};

function renderModal(user: EditUserRolesModalUser) {
  const onClose = vi.fn();
  const onSaved = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EditUserRolesModal user={user} onClose={onClose} onSaved={onSaved} />
    </QueryClientProvider>,
  );
  return { onClose, onSaved };
}

beforeEach(() => {
  delete capabilities.gdpr;
});

describe("EditUserRolesModal", () => {
  it("offers the data-protection actions for a login without a member or reseller", () => {
    renderModal(GARDENER);

    expect(screen.getByText("gdpr.office_actions.title")).toBeInTheDocument();
  });

  it.each([
    ["a member's login", { member_id: "MeMbEr000001", roles: ["member"] }],
    ["a reseller's login", { reseller_id: "ReSeLlEr0001", roles: ["customer"] }],
    ["the admin's own login", { id: "AdMiN0000001", roles: ["admin"] }],
  ])("leaves them out for %s", (_whose, overrides) => {
    renderModal({ ...GARDENER, ...overrides });

    expect(screen.getByText("users.roles")).toBeInTheDocument();
    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });

  it("leaves them out where the deployment has no data-protection actions", () => {
    capabilities.gdpr = false;
    renderModal(GARDENER);

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });

  it("closes and reloads the users once the login is erased", async () => {
    const { onClose, onSaved } = renderModal(GARDENER);

    await userEvent.click(
      screen.getByRole("button", { name: /gdpr.office_actions.erase/ }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Finish erasing" }));

    expect(onSaved).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
  });
});
