/**
 * "My data" for a reseller customer: the encrypted IBAN is sent only when the
 * customer opened its edit, so saving the contact details never clears a
 * stored IBAN the customer can't see.
 *
 * The step-up password prompt lives in the API client's interceptor: a
 * cancelled prompt hands the save the original 403
 * ``auth.step_up_required``. The generated hooks are mocked here, and the
 * update hook runs the section's own ``onSuccess`` / ``onError``.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

interface UpdateOptions {
  mutation: { onSuccess: () => void; onError: (error: unknown) => void };
}

const state = vi.hoisted(() => ({
  data: undefined as unknown,
  loadError: null as unknown,
  refetch: vi.fn(),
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

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMyCustomerDataRetrieve: () => ({
    data: state.data,
    isLoading: false,
    error: state.loadError,
    refetch: state.refetch,
  }),
  useCommissioningMyCustomerDataPartialUpdate: (options: UpdateOptions) => ({
    mutate: (variables: unknown) => {
      state.update(variables);
      if (state.updateError) options.mutation.onError(state.updateError);
      else options.mutation.onSuccess();
    },
    isPending: false,
  }),
}));

import CustomerSection from "../CustomerSection";

const customerData = {
  customer_number: 77,
  company_name: "Hofladen GmbH",
  first_name: "Bea",
  last_name: "Bauer",
  address: "Marktplatz 3",
  zip_code: "54321",
  city: "Stadt",
  country: "DE",
  email: "laden@example.com",
  email_2: "",
  email_3: "",
  order_email: "",
  phone: "",
  phone_2: "",
  phone_3: "",
  uid: "",
  iban_stored: true,
};

function renderSection() {
  const onSaved = vi.fn();
  render(<CustomerSection onSaved={onSaved} />);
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
  state.data = { ...customerData };
  state.loadError = null;
  state.refetch.mockReset();
  state.update.mockReset();
  state.updateError = null;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("CustomerSection", () => {
  it("saves the contact details without touching the stored IBAN", async () => {
    const { onSaved } = renderSection();

    await userEvent.type(screen.getByLabelText("profile.phone"), "0123 456");
    await save();

    expect(sentData()).toMatchObject({
      company_name: "Hofladen GmbH",
      phone: "0123 456",
    });
    expect(sentData()).not.toHaveProperty("iban");
    expect(state.notify.success).toHaveBeenCalledWith("profile.saved");
    expect(onSaved).toHaveBeenCalledOnce();
    expect(screen.getByText("77")).toBeInTheDocument();
  });

  it("sends a new IBAN once the customer opened its edit, then closes the edit", async () => {
    const { onSaved } = renderSection();

    await userEvent.click(screen.getByRole("button", { name: "profile.change_value" }));
    await userEvent.type(screen.getByLabelText("IBAN"), "DE89370400440532013000");
    await save();

    expect(sentData()).toMatchObject({ iban: "DE89370400440532013000" });
    expect(onSaved).toHaveBeenCalledOnce();
    expect(screen.queryByLabelText("IBAN")).not.toBeInTheDocument();
  });

  it("drops a typed IBAN when the customer cancels its edit", async () => {
    renderSection();

    await userEvent.click(screen.getByRole("button", { name: "profile.change_value" }));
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

    await userEvent.click(screen.getByRole("button", { name: "profile.change_value" }));
    await userEvent.type(screen.getByLabelText("IBAN"), "DE89370400440532013000");
    await save();

    expect(state.notify.error).toHaveBeenCalledOnce();
    expect(state.notify.error.mock.calls[0]![0]).toEqual(expect.any(String));
    expect(onSaved).not.toHaveBeenCalled();
    expect(screen.getByLabelText("IBAN")).toHaveValue("DE89370400440532013000");
  });

  it("refuses to save a malformed email address", async () => {
    renderSection();

    const email = screen.getByLabelText("profile.email");
    await userEvent.clear(email);
    await userEvent.type(email, "not-an-address");
    await save();

    await waitFor(() =>
      expect(document.querySelector(".ant-form-item-explain-error")).not.toBeNull(),
    );
    expect(state.update).not.toHaveBeenCalled();
  });

  it("offers to set an IBAN that isn't stored yet", () => {
    state.data = { ...customerData, iban_stored: false };

    renderSection();

    expect(screen.getByText("profile.not_stored")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "profile.set_value" })).toBeInTheDocument();
  });

  it("locks the name and address once the customer is in use", async () => {
    state.data = { ...customerData, name_and_address_locked: true };

    renderSection();

    for (const label of [
      "profile.company_name",
      "profile.first_name",
      "profile.last_name",
      "profile.address",
      "profile.zip_code",
      "profile.city",
    ]) {
      expect(screen.getByLabelText(label)).toBeDisabled();
    }
    expect(screen.getByLabelText("profile.country")).toBeEnabled();
    expect(screen.getByText("profile.name_and_address_locked")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("profile.phone"), "0123 456");
    await save();

    expect(sentData()).toMatchObject({ company_name: "Hofladen GmbH", phone: "0123 456" });
  });

  it("leaves the name and address open while nothing uses the customer", () => {
    state.data = { ...customerData, name_and_address_locked: false };

    renderSection();

    expect(screen.getByLabelText("profile.company_name")).toBeEnabled();
    expect(
      screen.queryByText("profile.name_and_address_locked"),
    ).not.toBeInTheDocument();
  });

  it("says the data couldn't be loaded, and loads again on request", async () => {
    state.data = undefined;
    state.loadError = new Error("boom");

    renderSection();

    expect(screen.getByText("profile.load_error")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("keeps the form and its data when a refetch fails", () => {
    state.loadError = new Error("boom");

    renderSection();

    expect(screen.getByLabelText("profile.company_name")).toHaveValue("Hofladen GmbH");
    expect(screen.queryByText("profile.load_error")).not.toBeInTheDocument();
  });
});
