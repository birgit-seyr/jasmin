// Members is a heavy page: it builds a ~20-column EditableTable, wires up six
// modals (admin-confirm, reject, user-info, logging, member-emails,
// coop-shares, invite), reads a pile of column/format hooks from the @hooks
// barrel, and owns its data via ``useCommissioningMembersList``. This is a
// render-loop SMOKE TEST per the CLAUDE.md "heavy page" rule — we mock the API
// boundary + every heavy child/modal so the mount is deterministic, then assert
// (a) it mounts and shows the heading, and (b) it doesn't commit in a loop.
//
// Strategy: vi.mock the generated API module (so no network), the @hooks barrel
// (so column/format/modal hooks return stable stubs), AuthContext + useRoles
// (auth), @shared/tables (EditableTable stub; gatedByPermission/wrapApiFunctions
// kept as passthroughs the page calls at module/render time), @shared/modals,
// @features/members/modals + the two source-module modals, @shared/ui
// SummaryStatsCard, and the two app modal hooks. The page imported AFTER mocks.

import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import { profileRenders, flushMicrotasks } from "@/test/profileRenders";

// ── react-i18next (full surface — Trans + initReactI18next are load-bearing) ──
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// Tenant onboarding mode per test, and the columns the page hands to the
// EditableTable stub.
const pageState = vi.hoisted(() => ({
  onboardingMode: false,
  // The members the list endpoint answers, and the rows the page hands on.
  members: [] as Array<Record<string, unknown>>,
  rows: [] as Array<Record<string, unknown>>,
  // Whether the list failed to load, and what the page tells the table then.
  listFailed: false,
  loadError: undefined as boolean | undefined,
  onRetry: undefined as (() => void) | undefined,
  columns: [] as Array<Record<string, unknown>>,
  invitationDisabledReason: undefined as string | null | undefined,
  // What the cancel, correct-exit-date, confirm and reject modals call once the
  // server answered.
  onCancelled: undefined as (() => void) | undefined,
  onCorrected: undefined as
    | ((member: Record<string, unknown>) => void)
    | undefined,
  onConfirm: undefined as ((body: unknown) => Promise<void>) | undefined,
  onReject: undefined as (() => Promise<void>) | undefined,
  // What the login dialog calls to invite a row, and what the invitation
  // dialog then opens with.
  onSendInvitation: undefined as
    | ((record: Record<string, unknown>) => void)
    | undefined,
  invitationValues: undefined as Record<string, unknown> | undefined,
}));

// ── @hooks/index barrel — every hook the page destructures from it ────────────
vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  // Built once → reference-stable across renders, so the page's column useMemo
  // (which depends on these) doesn't rebuild every commit.
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "onboarding_mode" ? pageState.onboardingMode : defaultValue,
  });
  const noop = () => {};
  const activeStatusColumn = {
    title: "active",
    dataIndex: "is_approved",
    key: "is_approved",
  };
  const noteColumn = { title: "note", dataIndex: "note", key: "note" };
  // useContactColumns returns one column descriptor per contact field; the
  // page spreads each into the columns array, so each must be a plain object.
  const contactColumns = {
    firstName: { title: "first_name", dataIndex: "first_name", key: "first_name" },
    lastName: { title: "last_name", dataIndex: "last_name", key: "last_name" },
    companyName: { title: "company_name", dataIndex: "company_name", key: "company_name" },
    email: { title: "email", dataIndex: "email", key: "email" },
    address: { title: "address", dataIndex: "address", key: "address" },
    zipCode: { title: "zip_code", dataIndex: "zip_code", key: "zip_code" },
    city: { title: "city", dataIndex: "city", key: "city" },
    country: { title: "country", dataIndex: "country", key: "country" },
  };
  const userInfoModal = {
    isUserInfoModalOpen: false,
    selectedUserRecord: null,
    handleOpenUserInfoModal: noop,
    handleCloseUserInfoModal: noop,
    getUserStatus: () => ({ variant: "userNotInvited", key: "status_no_user" }),
    getUserStatusSorter: () => 0,
  };
  return {
    useTenant: () => tenant,
    useActiveStatusColumn: () => activeStatusColumn,
    useContactColumns: () => contactColumns,
    useDateFormat: () => ({
      formatDate: (v: unknown) => (v ? String(v) : ""),
      formatDateWithFallback: (v: unknown, fallback = "-") =>
        v ? String(v) : fallback,
      formatDateForAPI: (v: unknown) => (v ? String(v) : null),
    }),
    useNoteColumn: () => ({ noteColumn }),
    useNumberFormat: () => ({ format: (value: unknown) => String(value ?? "") }),
    useCurrency: () => ({
      currencySymbol: "€",
      formatCurrency: (v: unknown) => String(v ?? ""),
    }),
    useTenantSettingToggle: () => ({
      value: false,
      onChange: noop,
      saving: false,
    }),
    useUserInfoModal: () => userInfoModal,
    useInvalidateAfterTableMutation: () => ({
      onSaveSuccess: vi.fn(),
      onDeleteSuccess: vi.fn(),
      recentlyAddedIds: new Set<unknown>(),
    }),
  };
});

// ── Auth ──────────────────────────────────────────────────────────────────────
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ logout: vi.fn(), user: { roles: ["office"] } }),
}));
vi.mock("@shared/auth", () => ({
  useRoles: () => ({ isOffice: true, isAdmin: false, isMember: false }),
}));

// ── API boundary — every named export the page imports from this module ───────
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  // Mount data hook — must return an array under ``data`` (page coerces to []).
  useCommissioningMembersList: () => ({
    data: pageState.members,
    isLoading: false,
    isFetching: false,
    isError: pageState.listFailed,
    refetch: vi.fn(),
  }),
  getCommissioningMembersListQueryKey: () => ["members", "list"],
  getCommissioningMemberDashboardStatisticsRetrieveQueryKey: () => [
    "members",
    "statistics",
  ],
  // MemberStatsCards reads the dashboard stats.
  useCommissioningMemberDashboardStatisticsRetrieve: () => ({
    data: undefined,
    isLoading: false,
  }),
  commissioningMembersCreate: vi.fn().mockResolvedValue({}),
  commissioningMembersDestroy: vi.fn().mockResolvedValue({}),
  commissioningMembersPartialUpdate: vi.fn().mockResolvedValue({}),
  commissioningMembersSendInvitationCreate: vi.fn().mockResolvedValue({}),
}));
vi.mock("@shared/api/generated/auth/auth", () => ({
  authAdminUsersPartialUpdate: vi.fn().mockResolvedValue({}),
}));

// ── @shared/tables — EditableTable stub; keep helpers as real passthroughs ────
// gatedByPermission is called during render (spread into ``permissions``) and
// wrapApiFunctions inside a useMemo — both must be callable, so we return plain
// functions rather than testid stubs.
vi.mock("@shared/tables", () => ({
  EditableTable: ({
    columns,
    initialData,
    loadError,
    onRetry,
  }: {
    columns: Array<Record<string, unknown>>;
    initialData: Array<Record<string, unknown>>;
    loadError?: boolean;
    onRetry?: () => void;
  }) => {
    pageState.columns = columns;
    pageState.rows = initialData;
    pageState.loadError = loadError;
    pageState.onRetry = onRetry;
    return <div data-testid="editable-table" />;
  },
  gatedByPermission: () => ({}),
  gatedByPermissionOnlyEdit: () => ({}),
  isNewRow: (record: { key?: unknown }) => record.key === -1,
  wrapApiFunctions: (fns: unknown) => fns,
  // Called during column build — return a minimal column config.
  adminConfirmationColumn: () => ({
    key: "admin_confirmed",
    dataIndex: "admin_confirmed",
  }),
  userStatusColumn: () => ({ key: "user_status", dataIndex: "user_status" }),
}));

// ── Modals (generic + member-specific) — respect their open prop ──────────────
vi.mock("@shared/modals", () => ({
  InviteUserModal: ({
    open,
    initialValues,
  }: {
    open?: boolean;
    initialValues?: Record<string, unknown>;
  }) => {
    pageState.invitationValues = initialValues;
    return open ? <div data-testid="invite-user-modal" /> : null;
  },
  LoggingModal: ({ open }: { open?: boolean }) =>
    open ? <div data-testid="logging-modal" /> : null,
  UserInfoModal: ({
    open,
    invitationDisabledReason,
    onSendInvitation,
  }: {
    open?: boolean;
    invitationDisabledReason?: string | null;
    onSendInvitation?: (record: Record<string, unknown>) => void;
  }) => {
    pageState.invitationDisabledReason = invitationDisabledReason;
    pageState.onSendInvitation = onSendInvitation;
    return open ? <div data-testid="user-info-modal" /> : null;
  },
}));
vi.mock("@features/members/modals", () => ({
  CoopSharesModal: ({ open }: { open?: boolean }) =>
    open ? <div data-testid="coop-shares-modal" /> : null,
  MemberEmailsModal: ({ open }: { open?: boolean }) =>
    open ? <div data-testid="member-emails-modal" /> : null,
  CancelMembershipModal: ({
    open,
    onCancelled,
  }: {
    open?: boolean;
    onCancelled?: () => void;
  }) => {
    pageState.onCancelled = onCancelled;
    return open ? <div data-testid="cancel-membership-modal" /> : null;
  },
}));
vi.mock("@features/members/modals/CorrectExitDateModal", () => ({
  default: ({
    open,
    exitDate,
    onCorrected,
  }: {
    open?: boolean;
    exitDate?: string | null;
    onCorrected?: (member: Record<string, unknown>) => void;
  }) => {
    pageState.onCorrected = onCorrected;
    return open ? (
      <div data-testid="correct-exit-date-modal" data-exit-date={exitDate} />
    ) : null;
  },
}));
// The office records a member's SEPA mandate from the list.
vi.mock("@features/members/modals/SepaSetupModal", () => ({
  default: ({
    open,
    memberId,
    officeMode,
  }: {
    open?: boolean;
    memberId?: string;
    officeMode?: boolean;
  }) =>
    open ? (
      <div
        data-testid="sepa-setup-modal"
        data-member={memberId}
        data-office={String(Boolean(officeMode))}
      />
    ) : null,
}));
// Imported from source modules directly (named exports) to dodge a chunk cycle.
vi.mock("@features/members/modals/AdminConfirmationModalMembers", () => ({
  AdminConfirmationModalMembers: ({
    open,
    onConfirm,
  }: {
    open?: boolean;
    onConfirm?: (body: unknown) => Promise<void>;
  }) => {
    pageState.onConfirm = onConfirm;
    return open ? <div data-testid="admin-confirmation-modal" /> : null;
  },
}));
vi.mock("@features/members/modals/RejectMemberModal", () => ({
  RejectMemberModal: ({
    open,
    onReject,
  }: {
    open?: boolean;
    onReject?: () => Promise<void>;
  }) => {
    pageState.onReject = onReject;
    return open ? <div data-testid="reject-member-modal" /> : null;
  },
}));
vi.mock("@features/members/modals/ExportCsvMemberRegister", () => ({
  default: ({ open }: { open?: boolean }) =>
    open ? <div data-testid="export-csv-member-register" /> : null,
}));

// ── @shared/ui — SummaryStatsCard + the bits used inside column renderers ─────
// The column factory references LinkButton/StatusButton/ToolTipIcon/etc. inside
// ``render`` callbacks that the stubbed EditableTable never invokes, but the
// module-level imports still resolve, so we provide light stubs for all of them.
vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  SummaryStatsCard: () => <div data-testid="summary-stats-card" />,
  DownloadCsvTemplateButton: () => <div data-testid="download-csv-template" />,
  ExplainerText: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="explainer-text">{children}</div>
  ),
  LinkButton: () => <span data-testid="link-button" />,
  StatusButton: () => <span data-testid="status-button" />,
  ToolTipIcon: () => <span data-testid="tooltip-icon" />,
}));

// ── App modal hooks ───────────────────────────────────────────────────────────
vi.mock("@features/members/hooks/modals/useAdminConfirmationModalMembers", () => ({
  useAdminConfirmationModalMembers: () => ({
    isAdminConfirmationModalOpen: false,
    selectedMemberForConfirmation: null,
    loading: false,
    handleOpenAdminConfirmationModal: vi.fn(),
    handleCloseAdminConfirmationModal: vi.fn(),
    confirmMember: vi.fn().mockResolvedValue(undefined),
    getAdminStatus: () => ({ variant: "adminPending", key: "admin_pending" }),
    getAdminStatusSorter: () => 0,
  }),
}));
vi.mock("@features/members/hooks/modals/useRejectMemberModal", () => ({
  useRejectMemberModal: () => ({
    isRejectModalOpen: false,
    selectedMemberForRejection: null,
    loading: false,
    reason: "",
    setReason: vi.fn(),
    handleOpenRejectModal: vi.fn(),
    handleCloseRejectModal: vi.fn(),
    rejectMember: vi.fn().mockResolvedValue(undefined),
  }),
}));

// ── Import under test (AFTER the mocks) ───────────────────────────────────────
import Members from "../Members";

// ── Helpers ───────────────────────────────────────────────────────────────────
function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

function renderMembers(
  client = makeQueryClient(),
  page: React.ReactNode = <Members />,
  url = "/members/members",
) {
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>{page}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function column(key: string): Record<string, unknown> {
  const found = pageState.columns.find((col) => col.key === key);
  if (!found) throw new Error(`column ${key} not found`);
  return found;
}

type FieldChange = (
  value: unknown,
  record: Record<string, unknown>,
  form: unknown,
  dataIndex: string,
) => Record<string, unknown> | undefined;

beforeEach(() => {
  pageState.onboardingMode = false;
  pageState.members = [];
  pageState.rows = [];
  pageState.listFailed = false;
  pageState.columns = [];
  pageState.invitationDisabledReason = undefined;
  pageState.onSendInvitation = undefined;
  pageState.invitationValues = undefined;
});

// ── Tests ─────────────────────────────────────────────────────────────────────
describe("Members onboarding-mode columns", () => {
  it("keeps member_number read-only and entry_date disabled while off", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(column("member_number").readOnly).toBe(true);
    expect(column("member_number").disabled).toBeUndefined();
    expect(column("entry_date").disabled).toBe(true);
    const onTrialChange = column("is_trial").onFieldChange as FieldChange;
    expect(
      onTrialChange(true, { key: "m-1" }, null, "is_trial"),
    ).toBeUndefined();
  });

  it("makes member_number and entry_date editable while on, trial rows included", async () => {
    pageState.onboardingMode = true;
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(column("member_number").readOnly).toBe(false);
    // A disabled cell would save the stored number, so a numbered row could
    // never become a trial row.
    expect(column("member_number").disabled).toBeUndefined();
    expect(column("entry_date").disabled).toBe(false);
  });

  it("clears a typed member number when is_trial is ticked while on", async () => {
    pageState.onboardingMode = true;
    renderMembers();
    await screen.findByTestId("editable-table");

    const onTrialChange = column("is_trial").onFieldChange as FieldChange;
    const record = { key: "m-1", member_number: 17 };
    expect(onTrialChange(true, record, null, "is_trial")).toEqual({
      member_number: null,
    });
    expect(onTrialChange(false, record, null, "is_trial")).toBeUndefined();
  });
});

describe("Members invitation in onboarding mode", () => {
  it("lets the office invite members while onboarding mode is off", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(pageState.invitationDisabledReason).toBeNull();
  });

  it("disables member invitations with a reason while onboarding mode is on", async () => {
    pageState.onboardingMode = true;
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(pageState.invitationDisabledReason).toBe(
      "onboarding.mode.invitation_disabled",
    );
  });

  it("opens the invitation with the address of the row's login", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    act(() => {
      pageState.onSendInvitation!({
        key: "m-1",
        id: "m-1",
        first_name: "Ada",
        last_name: "Lovelace",
        email: "new@example.com",
        linked_user_info: {
          id: "user-1",
          email: "old@example.com",
          activated_at: "2026-02-02T09:00:00Z",
        },
      });
    });

    expect(await screen.findByTestId("invite-user-modal")).toBeInTheDocument();
    expect(pageState.invitationValues).toEqual({
      first_name: "Ada",
      last_name: "Lovelace",
      email: "old@example.com",
    });
  });
});

describe("Members bank details", () => {
  it("lists no bank columns", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    const keys = pageState.columns.map((col) => col.key);
    expect(keys).not.toContain("iban_masked");
    expect(keys).not.toContain("account_owner_masked");
  });

  it("opens the row's SEPA mandate in office mode", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    const cell = column("sepa_mandate").render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => React.ReactElement<{ onClick: () => void }>;
    act(() => cell(null, { key: "m-1", id: "m-1" }).props.onClick());

    const dialog = await screen.findByTestId("sepa-setup-modal");
    expect(dialog).toHaveAttribute("data-member", "m-1");
    expect(dialog).toHaveAttribute("data-office", "true");
  });
});

describe("Members exit button", () => {
  type Button = React.ReactElement<{ variant: string; onClick: () => void }>;

  function exitButton(record: Record<string, unknown>): Button | null {
    const cell = column("cancel").render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => Button | null;
    return cell(null, record);
  }

  const active = { key: "m-1", id: "m-1", admin_confirmed: true };
  const cancelled = {
    ...active,
    cancelled_at: "2026-03-31T10:00:00Z",
    cancelled_effective_at: "2026-12-31",
  };

  it("cancels a running membership", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    const button = exitButton(active);
    expect(button?.props.variant).toBe("cancel");
    act(() => button!.props.onClick());

    expect(
      await screen.findByTestId("cancel-membership-modal"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("correct-exit-date-modal"),
    ).not.toBeInTheDocument();
  });

  it("corrects the exit date of a cancelled membership and updates its row", async () => {
    const client = makeQueryClient();
    client.setQueryDefaults(["members", "list"], { gcTime: Infinity });
    client.setQueryData(["members", "list"], [cancelled]);
    renderMembers(client);
    await screen.findByTestId("editable-table");

    const button = exitButton(cancelled);
    expect(button?.props.variant).toBe("edit");
    act(() => button!.props.onClick());

    const dialog = await screen.findByTestId("correct-exit-date-modal");
    expect(dialog).toHaveAttribute("data-exit-date", "2026-12-31");
    expect(
      screen.queryByTestId("cancel-membership-modal"),
    ).not.toBeInTheDocument();

    act(() =>
      pageState.onCorrected!({
        id: "m-1",
        cancelled_effective_at: "2027-12-31",
      }),
    );
    expect(client.getQueryData(["members", "list"])).toEqual([
      { ...cancelled, cancelled_effective_at: "2027-12-31" },
    ]);
  });

  it("offers neither for an applicant", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(exitButton({ ...active, admin_confirmed: false })).toBeNull();
  });
});

describe("Members cooperative-share count", () => {
  const member = {
    key: "m-1",
    id: "m-1",
    coop_shares_total: "0",
    admin_confirmed: true,
  };

  /** Whether the count of `record` is marked as missing. */
  function isMarked(record: Record<string, unknown>): boolean {
    const cell = column("coop_shares_action").render as (
      value: unknown,
      record: Record<string, unknown>,
    ) => React.ReactNode;
    const { container, unmount } = render(<>{cell(null, record)}</>);
    const marked = container.querySelector(".member-coop-shares--missing");
    unmount();
    return marked !== null;
  }

  it("marks a current full member without shares", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(isMarked(member)).toBe(true);
    expect(isMarked({ ...member, coop_shares_total: "2" })).toBe(false);
    expect(isMarked({ ...member, is_trial: true })).toBe(false);
  });

  it("leaves an applicant and a departed member unmarked", async () => {
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(isMarked({ ...member, admin_confirmed: false })).toBe(false);
    expect(
      isMarked({ ...member, cancelled_at: "2026-03-31T10:00:00Z" }),
    ).toBe(false);
  });
});

describe("Members tiles", () => {
  const STATISTICS = { queryKey: ["members", "statistics"] };

  it("reload after a cancellation, a confirmation and a rejection", async () => {
    const client = makeQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderMembers(client);
    await screen.findByTestId("editable-table");

    pageState.onCancelled!();
    expect(invalidate).toHaveBeenCalledWith(STATISTICS);

    invalidate.mockClear();
    await pageState.onConfirm!({});
    expect(invalidate).toHaveBeenCalledWith(STATISTICS);

    invalidate.mockClear();
    await pageState.onReject!();
    expect(invalidate).toHaveBeenCalledWith(STATISTICS);
  });
});

describe("Members attention link", () => {
  const MEMBERS = [
    { key: "a", id: "a", admin_confirmed: true },
    { key: "b", id: "b", admin_confirmed: false },
  ];

  it("opens on the members awaiting approval when the link asks for them", async () => {
    pageState.members = MEMBERS;
    renderMembers(
      undefined,
      undefined,
      "/members/members?attention=members",
    );
    await screen.findByTestId("editable-table");

    expect(pageState.rows.map((row) => row.id)).toEqual(["b"]);
  });

  it("opens on every member without the parameter", async () => {
    pageState.members = MEMBERS;
    renderMembers();
    await screen.findByTestId("editable-table");

    expect(pageState.rows.map((row) => row.id)).toEqual(["a", "b"]);
  });
});

describe("Members failed load", () => {
  it("tells the table so and loads the list again on retry", async () => {
    pageState.listFailed = true;
    const client = makeQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderMembers(client);
    await screen.findByTestId("editable-table");

    expect(pageState.loadError).toBe(true);
    pageState.onRetry!();
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ["members", "list"],
      exact: true,
    });
  });
});

describe("Members (render-loop smoke test)", () => {
  it("renders without crashing", async () => {
    renderMembers();

    expect(await screen.findByText("members.list_members")).toBeInTheDocument();
    expect(screen.getByTestId("editable-table")).toBeInTheDocument();
  });

  // Members orchestrates a ~20-column table + seven modals + a dozen barrel
  // hooks. A healthy mount commits a handful of times (initial + memo settling);
  // a real setState-in-render loop produces thousands. 80 is a loose ceiling
  // (10× headroom) that still catches the bug.
  it("does not re-render in a loop on initial mount (Profiler smoke test)", async () => {
    const profiler = profileRenders();

    renderMembers(undefined, profiler.wrap(<Members />, "members"));

    await screen.findByText("members.list_members");
    await flushMicrotasks(50);

    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });
});
