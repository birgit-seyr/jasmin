// Configuration > Payments: the members' billing, due day, SEPA Direct Debit
// and payment cycles where the farm runs subscriptions; where it imports its
// weekly share amounts, only the bank account its resellers' invoices print.
// The bank details are columns of the tenant and go there, each one once it is
// left; everything else goes to the settings. Only the generated client and the
// parts that don't take part in saving are stand-ins.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

const store = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
  tenantRow: {} as Record<string, unknown>,
  refreshTenant: vi.fn<() => Promise<void>>(),
  patchTenant: vi.fn<(id: string, data: unknown) => Promise<unknown>>(),
  saveSettings: vi.fn<(data: unknown) => Promise<unknown>>(),
  notifyError: vi.fn(),
  notifySuccess: vi.fn(),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenant: store.tenantRow,
    getSetting: (key: string, defaultValue?: unknown) =>
      key in store.settings ? store.settings[key] : defaultValue,
    refreshTenant: store.refreshTenant,
  });
  return { useTenant: () => tenant };
});

vi.mock("@hooks/index", async () => {
  const { useTenant } = await import("@hooks/configuration/useTenant");
  const { useAutoSavedSettings } = await import(
    "@hooks/configuration/useAutoSavedSettings"
  );
  return { useTenant, useAutoSavedSettings };
});

vi.mock("@shared/api/generated/tenants/tenants", async () => {
  const { useMutation } = await import("@tanstack/react-query");
  return {
    tenantsSettingsList: () =>
      Promise.resolve([{ id: "settings-1", sepa_collection_day_of_month: 5 }]),
    tenantsSettingsUpdateCurrentSettingsUpdate: store.saveSettings,
    useTenantsSettingsLockedSettingsRetrieve: () => ({ data: undefined }),
    useTenantsTenantsPartialUpdate: ({ mutation }: { mutation: object }) =>
      useMutation({
        ...mutation,
        mutationFn: ({ id, data }: { id: string; data: unknown }) =>
          store.patchTenant(id, data),
      }),
  };
});

vi.mock("@shared/utils", () => ({
  notify: { error: store.notifyError, success: store.notifySuccess },
}));

vi.mock("@shared/ui", async () => ({
  ClickableTag: (
    await vi.importActual<typeof import("@shared/ui/ClickableTag")>(
      "@shared/ui/ClickableTag",
    )
  ).default,
  PageHeader: () => null,
  LoadingState: () => null,
  AutoSaveIndicator: () => null,
}));

vi.mock("@shared/modals/RichTextEditorModal", () => ({ default: () => null }));

vi.mock("@features/configuration/components/PaymentCyclesCard", () => ({
  default: () => <div data-testid="payment-cycles" />,
}));

import ConfigurationPayments from "../ConfigurationPayments";

const IBAN = "tenant.organization.iban";
const CREDITOR_ID = "tenant.organization.sepa_creditor_id";
const CREDITOR_NAME = "tenant.organization.sepa_creditor_name";
const BIC = "tenant.organization.sepa_creditor_bic";
const REMITTANCE = "tenant.organization.sepa_remittance_template";
const COLLECTION_DAY = "settings.payments.sepa_collection_day";
const FAILED = "common.error_saving";

const VALID_IBAN = "DE89370400440532013000";

/** The page with its settings loaded. */
async function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ConfigurationPayments />
    </QueryClientProvider>,
  );
  await screen.findByText(IBAN);
}

/** The text field under a label, which is plain text above it. */
const field = (label: string) =>
  within(
    screen.getByText(label).closest<HTMLElement>(".settings-item")!,
  ).getByRole("textbox");

beforeEach(() => {
  for (const key of Object.keys(store.settings)) delete store.settings[key];
  for (const key of Object.keys(store.tenantRow)) delete store.tenantRow[key];
  store.tenantRow.id = "tenant-1";
  store.refreshTenant.mockReset().mockResolvedValue(undefined);
  store.patchTenant.mockReset().mockResolvedValue({});
  store.saveSettings.mockReset().mockResolvedValue({});
  store.notifyError.mockReset();
  store.notifySuccess.mockReset();
});

describe("ConfigurationPayments", () => {
  it("sets up the members' billing and SEPA Direct Debit where the farm runs subscriptions", async () => {
    await renderPage();

    for (const text of [
      "settings.payments.strategy.title",
      "settings.payments.due.title",
      "tenant.sepa.title",
      CREDITOR_ID,
      CREDITOR_NAME,
      BIC,
      REMITTANCE,
      COLLECTION_DAY,
    ]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByTestId("payment-cycles")).toBeInTheDocument();
  });

  it("keeps only the bank account the resellers' invoices print where the share amounts are imported", async () => {
    store.settings.uploads_weekly_share_amount = true;
    await renderPage();

    expect(screen.getByText("tenant.bank_account.title")).toBeInTheDocument();
    expect(screen.getAllByRole("textbox")).toEqual([field(IBAN), field(BIC)]);
    expect(
      screen.queryByText("settings.payments.strategy.title"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("tenant.sepa.title")).not.toBeInTheDocument();
    expect(screen.queryByTestId("payment-cycles")).not.toBeInTheDocument();
  });
});

describe("ConfigurationPayments bank details", () => {
  it.each([false, true])(
    "shows the IBAN and BIC stored on the tenant (share amounts imported: %s)",
    async (imported) => {
      store.settings.uploads_weekly_share_amount = imported;
      store.tenantRow.iban = VALID_IBAN;
      store.tenantRow.sepa_creditor_bic = "COBADEFFXXX";
      await renderPage();

      expect(field(IBAN)).toHaveValue(VALID_IBAN);
      expect(field(BIC)).toHaveValue("COBADEFFXXX");
    },
  );

  it("saves an IBAN on the tenant, alone and only once the field is left", async () => {
    const user = userEvent.setup();
    await renderPage();

    await user.type(field(IBAN), "de89 3704 0044 0532 0130 00");
    expect(store.patchTenant).not.toHaveBeenCalled();
    await user.tab();

    await waitFor(() => expect(store.refreshTenant).toHaveBeenCalledTimes(1));
    expect(store.patchTenant).toHaveBeenCalledExactlyOnceWith("tenant-1", {
      iban: VALID_IBAN,
    });
    expect(store.notifySuccess).toHaveBeenCalledWith(
      "common.saved_successfully",
    );
    expect(store.saveSettings).not.toHaveBeenCalled();
  });

  it("sends nothing for the stored IBAN typed again with spaces", async () => {
    store.tenantRow.iban = VALID_IBAN;
    const user = userEvent.setup();
    await renderPage();

    await user.clear(field(IBAN));
    await user.type(field(IBAN), "de89 3704 0044 0532 0130 00");
    await user.tab();

    expect(store.patchTenant).not.toHaveBeenCalled();
  });

  it("keeps an invalid IBAN to itself without holding up the other fields", async () => {
    const user = userEvent.setup();
    await renderPage();

    await user.type(field(IBAN), "DE00 1234");
    await user.tab();
    expect(screen.getByText("validation.iban_invalid")).toBeInTheDocument();

    await user.type(field(CREDITOR_NAME), "Test Farm");
    await user.tab();

    await waitFor(() => expect(store.patchTenant).toHaveBeenCalled());
    expect(store.patchTenant.mock.calls).toEqual([
      ["tenant-1", { sepa_creditor_name: "Test Farm" }],
    ]);
  });

  it("keeps the text of a refused save, says so, and sends it again when the field is left again", async () => {
    store.patchTenant.mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 403, data: { message: "Password needed." } },
    });
    const user = userEvent.setup();
    await renderPage();

    await user.type(field(CREDITOR_NAME), "Test Farm");
    await user.tab();

    expect(await screen.findByText(FAILED)).toBeInTheDocument();
    expect(field(CREDITOR_NAME)).toHaveValue("Test Farm");
    expect(store.notifyError).toHaveBeenCalledWith("Password needed.");
    expect(store.notifySuccess).not.toHaveBeenCalled();

    await user.click(field(CREDITOR_NAME));
    await user.tab();

    await waitFor(() => expect(store.notifySuccess).toHaveBeenCalledTimes(1));
    expect(store.patchTenant.mock.calls).toEqual([
      ["tenant-1", { sepa_creditor_name: "Test Farm" }],
      ["tenant-1", { sepa_creditor_name: "Test Farm" }],
    ]);
    expect(screen.queryByText(FAILED)).not.toBeInTheDocument();
  });

  it("saves the remittance text with its placeholders once the whole field is left", async () => {
    const user = userEvent.setup();
    await renderPage();

    await user.type(field(REMITTANCE), "Share ");
    await user.click(screen.getByRole("button", { name: "{month}" }));
    expect(store.patchTenant).not.toHaveBeenCalled();
    await user.click(document.body);

    await waitFor(() =>
      expect(store.patchTenant).toHaveBeenCalledExactlyOnceWith("tenant-1", {
        sepa_remittance_template: "Share {month}",
      }),
    );
  });

  it("saves a placeholder at once where the browser doesn't focus what is clicked", async () => {
    await renderPage();

    // A bare click event moves no focus, as in Safari.
    fireEvent.click(screen.getByRole("button", { name: "{month}" }));

    await waitFor(() =>
      expect(store.patchTenant).toHaveBeenCalledExactlyOnceWith("tenant-1", {
        sepa_remittance_template: "{month}",
      }),
    );
  });

  it("saves the collection day with the settings, not on the tenant", async () => {
    await renderPage();

    fireEvent.change(screen.getByRole("spinbutton", { name: COLLECTION_DAY }), {
      target: { value: "7" },
    });

    await waitFor(
      () =>
        expect(store.saveSettings).toHaveBeenCalledExactlyOnceWith({
          settings: { sepa_collection_day_of_month: 7 },
        }),
      { timeout: 3000 },
    );
    expect(store.patchTenant).not.toHaveBeenCalled();
  });
});
