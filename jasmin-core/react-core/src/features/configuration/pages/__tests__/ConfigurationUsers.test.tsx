// Configuration > Users: while onboarding mode is on, a member's portal
// invitation can't be re-sent (the server refuses it), so that row's resend
// button is disabled with the reason on hover and as its accessible
// description. Staff and customer invitations stay available, and a refused
// resend shows the server's reason. Without an SMTP host of the tenant's own,
// no invitation can be sent or re-sent at all. An open invitation can be
// cancelled, after a confirmation. Another user's two-factor auth can be
// reset, after a confirmation; the admin's own can't. A member's login states
// where the member's approval stands, and one awaiting it links to the
// members list.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const hookState = vi.hoisted(() => ({
  onboardingMode: false,
  smtpConfigured: true as boolean | undefined,
  importedShares: false,
}));
const api = vi.hoisted(() => ({
  users: [] as Record<string, unknown>[] | undefined,
  usersFailed: false,
  resend: vi.fn(),
  cancel: vi.fn(),
  resetTwoFactor: vi.fn(),
}));
const notify = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
const apiError = vi.hoisted(() => ({ getErrorMessage: vi.fn() }));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("../../../../test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key, defaultValue) =>
      key === "uploads_weekly_share_amount"
        ? hookState.importedShares
        : defaultValue,
  });
  return {
    useDateFormat: () => ({ formatDate: (value: string) => value }),
    useOnboardingMode: () => hookState.onboardingMode,
    useTenant: () => tenant,
    useTenantSmtpConfigured: () => hookState.smtpConfigured,
  };
});

vi.mock("@shared/api/generated/auth/auth", () => ({
  authAdminUsersCancelInvitationCreate: (id: string) => api.cancel(id),
  authAdminUsersPartialUpdate: vi.fn(),
  authAdminUsersResendInvitationCreate: (id: string) => api.resend(id),
  authAdminUsersResetTwoFactorCreate: (id: string) => api.resetTwoFactor(id),
  getAuthAdminUsersListQueryKey: () => ["/api/auth/admin/users/"],
  useAuthAdminUsersList: () => ({
    data: api.users,
    isFetching: false,
    isError: api.usersFailed,
  }),
}));

// Renders every column's cell for every row, one test id per row.
vi.mock("@shared/tables", () => ({
  READ_ONLY_PERMISSION: {},
  EditableTable: ({
    columns,
    initialData,
  }: {
    columns: {
      key: string;
      dataIndex: string;
      render?: (value: unknown, record: Record<string, unknown>) => unknown;
    }[];
    initialData: Record<string, unknown>[];
  }) => (
    <div>
      {initialData.map((row) => (
        <div key={String(row.id)} data-testid={`user-row-${row.id}`}>
          {columns.map((column) => (
            <div key={column.key}>
              {(column.render
                ? column.render(row[column.dataIndex], row)
                : String(row[column.dataIndex] ?? "")) as React.ReactNode}
            </div>
          ))}
        </div>
      ))}
    </div>
  ),
}));

vi.mock("@shared/ui", async () => {
  const tooltip = await vi.importActual<
    typeof import("@shared/ui/DisabledReasonTooltip")
  >("@shared/ui/DisabledReasonTooltip");
  const pageHeader = await vi.importActual<
    typeof import("@shared/ui/PageHeader")
  >("@shared/ui/PageHeader");
  const toolTipIcon = await vi.importActual<
    typeof import("@shared/ui/ToolTipIcon")
  >("@shared/ui/ToolTipIcon");
  const loadFailedAlert = await vi.importActual<
    typeof import("@shared/ui/LoadFailedAlert")
  >("@shared/ui/LoadFailedAlert");
  return {
    LoadFailedAlert: loadFailedAlert.default,
    DisabledReasonTooltip: tooltip.default,
    PageHeader: pageHeader.default,
    ToolTipIcon: toolTipIcon.default,
    ExplainerText: ({ children }: { children?: React.ReactNode }) => (
      <div>{children}</div>
    ),
    PastWarningMessage: ({ children }: { children?: React.ReactNode }) => (
      <div>{children}</div>
    ),
  };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "admin-login" } }),
}));
vi.mock("@shared/auth", () => ({ RoleTags: () => null }));
vi.mock("@shared/modals", () => ({ InviteUserModal: () => null }));
vi.mock("@features/configuration/modals", () => ({
  EditUserRolesModal: () => null,
}));
vi.mock("@shared/utils", () => ({ notify }));
vi.mock("@shared/utils/apiError", () => ({
  getErrorMessage: (error: unknown, fallback: string) =>
    apiError.getErrorMessage(error, fallback),
}));

import ConfigurationUsers from "../ConfigurationUsers";

function pendingLogin(id: string, roles: string[]) {
  return {
    id,
    key: id,
    first_name: "Pat",
    last_name: id,
    email: `${id}@example.org`,
    roles,
    account_status: "pending_invitation",
    invitation_expires_at: new Date(
      Date.now() + 7 * 24 * 60 * 60 * 1000,
    ).toISOString(),
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ConfigurationUsers />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

// The button's accessible name also carries its mail icon's label.
function resendButton(userId: string) {
  return within(screen.getByTestId(`user-row-${userId}`)).getByRole("button", {
    name: /users\.resend_invitation/,
  });
}

beforeEach(() => {
  hookState.onboardingMode = false;
  hookState.smtpConfigured = true;
  hookState.importedShares = false;
  api.usersFailed = false;
  api.users = [
    pendingLogin("office-login", ["office"]),
    pendingLogin("customer-login", ["customer", "member"]),
    pendingLogin("member-login", ["member"]),
  ];
  api.resend.mockReset();
  api.cancel.mockReset();
  api.resetTwoFactor.mockReset();
  notify.success.mockReset();
  notify.error.mockReset();
  apiError.getErrorMessage.mockReset();
});

describe("ConfigurationUsers failed load", () => {
  it("says the logins could not be loaded instead of counting none, and offers a retry", async () => {
    api.users = undefined;
    api.usersFailed = true;
    const client = renderPage();
    const refetched = vi.spyOn(client, "invalidateQueries");

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText(/users\.section_staff/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(refetched).toHaveBeenCalledWith({
      queryKey: ["/api/auth/admin/users/"],
    });
  });

  it("keeps the logins it has when a later refresh fails", () => {
    api.usersFailed = true;
    renderPage();

    expect(screen.getByTestId("user-row-office-login")).toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });
});

describe("ConfigurationUsers resend invitation", () => {
  it("disables a member's resend with the reason while onboarding mode is on", async () => {
    hookState.onboardingMode = true;
    renderPage();

    const memberResend = resendButton("member-login");
    expect(memberResend).toBeDisabled();
    expect(memberResend).toHaveAccessibleDescription(
      "onboarding.mode.invitation_disabled",
    );

    await userEvent.hover(memberResend.parentElement!);
    const tooltip = await screen.findByRole("tooltip");
    expect(tooltip).toHaveTextContent("onboarding.mode.invitation_disabled");
    expect(tooltip.closest(".custom-tooltip")).not.toBeNull();

    for (const userId of ["office-login", "customer-login"]) {
      const button = resendButton(userId);
      expect(button).toBeEnabled();
      expect(button).not.toHaveAttribute("aria-describedby");
    }
    expect(api.resend).not.toHaveBeenCalled();
  });

  it("disables every invitation without an SMTP host of the tenant's own", () => {
    hookState.smtpConfigured = false;
    renderPage();

    for (const userId of ["office-login", "customer-login", "member-login"]) {
      const button = resendButton(userId);
      expect(button).toBeDisabled();
      expect(button).toHaveAccessibleDescription("users.smtp_missing_reason");
    }
    expect(screen.getByRole("button", { name: /users\.invite_user/ })).toBeDisabled();
    expect(screen.getByText(/users\.smtp_missing_warning/)).toBeInTheDocument();
  });

  it("re-sends a member's invitation while onboarding mode is off", async () => {
    api.resend.mockResolvedValue({});
    renderPage();

    const memberResend = resendButton("member-login");
    expect(memberResend).toBeEnabled();
    expect(memberResend).not.toHaveAttribute("aria-describedby");

    await userEvent.click(memberResend);

    expect(api.resend).toHaveBeenCalledWith("member-login");
    expect(notify.success).toHaveBeenCalledWith("users.invitation_resent");
  });

  it("shows the server's reason when a resend is refused", async () => {
    const refusal = {
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          code: "onboarding_mode.email_action_blocked",
          message: "Turn off onboarding mode first.",
        },
      },
    };
    api.resend.mockRejectedValue(refusal);
    apiError.getErrorMessage.mockReturnValue("Turn off onboarding mode first.");
    renderPage();

    await userEvent.click(resendButton("member-login"));

    expect(apiError.getErrorMessage).toHaveBeenCalledWith(
      refusal,
      "users.resend_failed",
    );
    expect(notify.error).toHaveBeenCalledWith("Turn off onboarding mode first.");
    expect(notify.success).not.toHaveBeenCalled();
  });
});

describe("ConfigurationUsers status", () => {
  it("explains each status beside its badge", () => {
    api.users = [
      pendingLogin("office-login", ["office"]),
      { ...pendingLogin("member-login", ["member"]), account_status: "inactive" },
    ];
    renderPage();

    expect(
      within(screen.getByTestId("user-row-office-login")).getByRole("img", {
        name: "users.status_pending_invitation_description",
      }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("user-row-member-login")).getByRole("img", {
        name: "users.status_inactive_description",
      }),
    ).toBeInTheDocument();
  });
});

describe("ConfigurationUsers membership", () => {
  function memberLogin(id: string, membershipStatus: string | null) {
    return {
      ...pendingLogin(id, ["member"]),
      account_status: "active",
      member_id: membershipStatus ? `member-of-${id}` : null,
      membership_status: membershipStatus,
    };
  }

  it("links a member awaiting approval to the members list's filter for them", () => {
    api.users = [memberLogin("pending-login", "pending")];
    renderPage();

    const row = within(screen.getByTestId("user-row-pending-login"));
    expect(
      row.getByRole("link", { name: "members.admin_pending" }),
    ).toHaveAttribute("href", "/members/members?attention=members");
    expect(
      row.getByRole("img", { name: "users.membership_pending_description" }),
    ).toBeInTheDocument();
  });

  it("states a member awaiting approval without a link where the members list is unavailable", () => {
    hookState.importedShares = true;
    api.users = [memberLogin("pending-login", "pending")];
    renderPage();

    const row = within(screen.getByTestId("user-row-pending-login"));
    expect(row.getByText("members.admin_pending")).toBeInTheDocument();
    expect(row.queryByRole("link")).toBeNull();
  });

  it.each([
    ["confirmed", "members.admin_confirmed"],
    ["rejected", "members.admin_rejected"],
  ])("states a %s member without a link", (status, label) => {
    api.users = [memberLogin("member-login", status)];
    renderPage();

    const row = within(screen.getByTestId("user-row-member-login"));
    expect(row.getByText(label)).toBeInTheDocument();
    expect(row.queryByRole("link")).toBeNull();
    expect(
      row.getByRole("img", { name: `users.membership_${status}_description` }),
    ).toBeInTheDocument();
  });

  it("shows nothing for a login without a member", () => {
    api.users = [
      { ...pendingLogin("office-login", ["office"]), account_status: "active" },
      memberLogin("unlinked-login", null),
    ];
    renderPage();

    for (const userId of ["office-login", "unlinked-login"]) {
      const row = within(screen.getByTestId(`user-row-${userId}`));
      for (const label of [
        "members.admin_pending",
        "members.admin_confirmed",
        "members.admin_rejected",
      ]) {
        expect(row.queryByText(label)).toBeNull();
      }
      expect(row.queryByRole("link")).toBeNull();
    }
  });
});

describe("ConfigurationUsers cancel invitation", () => {
  it("cancels an open invitation after a confirmation", async () => {
    api.cancel.mockResolvedValue({});
    renderPage();

    await userEvent.click(
      within(screen.getByTestId("user-row-office-login")).getByRole("button", {
        name: "users.cancel_invitation",
      }),
    );
    expect(api.cancel).not.toHaveBeenCalled();
    await userEvent.click(
      within(await screen.findByRole("tooltip")).getByRole("button", {
        name: "users.cancel_invitation",
      }),
    );

    expect(api.cancel).toHaveBeenCalledWith("office-login");
    expect(notify.success).toHaveBeenCalledWith("users.invitation_cancelled");
  });

  it("offers no cancel once no invitation is open", () => {
    api.users = [
      { ...pendingLogin("office-login", ["office"]), invitation_expires_at: null },
    ];
    renderPage();

    const row = within(screen.getByTestId("user-row-office-login"));
    expect(row.getByText("users.no_open_invitation")).toBeInTheDocument();
    expect(
      row.queryByRole("button", { name: "users.cancel_invitation" }),
    ).toBeNull();
  });
});

describe("ConfigurationUsers reset two-factor auth", () => {
  function activeLogin(id: string, hasTwoFactor: boolean) {
    return {
      ...pendingLogin(id, ["office"]),
      account_status: "active",
      invitation_expires_at: null,
      has_two_factor: hasTwoFactor,
    };
  }

  it("resets another user's two-factor auth after a confirmation", async () => {
    api.users = [activeLogin("office-login", true)];
    api.resetTwoFactor.mockResolvedValue({});
    renderPage();

    await userEvent.click(
      within(screen.getByTestId("user-row-office-login")).getByRole("button", {
        name: "users.reset_two_factor",
      }),
    );
    expect(api.resetTwoFactor).not.toHaveBeenCalled();
    await userEvent.click(
      within(await screen.findByRole("tooltip")).getByRole("button", {
        name: "users.reset_two_factor",
      }),
    );

    expect(api.resetTwoFactor).toHaveBeenCalledWith("office-login");
    expect(notify.success).toHaveBeenCalledWith("users.two_factor_reset_done");
  });

  it("offers no reset without two-factor auth or on the admin's own row", () => {
    api.users = [
      activeLogin("office-login", false),
      activeLogin("admin-login", true),
    ];
    renderPage();

    for (const userId of ["office-login", "admin-login"]) {
      expect(
        within(screen.getByTestId(`user-row-${userId}`)).queryByRole("button", {
          name: "users.reset_two_factor",
        }),
      ).toBeNull();
    }
  });
});
