/**
 * "My data" for a member: name and address are edited here, the bank account
 * is not. Direct debits use the account of the SEPA mandate, so the section
 * links to the mandate on the member's own page and never sends bank details.
 *
 * The generated hooks are mocked here, and the update hook runs the section's
 * own ``onSuccess`` / ``onError``.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Dayjs } from "dayjs";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

interface UpdateOptions {
  mutation: { onSuccess: () => void; onError: (error: unknown) => void };
}

const state = vi.hoisted(() => ({
  data: undefined as unknown,
  isLoading: false,
  loadError: null as unknown,
  refetch: vi.fn(),
  memberId: "m1" as string | null,
  update: vi.fn(),
  updateError: null as unknown,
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

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({
    dateFormat: "DD.MM.YYYY",
    formatDateWithFallback: (value?: string | null) => value ?? "-",
    formatDateForAPI: (value: Dayjs | null) =>
      value ? value.format("YYYY-MM-DD") : null,
  }),
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "login", member_id: state.memberId } }),
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMyMemberDataRetrieve: () => ({
    data: state.data,
    isLoading: state.isLoading,
    error: state.loadError,
    refetch: state.refetch,
  }),
  useCommissioningMyMemberDataPartialUpdate: (options: UpdateOptions) => ({
    mutate: (variables: unknown) => {
      state.update(variables);
      if (state.updateError) options.mutation.onError(state.updateError);
      else options.mutation.onSuccess();
    },
    isPending: false,
  }),
}));

import MemberSection from "../MemberSection";

const memberData = {
  member_number: 1042,
  is_trial: false,
  entry_date: "2025-01-06",
  coop_shares: [],
  first_name: "Ada",
  last_name: "Acker",
  company_name: "",
  pickup_name: "",
  address: "Feldweg 1",
  zip_code: "12345",
  city: "Hof",
  country: "DE",
  birth_date: "1990-05-17",
  admin_confirmed: true,
};

function renderSection() {
  const onSaved = vi.fn();
  const onLeave = vi.fn();
  render(
    <MemoryRouter>
      <MemberSection onSaved={onSaved} onLeave={onLeave} />
    </MemoryRouter>,
  );
  return { onSaved, onLeave };
}

function sentData() {
  return (state.update.mock.calls.at(-1)![0] as { data: Record<string, unknown> })
    .data;
}

async function save() {
  await userEvent.click(screen.getByRole("button", { name: "common.save" }));
}

beforeEach(() => {
  state.data = { ...memberData };
  state.isLoading = false;
  state.loadError = null;
  state.refetch.mockReset();
  state.memberId = "m1";
  state.update.mockReset();
  state.updateError = null;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("MemberSection", () => {
  it("saves the address and sends no bank details", async () => {
    const { onSaved } = renderSection();

    const address = screen.getByLabelText("profile.address");
    await userEvent.clear(address);
    await userEvent.type(address, "Wiesenweg 2");
    await save();

    const data = sentData();
    expect(data).toMatchObject({
      address: "Wiesenweg 2",
      first_name: "Ada",
      birth_date: "1990-05-17",
    });
    expect(data).not.toHaveProperty("iban");
    expect(data).not.toHaveProperty("account_owner");
    expect(state.notify.success).toHaveBeenCalledWith("profile.saved");
    expect(onSaved).toHaveBeenCalledOnce();
  });

  it("offers no bank fields", () => {
    renderSection();

    expect(screen.queryByLabelText("IBAN")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "profile.change_value" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "profile.set_value" }),
    ).not.toBeInTheDocument();
  });

  it("links to the SEPA mandate on the member's own page", async () => {
    const { onLeave } = renderSection();

    const link = screen.getByRole("link", { name: "profile.open_sepa_mandate" });
    expect(link).toHaveAttribute(
      "href",
      "/members/members/m1?sepa_mandate=open",
    );
    expect(screen.getByText(/profile\.bank_details_in_mandate/)).toBeInTheDocument();

    await userEvent.click(link);
    expect(onLeave).toHaveBeenCalledOnce();
  });

  it.each([
    ["the membership awaits approval", { admin_confirmed: false }, "m1"],
    ["the login has no member", {}, null],
  ])("says where the bank details are without a link while %s", (_case, data, memberId) => {
    state.data = { ...memberData, ...data };
    state.memberId = memberId;

    renderSection();

    expect(screen.getByText(/profile\.bank_details_in_mandate/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("shows the server's reason when a save is refused", async () => {
    state.updateError = {
      isAxiosError: true,
      response: { status: 400, data: { zip_code: ["Too long."] } },
    };
    const { onSaved } = renderSection();

    await save();

    expect(state.notify.error).toHaveBeenCalledWith("Too long.");
    expect(state.notify.success).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("locks the birth date once the membership is confirmed", () => {
    renderSection();

    expect(screen.getByLabelText("profile.birth_date")).toBeDisabled();
    expect(screen.getByText("profile.birth_date_locked")).toBeInTheDocument();
  });

  it("leaves the birth date open while the membership awaits approval", () => {
    state.data = { ...memberData, admin_confirmed: false };

    renderSection();

    expect(screen.getByLabelText("profile.birth_date")).toBeEnabled();
  });

  it("says the data couldn't be loaded, and loads again on request", async () => {
    state.data = undefined;
    state.loadError = new Error("boom");

    renderSection();

    expect(screen.getByText("profile.load_error")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "common.save" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("keeps the form and its data when a refetch fails", () => {
    state.loadError = new Error("boom");

    renderSection();

    expect(screen.getByLabelText("profile.address")).toHaveValue("Feldweg 1");
    expect(screen.queryByText("profile.load_error")).not.toBeInTheDocument();
  });
});
