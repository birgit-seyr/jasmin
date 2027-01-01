/**
 * Subscriptions: what the page itself owns — row permissions, the "needs
 * attention" filter, the new-row defaults and the save guard handed to the
 * table, and which modal a row action opens.
 *
 * Heavy page: the list data and column hooks, the EditableTable, the child
 * cards and every modal are stubbed. The table stub records the props it was
 * given and lists the member of each row; the column-hook stub records the
 * row callbacks, so a test can fire a row action as the column would. The
 * admin-confirmation and reject hooks run for real.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";

import type { SubscriptionRecord } from "../types";

interface TableProps {
  initialData: SubscriptionRecord[];
  loading: boolean;
  loadError: boolean;
  onRetry: () => void;
  permissions: {
    canAdd: boolean;
    canEdit: boolean;
    canDelete: boolean;
    canEditRecord: (record: TableRecord) => boolean;
    canDeleteRecord: (record: TableRecord) => boolean;
  };
  customEdit: (
    record: TableRecord,
    form: { setFieldsValue: (values: Record<string, unknown>) => void },
  ) => TableRecord;
  customSave: (data: Record<string, unknown>) => Record<string, unknown>;
  deleteConfirmMessage: (record: TableRecord) => string | undefined;
}

interface ColumnArgs {
  renewalOverlaps: ReadonlyMap<string, SubscriptionRecord>;
  onCancel: (record: SubscriptionRecord) => void;
  onShowSepaDetails: (
    status: Record<string, unknown> | undefined,
    record: SubscriptionRecord,
  ) => void;
  onOpenAdminConfirmation: (record: SubscriptionRecord) => void;
  adminStatusSorter: (
    a: TableRecord,
    b: TableRecord,
    sortOrder?: "ascend" | "descend",
  ) => number;
}

const state = vi.hoisted(() => ({
  isOffice: true,
  settings: {} as Record<string, unknown>,
  rows: [] as unknown[],
  isFetching: false,
  isError: false,
  paymentCycles: [] as { value: string; label: string; choice: string }[],
  recentlyAddedIds: new Set<string>(),
  invalidateData: vi.fn(),
  tableProps: null as unknown,
  columnArgs: null as unknown,
  notify: { validationError: vi.fn(), success: vi.fn(), error: vi.fn() },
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

vi.mock("@hooks/index", async (importOriginal) => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key in state.settings ? state.settings[key] : defaultValue,
  });
  const getMandateForMember = () => undefined;
  return {
    ...(await importOriginal<Record<string, unknown>>()),
    useTenant: () => tenant,
    useDateFormat: () => ({ dateFormat: "YYYY-MM-DD" }),
    useSepaMandateStatus: () => ({ getMandateForMember }),
  };
});

vi.mock("@shared/auth", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useRoles: () => ({ isOffice: state.isOffice }),
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("@features/abos/hooks/useSubscriptionListData", () => {
  const noop = () => {};
  const emptyMap = new Map();
  const noOptions = () => [];
  return {
    useSubscriptionListData: () => ({
      data: state.rows,
      isFetching: state.isFetching,
      isError: state.isError,
      invalidateData: state.invalidateData,
      onSaveSuccess: noop,
      onDeleteSuccess: noop,
      recentlyAddedIds: state.recentlyAddedIds,
      members: [],
      paymentCycles: state.paymentCycles,
      allShareTypeVariations: [],
      variationDeliveryCycleById: emptyMap,
      getDeliveryStationDaysForRow: noOptions,
      getShareTypeVariationsForRow: noOptions,
    }),
  };
});

vi.mock("@features/abos/hooks/columns/useSubscriptionListColumns", () => {
  const columns: unknown[] = [];
  return {
    useSubscriptionListColumns: (args: unknown) => {
      state.columnArgs = args;
      return { columns };
    },
  };
});

vi.mock("@features/abos/hooks/useSubscriptionListApiFunctions", () => {
  const apiFunctions = {};
  return { useSubscriptionListApiFunctions: () => apiFunctions };
});

vi.mock("@shared/tables", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  EditableTable: (props: TableProps) => {
    state.tableProps = props;
    return (
      <ul data-testid="table" data-loading={String(props.loading)}>
        {props.initialData.map((row) => (
          <li key={String(row.id)}>{row.member_string}</li>
        ))}
      </ul>
    );
  },
}));

vi.mock("@shared/modals", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  LoggingModal: () => null,
  SepaMandateDetailsModal: ({
    open,
    memberName,
    onEdit,
  }: {
    open: boolean;
    memberName: string;
    onEdit?: () => void;
  }) =>
    open ? (
      <div data-testid="sepa-details">
        {memberName}
        {onEdit && (
          <button type="button" onClick={onEdit}>
            edit mandate
          </button>
        )}
      </div>
    ) : null,
}));

vi.mock("@features/members/modals/SepaSetupModal", () => ({
  default: ({ open, memberId }: { open: boolean; memberId: string }) =>
    open ? <div data-testid="sepa-setup">{memberId}</div> : null,
}));

vi.mock("@features/abos/modals/CancelSubscriptionModal", () => ({
  CancelSubscriptionModal: ({
    open,
    subscription,
    renewal,
  }: {
    open: boolean;
    subscription: SubscriptionRecord | null;
    renewal: SubscriptionRecord | null;
  }) =>
    open ? (
      <div data-testid="cancel-modal" data-renewal={renewal?.id ?? "none"}>
        {subscription?.id}
      </div>
    ) : null,
}));

vi.mock("@features/abos/modals/AdminConfirmationModalSubscriptions", () => ({
  AdminConfirmationModalSubscriptions: ({
    open,
    overlapping,
    onReject,
  }: {
    open: boolean;
    overlapping?: SubscriptionRecord;
    onReject: () => void;
  }) =>
    open ? (
      <div data-testid="confirm-modal" data-overlapping={overlapping?.id ?? "none"}>
        <button type="button" onClick={onReject}>
          reject instead
        </button>
      </div>
    ) : null,
}));

vi.mock("@features/abos/modals/RejectSubscriptionModal", () => ({
  RejectSubscriptionModal: ({
    open,
    subscription,
  }: {
    open: boolean;
    subscription: SubscriptionRecord | null;
  }) =>
    open ? <div data-testid="reject-modal">{subscription?.id}</div> : null,
}));

vi.mock("@features/abos/modals/ExistingSubscriptionImportModal", () => ({
  default: ({ open, uploadAllowed }: { open: boolean; uploadAllowed: boolean }) =>
    open ? (
      <div data-testid="import-modal" data-upload-allowed={String(uploadAllowed)} />
    ) : null,
}));

vi.mock("@features/abos/components/SubscriptionStatsCards", () => ({
  default: () => null,
}));
vi.mock("@features/abos/components/SubscriptionsBulkActions", () => ({
  default: () => <div data-testid="bulk-actions" />,
}));
vi.mock("@features/members/components/OnboardingMode", () => ({
  OnboardingModeBanner: () => null,
  OnboardingModeSwitch: () => null,
}));

import Subscriptions from "../Subscriptions";

const table = () => state.tableProps as TableProps;
const columnArgs = () => state.columnArgs as ColumnArgs;

function subscription(overrides: Partial<SubscriptionRecord>): SubscriptionRecord {
  return {
    key: String(overrides.id ?? "s"),
    id: "s",
    member: "m1",
    member_string: "Member",
    valid_from: "2027-01-04",
    valid_until: "2027-12-26",
    admin_confirmed: true,
    admin_rejected_at: null,
    cancelled_at: null,
    ...overrides,
  };
}

function renderPage(wrap: (node: ReactNode) => ReactNode = (node) => node) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    wrap(
      <QueryClientProvider client={client}>
        <Subscriptions />
      </QueryClientProvider>,
    ),
  );
}

beforeEach(() => {
  state.isOffice = true;
  state.settings = {};
  state.rows = [];
  state.isFetching = false;
  state.isError = false;
  state.paymentCycles = [];
  state.recentlyAddedIds = new Set();
  state.invalidateData.mockReset();
  state.tableProps = null;
  state.columnArgs = null;
  state.notify.validationError.mockReset();
});

describe("Subscriptions", () => {
  it("settles in a bounded number of commits on mount", async () => {
    state.rows = [
      subscription({ id: "a", member_string: "Anna" }),
      subscription({ id: "b", member_string: "Ben", admin_confirmed: false }),
    ];
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByText("Anna");
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(50);
  });

  it("hands the rows and the refetch state to the table", () => {
    state.rows = [subscription({ id: "a", member_string: "Anna" })];
    state.isFetching = true;

    renderPage();

    expect(screen.getByText("Anna")).toBeInTheDocument();
    expect(screen.getByTestId("table")).toHaveAttribute("data-loading", "true");
  });

  it("tells the table about a failed load and loads again on retry", () => {
    state.isError = true;

    renderPage();

    expect(table().loadError).toBe(true);
    table().onRetry();
    expect(state.invalidateData).toHaveBeenCalledOnce();
  });

  it("locks confirmed and rejected rows, and keeps protected ones", () => {
    renderPage();
    const { permissions } = table();
    const placeholder = { key: -1 } as TableRecord;
    const pending = subscription({ id: "p", admin_confirmed: false });
    const confirmed = subscription({ id: "c" });
    const rejected = subscription({
      id: "r",
      admin_confirmed: false,
      admin_rejected_at: "2026-11-02T10:00:00Z",
    });
    const protectedRow = subscription({
      id: "x",
      admin_confirmed: false,
      can_be_deleted: false,
    });

    expect(permissions).toMatchObject({ canAdd: true, canEdit: true, canDelete: true });
    expect(permissions.canEditRecord(placeholder)).toBe(true);
    expect(permissions.canDeleteRecord(placeholder)).toBe(true);
    expect(permissions.canEditRecord(pending)).toBe(true);
    expect(permissions.canDeleteRecord(pending)).toBe(true);
    expect(permissions.canEditRecord(confirmed)).toBe(false);
    expect(permissions.canDeleteRecord(confirmed)).toBe(false);
    expect(permissions.canEditRecord(rejected)).toBe(false);
    expect(permissions.canDeleteRecord(rejected)).toBe(false);
    expect(permissions.canEditRecord(protectedRow)).toBe(true);
    expect(permissions.canDeleteRecord(protectedRow)).toBe(false);
  });

  it("is read-only for everyone but the office, without its tools", () => {
    state.isOffice = false;

    renderPage();

    expect(table().permissions).toMatchObject({
      canAdd: false,
      canEdit: false,
      canDelete: false,
    });
    expect(screen.queryByTestId("bulk-actions")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "onboarding.abos_link" }),
    ).not.toBeInTheDocument();
  });

  it("filters to the subscriptions awaiting confirmation and back", async () => {
    state.rows = [
      subscription({ id: "a", member_string: "Confirmed" }),
      subscription({ id: "b", member_string: "Pending", admin_confirmed: false }),
      subscription({
        id: "c",
        member_string: "Rejected",
        admin_confirmed: false,
        admin_rejected_at: "2026-11-02T10:00:00Z",
      }),
      subscription({
        id: "d",
        member_string: "Cancelled",
        admin_confirmed: false,
        cancelled_at: "2026-11-02T10:00:00Z",
      }),
    ];
    renderPage();
    const chip = screen.getByRole("button", { name: "abos.attention_chip" });

    expect(chip.closest(".ant-badge")).toHaveTextContent("1");
    await userEvent.click(chip);

    expect(table().initialData.map((row) => row.member_string)).toEqual([
      "Pending",
    ]);

    await userEvent.click(chip);

    expect(table().initialData).toHaveLength(4);
  });

  it("offers no attention filter when nothing awaits confirmation", () => {
    state.rows = [subscription({ id: "a" })];

    renderPage();

    expect(
      screen.queryByRole("button", { name: "abos.attention_chip" }),
    ).not.toBeInTheDocument();
  });

  it("starts a new row as a single non-trial subscription paid monthly", () => {
    state.paymentCycles = [
      { value: "cyc-q", label: "Quarterly", choice: "QUARTERLY" },
      { value: "cyc-m", label: "Monthly", choice: "MONTHLY" },
    ];
    renderPage();
    const setFieldsValue = vi.fn();

    const record = table().customEdit({ key: -1 }, { setFieldsValue });

    const defaults = {
      is_trial: false,
      quantity: 1,
      payment_cycle: "cyc-m",
      payment_cycle_name: "cyc-m",
    };
    expect(setFieldsValue).toHaveBeenCalledWith(defaults);
    expect(record).toEqual({ key: -1, ...defaults });
  });

  it("pre-fills the only payment cycle there is, whatever it is", () => {
    state.paymentCycles = [{ value: "cyc-a", label: "Annually", choice: "ANNUALLY" }];
    renderPage();
    const setFieldsValue = vi.fn();

    table().customEdit({ key: -1 }, { setFieldsValue });

    expect(setFieldsValue).toHaveBeenCalledWith(
      expect.objectContaining({ payment_cycle: "cyc-a" }),
    );
  });

  it("leaves an existing row as it is when editing starts", () => {
    renderPage();
    const setFieldsValue = vi.fn();
    const existing = subscription({ id: "a", admin_confirmed: false });

    expect(table().customEdit(existing, { setFieldsValue })).toBe(existing);
    expect(setFieldsValue).not.toHaveBeenCalled();
  });

  it("refuses to save a cancellation date outside the term", () => {
    renderPage();

    expect(() =>
      table().customSave({
        valid_from: "2027-01-04",
        valid_until: "2027-12-26",
        cancelled_effective_at: "2028-01-02",
      }),
    ).toThrow("validation.cancelled_date_must_be_between_valid_dates");
    expect(state.notify.validationError).toHaveBeenCalledWith(
      "validation.cancelled_date_must_be_between_valid_dates",
    );
  });

  it("saves a row as non-trial unless it says otherwise", () => {
    renderPage();

    expect(table().customSave({ quantity: 2 })).toEqual({
      quantity: 2,
      is_trial: false,
    });
    expect(table().customSave({ is_trial: true })).toEqual({ is_trial: true });
    expect(state.notify.validationError).not.toHaveBeenCalled();
  });

  it("says what deleting a renewal means", () => {
    renderPage();
    const { deleteConfirmMessage } = table();

    expect(
      deleteConfirmMessage(
        subscription({ admin_confirmed: false, previous_subscription: "s-1" }),
      ),
    ).toBe("abos.renewal_delete_confirm");
    expect(
      deleteConfirmMessage(
        subscription({ admin_confirmed: false, previous_subscription: null }),
      ),
    ).toBeUndefined();
  });

  it("opens the cancel modal for the row", () => {
    renderPage();

    act(() => columnArgs().onCancel(subscription({ id: "s-7" })));

    expect(screen.getByTestId("cancel-modal")).toHaveTextContent("s-7");
  });

  it("hands the cancel modal the row's renewal", () => {
    const term = subscription({ id: "s-7" });
    state.rows = [
      term,
      subscription({ id: "other", previous_subscription: "s-6" }),
      subscription({ id: "s-8", previous_subscription: "s-7" }),
    ];
    renderPage();

    act(() => columnArgs().onCancel(term));

    expect(screen.getByTestId("cancel-modal")).toHaveAttribute(
      "data-renewal",
      "s-8",
    );
  });

  it("hands over a confirmed renewal under notice to a later date", () => {
    const term = subscription({ id: "s-7" });
    state.rows = [
      term,
      subscription({
        id: "s-8",
        previous_subscription: "s-7",
        cancelled_at: "2026-11-02T10:00:00Z",
        cancelled_effective_at: "2027-06-27",
      }),
    ];
    renderPage();

    act(() => columnArgs().onCancel(term));

    expect(screen.getByTestId("cancel-modal")).toHaveAttribute(
      "data-renewal",
      "s-8",
    );
  });

  it.each([
    ["cancelled", { cancelled_at: "2026-11-02T10:00:00Z" }],
    [
      "cancelled before its start",
      {
        cancelled_at: "2026-11-02T10:00:00Z",
        cancelled_effective_at: "2027-01-03",
      },
    ],
    [
      "a draft a member's exit cancelled",
      {
        admin_confirmed: false,
        cancelled_at: "2026-11-02T10:00:00Z",
        cancelled_effective_at: "2027-06-27",
      },
    ],
    [
      "rejected",
      { admin_confirmed: false, admin_rejected_at: "2026-11-02T10:00:00Z" },
    ],
    ["another member's", { member: "m2" }],
  ])("leaves out a renewal that is %s", (_, overrides) => {
    const term = subscription({ id: "s-7" });
    state.rows = [
      term,
      subscription({ id: "s-8", previous_subscription: "s-7", ...overrides }),
    ];
    renderPage();

    act(() => columnArgs().onCancel(term));

    expect(screen.getByTestId("cancel-modal")).toHaveAttribute(
      "data-renewal",
      "none",
    );
  });

  it("shows an active mandate's details and lets the office edit it", async () => {
    renderPage();

    act(() =>
      columnArgs().onShowSepaDetails(
        {
          has_active_sepa_mandate: true,
          sepa_mandate_signed_at: "2026-12-01",
        },
        subscription({ member: "m-42", member_string: "Ada Acker" }),
      ),
    );

    expect(screen.getByTestId("sepa-details")).toHaveTextContent("Ada Acker");
    expect(screen.queryByTestId("sepa-setup")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "edit mandate" }));

    expect(screen.queryByTestId("sepa-details")).not.toBeInTheDocument();
    expect(screen.getByTestId("sepa-setup")).toHaveTextContent("m-42");
  });

  it("goes straight to recording a mandate the member lacks", () => {
    renderPage();

    act(() =>
      columnArgs().onShowSepaDetails(
        { has_active_sepa_mandate: false },
        subscription({ member: "m-43" }),
      ),
    );

    expect(screen.queryByTestId("sepa-details")).not.toBeInTheDocument();
    expect(screen.getByTestId("sepa-setup")).toHaveTextContent("m-43");
  });

  it("treats a mandate signed after the term ends as missing", () => {
    renderPage();

    act(() =>
      columnArgs().onShowSepaDetails(
        { has_active_sepa_mandate: true, sepa_mandate_signed_at: "2028-02-01" },
        subscription({ member: "m-44", valid_until: "2027-12-26" }),
      ),
    );

    expect(screen.getByTestId("sepa-setup")).toHaveTextContent("m-44");
  });

  it("moves from the confirmation to rejecting the same subscription", async () => {
    renderPage();

    act(() =>
      columnArgs().onOpenAdminConfirmation(
        subscription({ id: "s-9", admin_confirmed: false }),
      ),
    );
    await userEvent.click(screen.getByRole("button", { name: "reject instead" }));

    expect(screen.queryByTestId("confirm-modal")).not.toBeInTheDocument();
    expect(screen.getByTestId("reject-modal")).toHaveTextContent("s-9");
  });

  it("tells the list and the confirmation of a renewal beside another subscription", () => {
    const draft = subscription({
      id: "draft",
      previous_subscription: "old",
      admin_confirmed: false,
    });
    const other = subscription({ id: "new" });
    state.rows = [
      subscription({ id: "old", valid_from: "2026-01-05", valid_until: "2027-01-03" }),
      draft,
      other,
    ];
    renderPage();

    expect([...columnArgs().renewalOverlaps]).toEqual([["draft", other]]);

    act(() => columnArgs().onOpenAdminConfirmation(draft));
    expect(screen.getByTestId("confirm-modal")).toHaveAttribute(
      "data-overlapping",
      "new",
    );

    act(() => columnArgs().onOpenAdminConfirmation(other));
    expect(screen.getByTestId("confirm-modal")).toHaveAttribute(
      "data-overlapping",
      "none",
    );
  });

  it("keeps the subscriptions added on this visit on top of the status sort", () => {
    state.recentlyAddedIds = new Set(["new"]);
    renderPage();
    const sorter = columnArgs().adminStatusSorter;
    const added = subscription({ id: "new" });
    const pending = subscription({ id: "old", admin_confirmed: false });

    expect(sorter(added, pending, "ascend")).toBeLessThan(0);
    expect(sorter(added, pending, "descend")).toBeGreaterThan(0);
    expect(sorter(pending, added, "ascend")).toBeGreaterThan(0);
  });

  it("opens the import with the tenant's upload setting", async () => {
    state.settings = { allow_upload_for_data_lists: true };
    renderPage();

    expect(screen.getByTestId("bulk-actions")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "onboarding.abos_link" }),
    );

    expect(screen.getByTestId("import-modal")).toHaveAttribute(
      "data-upload-allowed",
      "true",
    );
  });
});
