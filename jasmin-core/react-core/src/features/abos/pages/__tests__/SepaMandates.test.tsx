/**
 * SepaMandates: the office's register of SEPA mandates — which profiles it
 * lists, the active toggle, the paper-received stamp and the hand-off to the
 * member's SEPA setup. Rendered through the real EditableTable; the generated
 * billing-profile hooks, the member selector, the child modals and AntD's
 * ``DatePicker`` (a plain date input) are the mocking boundary.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import dayjs, { type Dayjs } from "dayjs";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import type { BillingProfile } from "@shared/api/generated/models";

const state = vi.hoisted(() => ({
  roles: ["office"] as string[],
  settings: {} as Record<string, unknown>,
  profiles: [] as unknown[],
  isError: false,
  patch: vi.fn(),
  refetch: vi.fn(),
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

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key in state.settings ? state.settings[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "user-1", roles: state.roles } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock(
  "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles",
  () => ({
    usePaymentsBillingProfilesList: () => ({
      data: state.profiles,
      isLoading: false,
      isError: state.isError,
      refetch: state.refetch,
    }),
    usePaymentsBillingProfilesPartialUpdate: () => ({
      mutateAsync: state.patch,
      isPending: false,
    }),
  }),
);

vi.mock("@shared/selectors", () => ({
  MemberSelector: ({
    setSelectedMember,
  }: {
    setSelectedMember: (id: string) => void;
  }) => (
    <button type="button" onClick={() => setSelectedMember("m-new")}>
      pick member
    </button>
  ),
}));

vi.mock("@features/abos/modals/SepaMandateImportModal", () => ({
  default: ({ open, uploadAllowed }: { open: boolean; uploadAllowed: boolean }) =>
    open ? (
      <div data-testid="import-modal" data-upload-allowed={String(uploadAllowed)} />
    ) : null,
}));

vi.mock("@features/members/modals/SepaSetupModal", () => ({
  default: ({
    open,
    memberId,
    officeMode,
  }: {
    open: boolean;
    memberId: string;
    officeMode?: boolean;
  }) =>
    open ? (
      <div data-testid="sepa-setup" data-office-mode={String(officeMode)}>
        {memberId}
      </div>
    ) : null,
}));

vi.mock("@features/members/components/OpenMemberButton", () => ({
  default: () => null,
}));

vi.mock("antd", async (importOriginal) => {
  const actual = await importOriginal<typeof import("antd")>();
  const StubPicker = ({
    value,
    onChange,
  }: {
    value?: Dayjs | null;
    onChange?: (d: Dayjs | null) => void;
  }) => (
    <input
      data-testid="paper-date"
      value={value ? value.format("YYYY-MM-DD") : ""}
      onChange={(e) => onChange?.(e.target.value ? dayjs(e.target.value) : null)}
    />
  );
  return { ...actual, DatePicker: StubPicker };
});

import SepaMandates from "../SepaMandates";

function profile(overrides: Partial<BillingProfile>): BillingProfile {
  return {
    id: "bp-1",
    member: "m-1",
    member_string: "Ada Acker",
    payment_method: "SEPA_DD",
    is_active: true,
    is_sepa_ready: true,
    sepa_mandate_reference: "REF-1",
    iban_masked: "DE89 **** 3000",
    account_holder_masked: "A*** A****",
    sepa_mandate_signed_at: "2026-01-05",
    sepa_mandate_paper_received_at: null,
    ...overrides,
  } as BillingProfile;
}

function renderPage(wrap: (node: ReactNode) => ReactNode = (node) => node) {
  render(
    wrap(
      <QueryClientProvider client={new QueryClient()}>
        <SepaMandates />
      </QueryClientProvider>,
    ),
  );
}

function rowOf(memberName: string) {
  return screen.getByText(memberName).closest("tr")!;
}

async function confirmPopconfirm(okLabel: string) {
  const popover = await screen.findByRole("tooltip");
  await userEvent.click(within(popover).getByRole("button", { name: okLabel }));
}

beforeEach(() => {
  state.roles = ["office"];
  state.settings = {};
  state.profiles = [];
  state.isError = false;
  state.patch.mockReset().mockResolvedValue({});
  state.refetch.mockReset();
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("SepaMandates", () => {
  it("does not re-render in a loop on mount", async () => {
    state.profiles = [profile({})];
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByText("Ada Acker");
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  it("lists SEPA profiles and withdrawn mandates, not plain bank transfers", () => {
    state.profiles = [
      profile({ id: "bp-1", member_string: "On SEPA" }),
      profile({
        id: "bp-2",
        member: "m-2",
        member_string: "Withdrawn",
        payment_method: "BANK_TRANSFER",
        sepa_mandate_reference: "REF-2",
      }),
      profile({
        id: "bp-3",
        member: "m-3",
        member_string: "Pays by transfer",
        payment_method: "BANK_TRANSFER",
        sepa_mandate_reference: null,
      }),
    ];

    renderPage();

    expect(rowOf("On SEPA")).toHaveTextContent("DE89 **** 3000");
    expect(rowOf("On SEPA")).toHaveTextContent("sepa.status_ready");
    expect(rowOf("Withdrawn")).toHaveTextContent("sepa.status_revoked");
    expect(screen.queryByText("Pays by transfer")).not.toBeInTheDocument();
  });

  it("says when the mandates failed to load, and loads them again", async () => {
    state.isError = true;
    renderPage();

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("deactivates an active mandate after confirmation", async () => {
    state.profiles = [profile({})];
    renderPage();

    await userEvent.click(
      within(rowOf("Ada Acker")).getByRole("button", { name: "sepa.deactivate" }),
    );
    expect(state.patch).not.toHaveBeenCalled();
    await confirmPopconfirm("sepa.deactivate");

    await waitFor(() =>
      expect(state.patch).toHaveBeenCalledWith({
        id: "bp-1",
        data: { member: "m-1", is_active: false },
      }),
    );
    expect(state.notify.success).toHaveBeenCalledWith("sepa.deactivated");
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("reactivates an inactive mandate", async () => {
    state.profiles = [profile({ is_active: false })];
    renderPage();

    expect(rowOf("Ada Acker")).toHaveTextContent("sepa.status_inactive");
    await userEvent.click(
      within(rowOf("Ada Acker")).getByRole("button", { name: "sepa.reactivate" }),
    );
    await confirmPopconfirm("sepa.reactivate");

    await waitFor(() =>
      expect(state.patch).toHaveBeenCalledWith({
        id: "bp-1",
        data: { member: "m-1", is_active: true },
      }),
    );
    expect(state.notify.success).toHaveBeenCalledWith("sepa.reactivated");
  });

  it("shows the server's reason when the toggle is refused", async () => {
    state.profiles = [profile({})];
    state.patch.mockRejectedValue({
      isAxiosError: true,
      response: { status: 400, data: { message: "Open charges need it." } },
    });
    renderPage();

    await userEvent.click(
      within(rowOf("Ada Acker")).getByRole("button", { name: "sepa.deactivate" }),
    );
    await confirmPopconfirm("sepa.deactivate");

    await waitFor(() =>
      expect(state.notify.error).toHaveBeenCalledWith("Open charges need it."),
    );
    expect(state.notify.success).not.toHaveBeenCalled();
    expect(state.refetch).not.toHaveBeenCalled();
  });

  it("sets a withdrawn mandate up again through the member's SEPA setup", async () => {
    state.profiles = [
      profile({
        member: "m-2",
        member_string: "Withdrawn",
        payment_method: "BANK_TRANSFER",
      }),
    ];
    renderPage();

    expect(
      within(rowOf("Withdrawn")).queryByRole("button", { name: "sepa.deactivate" }),
    ).not.toBeInTheDocument();
    await userEvent.click(
      within(rowOf("Withdrawn")).getByRole("button", { name: "sepa.set_up_again" }),
    );

    const setup = screen.getByTestId("sepa-setup");
    expect(setup).toHaveTextContent("m-2");
    expect(setup).toHaveAttribute("data-office-mode", "true");
  });

  it("stamps when the paper mandate arrived", async () => {
    state.profiles = [profile({ sepa_mandate_paper_received_at: "2026-02-01" })];
    renderPage();

    await userEvent.click(
      within(rowOf("Ada Acker")).getByRole("button", {
        name: "sepa.edit_paper_received",
      }),
    );
    const input = screen.getByTestId("paper-date");
    expect(input).toHaveValue("2026-02-01");
    fireEvent.change(input, { target: { value: "2026-02-14" } });
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(state.patch).toHaveBeenCalledWith({
        id: "bp-1",
        data: { member: "m-1", sepa_mandate_paper_received_at: "2026-02-14" },
      }),
    );
    expect(state.notify.success).toHaveBeenCalledWith("sepa.paper_saved");
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("clears the paper date when the office empties it", async () => {
    state.profiles = [profile({ sepa_mandate_paper_received_at: "2026-02-01" })];
    renderPage();

    await userEvent.click(
      within(rowOf("Ada Acker")).getByRole("button", {
        name: "sepa.edit_paper_received",
      }),
    );
    fireEvent.change(screen.getByTestId("paper-date"), { target: { value: "" } });
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(state.patch).toHaveBeenCalledWith({
        id: "bp-1",
        data: { member: "m-1", sepa_mandate_paper_received_at: null },
      }),
    );
  });

  it("adds a mandate by picking the member first", async () => {
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "sepa.add_mandate" }));
    const dialog = screen.getByRole("dialog");
    const next = within(dialog).getByRole("button", { name: "common.next" });

    expect(next).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("button", { name: "pick member" }));
    await userEvent.click(next);

    expect(screen.getByTestId("sepa-setup")).toHaveTextContent("m-new");
  });

  it("opens the import with the tenant's upload setting", async () => {
    state.settings = { allow_upload_for_data_lists: true };
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "onboarding.sepa_link" }));

    expect(screen.getByTestId("import-modal")).toHaveAttribute(
      "data-upload-allowed",
      "true",
    );
  });

  it("is a plain list for everyone but the office", () => {
    state.roles = ["staff"];
    state.profiles = [profile({})];

    renderPage();

    expect(screen.getByText("Ada Acker")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "sepa.deactivate" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "sepa.edit_paper_received" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "sepa.add_mandate" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "onboarding.sepa_link" }),
    ).not.toBeInTheDocument();
  });
});
