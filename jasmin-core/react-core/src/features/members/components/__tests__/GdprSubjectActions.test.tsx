import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  isOffice: true,
  isAdmin: true,
  eraseMember: vi.fn(),
  eraseReseller: vi.fn(),
  eraseUser: vi.fn(),
  exportMember: vi.fn(),
  exportReseller: vi.fn(),
  exportUser: vi.fn<(id: string) => Promise<unknown>>(),
  downloadBlob: vi.fn(),
  notify: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/auth", () => ({
  useRoles: () => ({ isOffice: state.isOffice, isAdmin: state.isAdmin }),
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "AdMiN0000001" } }),
}));

vi.mock("@shared/utils", () => ({
  downloadBlob: (...args: unknown[]) => state.downloadBlob(...args),
  notify: state.notify,
}));

vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  gdprAdminMembersSubjectAccessRetrieve: (id: string) => state.exportMember(id),
  gdprAdminResellersSubjectAccessRetrieve: (id: string) =>
    state.exportReseller(id),
  gdprAdminUsersSubjectAccessRetrieve: (id: string) => state.exportUser(id),
  useGdprAdminUsersEraseCreate: () => ({
    mutateAsync: state.eraseUser,
    isPending: false,
  }),
  useGdprAdminMembersEraseCreate: () => ({
    mutateAsync: state.eraseMember,
    isPending: false,
  }),
  useGdprAdminResellersEraseCreate: () => ({
    mutateAsync: state.eraseReseller,
    isPending: false,
  }),
  getGdprAdminPendingDeletionsRetrieveQueryKey: () => ["pending"],
  getGdprAdminDecidedDeletionsListQueryKey: () => ["decided"],
}));

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { TenantContext } from "@shared/contexts/TenantContext";
import GdprSubjectActions, {
  LoginDataProtection,
  MemberDataProtectionCard,
  ResellerDataProtection,
} from "../GdprSubjectActions";

function renderActions(onErased = vi.fn()) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <GdprSubjectActions
        subject={{ kind: "member", id: "MeMbEr000001" }}
        onErased={onErased}
      />
    </QueryClientProvider>,
  );
  return onErased;
}

async function chooseChannelAndErase(channelLabel: string) {
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("button", { name: /gdpr.office_actions.erase/ }),
  );
  await user.click(
    screen.getByLabelText("gdpr.office_actions.channel_label"),
  );
  await user.click(await screen.findByText(channelLabel));
  await user.click(
    screen.getByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
  );
}

beforeEach(() => {
  state.isOffice = true;
  state.isAdmin = true;
  state.eraseMember.mockReset();
  state.eraseReseller.mockReset();
  state.eraseUser.mockReset();
  state.exportMember.mockReset();
  state.exportUser.mockReset();
  state.downloadBlob.mockReset();
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("GdprSubjectActions", () => {
  it("is not offered to anyone below the office", () => {
    state.isOffice = false;

    renderActions();

    expect(
      screen.queryByRole("button", { name: /gdpr.office_actions.export/ }),
    ).not.toBeInTheDocument();
  });

  it("downloads the member's personal data as JSON", async () => {
    state.exportMember.mockResolvedValue({ subject: { member_id: "x" } });
    renderActions();

    await userEvent.click(
      screen.getByRole("button", { name: /gdpr.office_actions.export/ }),
    );

    await waitFor(() => expect(state.downloadBlob).toHaveBeenCalledOnce());
    expect(state.exportMember).toHaveBeenCalledWith("MeMbEr000001");
    const [blob, filename] = state.downloadBlob.mock.calls[0]!;
    expect(filename).toBe("personal-data-member-MeMbEr000001.json");
    expect(JSON.parse(await (blob as Blob).text())).toEqual({
      subject: { member_id: "x" },
    });
  });

  it("erases with the channel the person asked through", async () => {
    state.eraseMember.mockResolvedValue({ request_id: "r", state: "executed" });
    const onErased = renderActions();

    await chooseChannelAndErase("gdpr.channel.letter");

    await waitFor(() => expect(onErased).toHaveBeenCalledOnce());
    expect(state.eraseMember).toHaveBeenCalledWith({
      memberId: "MeMbEr000001",
      data: { channel: "letter" },
    });
    expect(state.notify.success).toHaveBeenCalledWith(
      "gdpr.office_actions.erased",
    );
  });

  it("lists what still blocks the erasure", async () => {
    state.eraseMember.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          code: "gdpr.retention_active",
          message: "Cannot anonymize",
          details: {
            reasons: ["1 open CoopShare(s)"],
            blocker_codes: [{ code: "open_coop_shares", count: 1 }],
            request_id: "r",
          },
        },
      },
    });
    const onErased = renderActions();

    await chooseChannelAndErase("gdpr.channel.phone");

    expect(
      await screen.findByText("gdpr.office_actions.blocked_title"),
    ).toBeInTheDocument();
    expect(screen.getByText("gdpr.blocker.open_coop_shares")).toBeInTheDocument();
    expect(screen.queryByText("1 open CoopShare(s)")).not.toBeInTheDocument();
    expect(onErased).not.toHaveBeenCalled();
    expect(state.notify.error).not.toHaveBeenCalled();
  });

  it("lists the English reasons of an error without coded blockers", async () => {
    state.eraseMember.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          code: "gdpr.retention_active",
          message: "Cannot anonymize",
          details: {
            reasons: ["1 open CoopShare(s)"],
            request_id: "r",
          },
        },
      },
    });
    const onErased = renderActions();

    await chooseChannelAndErase("gdpr.channel.phone");

    expect(
      await screen.findByText("gdpr.office_actions.blocked_title"),
    ).toBeInTheDocument();
    expect(screen.getByText("1 open CoopShare(s)")).toBeInTheDocument();
    expect(onErased).not.toHaveBeenCalled();
    expect(state.notify.error).not.toHaveBeenCalled();
  });

  it("needs a channel before it erases", async () => {
    renderActions();

    await userEvent.click(
      screen.getByRole("button", { name: /gdpr.office_actions.erase/ }),
    );

    expect(
      screen.getByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
    ).toBeDisabled();
  });
});

describe("ResellerDataProtection", () => {
  function renderInDeployment(capabilities: Record<string, boolean>) {
    const value = { tenant: { capabilities } } as unknown as Parameters<
      typeof TenantContext.Provider
    >[0]["value"];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TenantContext.Provider value={value}>
          <ResellerDataProtection reseller={{ id: "ReSeLlEr0001" }} />
        </TenantContext.Provider>
      </QueryClientProvider>,
    );
  }

  it("offers the office's actions in the reseller's dialog", () => {
    renderInDeployment({ gdpr: true });

    expect(screen.getByText("gdpr.office_actions.title")).toBeInTheDocument();
  });

  it("shows nothing where the deployment has no data-protection actions", () => {
    renderInDeployment({ gdpr: false });

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /gdpr.office_actions.erase/ }),
    ).not.toBeInTheDocument();
  });

  it("shows nothing to anyone below the office", () => {
    state.isOffice = false;
    renderInDeployment({ gdpr: true });

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });
});

describe("LoginDataProtection", () => {
  const FORMER_GARDENER = {
    id: "LoGiN0000001",
    member_id: null,
    reseller_id: null,
  };

  function renderFor(
    user: Parameters<typeof LoginDataProtection>[0]["user"],
    capabilities: Record<string, boolean> = { gdpr: true },
  ) {
    const value = { tenant: { capabilities } } as unknown as Parameters<
      typeof TenantContext.Provider
    >[0]["value"];
    const onErased = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TenantContext.Provider value={value}>
          <LoginDataProtection user={user} onErased={onErased} />
        </TenantContext.Provider>
      </QueryClientProvider>,
    );
    return onErased;
  }

  it("says that the staff plan is in neither the export nor the erasure", () => {
    renderFor(FORMER_GARDENER);

    expect(
      screen.getByText("gdpr.office_actions.login_description"),
    ).toBeInTheDocument();
  });

  it("downloads the login's personal data as JSON", async () => {
    state.exportUser.mockResolvedValue({ subject: { user_id: "x" } });
    renderFor(FORMER_GARDENER);

    await userEvent.click(
      screen.getByRole("button", { name: /gdpr.office_actions.export/ }),
    );

    await waitFor(() => expect(state.downloadBlob).toHaveBeenCalledOnce());
    expect(state.exportUser).toHaveBeenCalledWith("LoGiN0000001");
    expect(state.downloadBlob.mock.calls[0]![1]).toBe(
      "personal-data-user-LoGiN0000001.json",
    );
  });

  it("erases the login", async () => {
    state.eraseUser.mockResolvedValue({ request_id: "r", state: "executed" });
    const onErased = renderFor(FORMER_GARDENER);

    await chooseChannelAndErase("gdpr.channel.letter");

    await waitFor(() => expect(onErased).toHaveBeenCalledOnce());
    expect(state.eraseUser).toHaveBeenCalledWith({
      userId: "LoGiN0000001",
      data: { channel: "letter" },
    });
  });

  it.each([
    ["a member's login", { ...FORMER_GARDENER, member_id: "MeMbEr000001" }],
    ["a reseller's login", { ...FORMER_GARDENER, reseller_id: "ReSeLlEr0001" }],
    ["the admin's own login", { ...FORMER_GARDENER, id: "AdMiN0000001" }],
    ["no login", null],
  ])("shows nothing for %s", (_whose, user) => {
    renderFor(user);

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });

  it("shows nothing to the office", () => {
    state.isAdmin = false;
    renderFor(FORMER_GARDENER);

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });

  it("shows nothing where the deployment has no data-protection actions", () => {
    renderFor(FORMER_GARDENER, { gdpr: false });

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });
});

describe("MemberDataProtectionCard", () => {
  function renderInDeployment(capabilities: Record<string, boolean>) {
    const value = { tenant: { capabilities } } as unknown as Parameters<
      typeof TenantContext.Provider
    >[0]["value"];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TenantContext.Provider value={value}>
          <MemberDataProtectionCard memberId="MeMbEr000001" />
        </TenantContext.Provider>
      </QueryClientProvider>,
    );
  }

  it("offers the office's actions on the member's page", () => {
    renderInDeployment({ gdpr: true });

    expect(screen.getByText("gdpr.office_actions.title")).toBeInTheDocument();
  });

  it("shows nothing to anyone below the office", () => {
    state.isOffice = false;
    renderInDeployment({ gdpr: true });

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });

  it("shows nothing where the deployment has no data-protection actions", () => {
    renderInDeployment({ gdpr: false });

    expect(screen.queryByText("gdpr.office_actions.title")).not.toBeInTheDocument();
  });
});
