import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AdminPendingDeletion } from "@shared/api/generated/models";

const rows = vi.hoisted(() => ({
  pending: [] as AdminPendingDeletion[],
  loadFailed: false,
  refetch: vi.fn(),
}));
const approval = vi.hoisted(() => ({
  mutate: vi.fn(),
  preview: undefined as unknown,
  previewedRequestId: undefined as string | undefined,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) => {
      if (options && "channel" in options) return `${key}:${String(options.channel)}`;
      if (options && "count" in options) return `${key}:${String(options.count)}`;
      return key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return {
    useTenant: () => tenant,
    useDateFormat: () => ({ formatDate: (value: string) => value }),
    useTimeFormat: () => ({ formatDateTime: (value: string) => value }),
  };
});

vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  useGdprAdminPendingDeletionsRetrieve: () => ({
    data: rows.loadFailed ? undefined : { pending: rows.pending },
    isFetching: false,
    isError: rows.loadFailed,
    refetch: rows.refetch,
  }),
  useGdprAdminApproveDeletionCreate: () => ({
    mutate: approval.mutate,
    isPending: false,
  }),
  useGdprAdminPendingDeletionsPreviewRetrieve: (
    requestId: string,
    options: { query: { enabled: boolean } },
  ) => {
    if (options.query.enabled) approval.previewedRequestId = requestId;
    return {
      data: options.query.enabled ? approval.preview : undefined,
      isLoading: false,
      isError: false,
    };
  },
  getGdprAdminPendingDeletionsRetrieveQueryKey: () => ["pending"],
  getGdprAdminDecidedDeletionsListQueryKey: () => ["decided"],
}));

import PendingDeletionsTable from "../PendingDeletionsTable";

function row(overrides: Partial<AdminPendingDeletion>): AdminPendingDeletion {
  return {
    id: "r1",
    requested_email: "self@example.com",
    subject_label: "self@example.com",
    member_id: null,
    reseller_id: null,
    channel: "self_service",
    requested_at: "2026-10-01T10:00:00Z",
    due_on: "2999-01-01",
    email_confirmed_at: "2026-10-01T10:05:00Z",
    current_user_email: "self@example.com",
    blockers: [],
    blocker_codes: [],
    ...overrides,
  };
}

describe("PendingDeletionsTable", () => {
  afterEach(() => {
    rows.loadFailed = false;
  });

  it("says the requests couldn't be loaded, not that none is open, and retries", () => {
    rows.loadFailed = true;
    rows.refetch.mockReset();

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText("gdpr.no_pending")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(rows.refetch).toHaveBeenCalledTimes(1);
  });

  it("says so when no request is open", () => {
    rows.pending = [];

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByText("gdpr.no_pending")).toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });

  it("names the member an office-filed request is for and how they asked", () => {
    rows.pending = [
      row({}),
      row({
        id: "r2",
        requested_email: "",
        subject_label: "Paula Paper (#1042)",
        member_id: "MeMbEr000001",
        channel: "letter",
        email_confirmed_at: null,
        current_user_email: null,
        blockers: ["1 open CoopShare(s)"],
        blocker_codes: [{ code: "open_coop_shares", count: 1 }],
      }),
    ];

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getAllByText("self@example.com")).toHaveLength(1);
    expect(screen.getByText("Paula Paper (#1042)")).toBeInTheDocument();
    // Only the office-filed row says it was filed, and how.
    expect(
      screen.getAllByText("gdpr.filed_by_office:gdpr.channel.letter"),
    ).toHaveLength(1);
  });

  it("shows the due date", () => {
    rows.pending = [row({})];

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByText("2999-01-01")).toBeInTheDocument();
    expect(screen.queryByText("gdpr.overdue")).not.toBeInTheDocument();
  });

  it("marks a request past its due date", () => {
    rows.pending = [row({ due_on: "2020-01-01" })];

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByText("2020-01-01")).toBeInTheDocument();
    expect(screen.getByText("gdpr.overdue")).toBeInTheDocument();
  });

  it("words what still blocks a request and can't approve it", () => {
    rows.pending = [
      row({
        blockers: [
          "2 open CoopShare(s) (GenG §5: cancel before anonymisation)",
          "1 unpaid finalized invoice(s) (UStG §14b: 10-year retention from issue date)",
        ],
        blocker_codes: [
          { code: "open_coop_shares", count: 2 },
          { code: "unpaid_invoices", count: 1 },
        ],
      }),
    ];

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByText("gdpr.blocker.open_coop_shares:2")).toBeInTheDocument();
    expect(screen.getByText("gdpr.blocker.unpaid_invoices:1")).toBeInTheDocument();
    expect(screen.queryByText(/open CoopShare/)).not.toBeInTheDocument();
    expect(screen.getByText("gdpr.approve").closest("button")).toBeDisabled();
  });

  it("says why a blocked request can't be approved, and nothing for one that can", () => {
    rows.pending = [
      row({
        blockers: ["1 open CoopShare(s)"],
        blocker_codes: [{ code: "open_coop_shares", count: 1 }],
      }),
    ];
    const { unmount } = render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(
      screen.getByRole("img", { name: "gdpr.approve_blocked_tooltip" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("gdpr.approve").closest("button"),
    ).toHaveAccessibleDescription("gdpr.approve_blocked_tooltip");
    unmount();

    rows.pending = [row({})];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(
      screen.queryByRole("img", { name: "gdpr.approve_blocked_tooltip" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("gdpr.approve").closest("button"),
    ).not.toHaveAttribute("aria-describedby");
  });

  it("shows what the erasure deletes before approving it", () => {
    rows.pending = [row({})];
    approval.mutate.mockReset();
    approval.preview = {
      user_id: "u1",
      user_email: "self@example.com",
      persona: "member",
      has_member: true,
      has_reseller: false,
      can_anonymize_now: true,
      retention_blocks: [],
      retention_block_codes: [],
      model_count: 1,
      field_count: 2,
      models: [
        {
          model: "commissioning.Member",
          row_count: 1,
          scrubbed_fields: [
            { field: "first_name", action: "tombstone", becomes: "x" },
            { field: "email", action: "pii_immediate", becomes: "y" },
          ],
        },
      ],
      side_channels: [{ target: "auditlog", description: "server text" }],
      contact_kept_for_station: false,
    };

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByText("gdpr.approve"));

    const dialog = screen.getByRole("dialog");
    expect(approval.previewedRequestId).toBe("r1");
    expect(within(dialog).getByText("gdpr.preview.model.member")).toBeInTheDocument();
    expect(within(dialog).getByText(/first_name, email/)).toBeInTheDocument();
    expect(
      within(dialog).getByText("gdpr.preview.side_channel.auditlog"),
    ).toBeInTheDocument();
    expect(approval.mutate).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByText("gdpr.preview.approve"));

    expect(approval.mutate).toHaveBeenCalledWith({ requestId: "r1" });
  });

  it("can't approve while the preview reports a retention obligation", () => {
    rows.pending = [row({})];
    approval.mutate.mockReset();
    approval.preview = {
      user_id: "u1",
      user_email: "self@example.com",
      persona: "member",
      has_member: true,
      has_reseller: false,
      can_anonymize_now: false,
      retention_blocks: ["1 open CoopShare(s)"],
      retention_block_codes: [{ code: "open_coop_shares", count: 1 }],
      model_count: 0,
      field_count: 0,
      models: [],
      side_channels: [],
      contact_kept_for_station: false,
    };

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PendingDeletionsTable onRejectRequested={vi.fn()} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByText("gdpr.approve"));

    const dialog = screen.getByRole("dialog");
    expect(
      within(dialog).getByText("gdpr.blocker.open_coop_shares:1"),
    ).toBeInTheDocument();
    expect(within(dialog).queryByText("1 open CoopShare(s)")).not.toBeInTheDocument();
    expect(
      within(dialog).getByText("gdpr.preview.approve").closest("button"),
    ).toBeDisabled();
  });
});
