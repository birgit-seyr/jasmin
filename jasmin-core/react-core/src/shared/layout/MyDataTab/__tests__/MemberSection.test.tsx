/**
 * "My data" for a member: the encrypted IBAN and account owner are sent only
 * when the member opened their edit, so saving the address never clears a
 * stored value the member can't see.
 *
 * The step-up password prompt lives in the API client's interceptor: a
 * cancelled prompt hands the save the original 403
 * ``auth.step_up_required``. The generated hooks are mocked here, and the
 * update hook runs the section's own ``onSuccess`` / ``onError``.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Dayjs } from "dayjs";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

interface UpdateOptions {
  mutation: { onSuccess: () => void; onError: (error: unknown) => void };
}

const state = vi.hoisted(() => ({
  data: undefined as unknown,
  isLoading: false,
  loadError: null as unknown,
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

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMyMemberDataRetrieve: () => ({
    data: state.data,
    isLoading: state.isLoading,
    error: state.loadError,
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
  admin_confirmed: false,
  iban_stored: true,
  account_owner_stored: true,
};

function renderSection() {
  const onSaved = vi.fn();
  render(<MemberSection onSaved={onSaved} />);
  return { onSaved };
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
  state.update.mockReset();
  state.updateError = null;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("MemberSection", () => {
  it("saves the address without touching the stored bank details", async () => {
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

  it("sends a new IBAN once the member opened its edit, then closes the edit", async () => {
    const { onSaved } = renderSection();

    await userEvent.click(
      screen.getAllByRole("button", { name: "profile.change_value" })[0]!,
    );
    await userEvent.type(screen.getByLabelText("IBAN"), "DE89370400440532013000");
    await save();

    expect(sentData()).toMatchObject({ iban: "DE89370400440532013000" });
    expect(sentData()).not.toHaveProperty("account_owner");
    expect(onSaved).toHaveBeenCalledOnce();
    expect(screen.queryByLabelText("IBAN")).not.toBeInTheDocument();
  });

  it("sends the account owner only when its own edit is open", async () => {
    renderSection();

    await userEvent.click(
      screen.getAllByRole("button", { name: "profile.change_value" })[1]!,
    );
    await userEvent.type(
      screen.getByLabelText("profile.account_owner"),
      "Ada Acker",
    );
    await save();

    expect(sentData()).toMatchObject({ account_owner: "Ada Acker" });
    expect(sentData()).not.toHaveProperty("iban");
  });

  it("drops a typed IBAN when the member cancels its edit", async () => {
    renderSection();

    await userEvent.click(
      screen.getAllByRole("button", { name: "profile.change_value" })[0]!,
    );
    await userEvent.type(screen.getByLabelText("IBAN"), "DE00");
    await userEvent.click(screen.getByRole("button", { name: "common.cancel" }));
    await save();

    expect(sentData()).not.toHaveProperty("iban");
  });

  it("keeps the IBAN edit open with its value when the step-up is cancelled", async () => {
    state.updateError = {
      isAxiosError: true,
      response: {
        status: 403,
        data: {
          code: "auth.step_up_required",
          message: "Please confirm your password.",
          details: { ttl_seconds: 300 },
        },
      },
    };
    const { onSaved } = renderSection();

    await userEvent.click(
      screen.getAllByRole("button", { name: "profile.change_value" })[0]!,
    );
    await userEvent.type(screen.getByLabelText("IBAN"), "DE89370400440532013000");
    await save();

    expect(sentData()).toMatchObject({ iban: "DE89370400440532013000" });
    expect(state.notify.error).toHaveBeenCalledOnce();
    expect(state.notify.error.mock.calls[0]![0]).toEqual(expect.any(String));
    expect(state.notify.success).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
    expect(screen.getByLabelText("IBAN")).toHaveValue("DE89370400440532013000");
  });

  it("shows the server's reason when the IBAN is refused", async () => {
    state.updateError = {
      isAxiosError: true,
      response: { status: 400, data: { iban: ["Invalid IBAN checksum."] } },
    };
    renderSection();

    await userEvent.click(
      screen.getAllByRole("button", { name: "profile.change_value" })[0]!,
    );
    await userEvent.type(screen.getByLabelText("IBAN"), "DE00");
    await save();

    expect(state.notify.error).toHaveBeenCalledWith("Invalid IBAN checksum.");
  });

  it("offers to set bank details that aren't stored yet", () => {
    state.data = { ...memberData, iban_stored: false, account_owner_stored: false };

    renderSection();

    expect(screen.getAllByText("profile.not_stored")).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "profile.set_value" })).toHaveLength(2);
    expect(screen.queryByText("gdpr.stored")).not.toBeInTheDocument();
  });

  it("locks the birth date once the membership is confirmed", () => {
    state.data = { ...memberData, admin_confirmed: true };

    renderSection();

    expect(screen.getByLabelText("profile.birth_date")).toBeDisabled();
    expect(screen.getByText("profile.birth_date_locked")).toBeInTheDocument();
  });

  it("says the data couldn't be loaded", () => {
    state.data = undefined;
    state.loadError = new Error("boom");

    renderSection();

    expect(screen.getByText("profile.load_error")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "common.save" })).not.toBeInTheDocument();
  });
});
