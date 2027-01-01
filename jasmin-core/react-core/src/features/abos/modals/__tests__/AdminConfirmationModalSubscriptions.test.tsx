/**
 * What ``AdminConfirmationModalSubscriptions`` tells the office before it
 * confirms: in onboarding mode, that a not-yet-confirmed member is admitted
 * with today's date; which email goes out; and the deliveries of the term.
 *
 * Boundary mocked: react-i18next, the date / time / currency / tenant hooks,
 * the paper-received toggle and the generated billing profile API. The real
 * AntD Modal and the shared confirmation toolkit render.
 */
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const tenantState = vi.hoisted(() => ({ onboardingMode: false }));

vi.mock("@hooks/index", () => ({
  useTenant: () => ({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "onboarding_mode" ? tenantState.onboardingMode : defaultValue,
  }),
  useVariationLabel: () => (label: unknown) => String(label ?? ""),
  // The rejected-status banner reads the time format from the barrel.
  useTimeFormat: () => ({
    formatDateTime: (value: unknown) => String(value ?? ""),
  }),
}));
vi.mock("@hooks/configuration/useDateFormat", () => ({
  useDateFormat: () => ({
    dateFormat: "DD.MM.YYYY",
    formatDate: (value: unknown) => (value ? String(value) : null),
    formatDateWithFallback: (value: unknown, fallback = "-") =>
      value ? String(value) : fallback,
  }),
}));
vi.mock("@hooks/configuration/useTimeFormat", () => ({
  useTimeFormat: () => ({
    formatDateTime: (value: unknown) => String(value ?? ""),
  }),
}));
vi.mock("@hooks/configuration/useCurrency", () => ({
  useCurrency: () => ({ formatCurrency: (value: unknown) => String(value) }),
}));
vi.mock("@hooks/usePaperReceivedToggle", () => ({
  usePaperReceivedToggle: () => ({
    paperReceived: false,
    handlePaperToggle: () => {},
  }),
}));
const billing = vi.hoisted(() => ({
  query: { data: [], isError: false } as { data: unknown; isError: boolean },
}));
vi.mock(
  "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles",
  () => ({
    getPaymentsBillingProfilesListQueryKey: () => ["billing_profiles"],
    usePaymentsBillingProfilesList: () => billing.query,
    usePaymentsBillingProfilesPartialUpdate: () => ({
      mutateAsync: () => Promise.resolve(),
      isPending: false,
    }),
  }),
);

import { AdminConfirmationModalSubscriptions } from "../AdminConfirmationModalSubscriptions";
import type { SubscriptionRecord } from "@features/abos/pages/types";

const HINT = "onboarding.mode.subscription_confirm_hint";

function pendingSubscription(overrides: Partial<SubscriptionRecord> = {}): SubscriptionRecord {
  return {
    key: "abo-1",
    id: "abo-1",
    member: "member-1",
    member_first_name: "Ada",
    member_last_name: "Lovelace",
    admin_confirmed: false,
    admin_rejected_at: null,
    is_trial: false,
    valid_from: "2026-06-01",
    valid_until: "2027-05-30",
    price_per_delivery: "10.00",
    ...overrides,
  } as SubscriptionRecord;
}

function renderModal(abo: SubscriptionRecord) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AdminConfirmationModalSubscriptions
        open
        onClose={vi.fn()}
        subscription={abo}
        onConfirm={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  tenantState.onboardingMode = false;
  billing.query = { data: [], isError: false };
});

describe("AdminConfirmationModalSubscriptions onboarding hint", () => {
  it("is not shown while onboarding mode is off", () => {
    renderModal(pendingSubscription());

    expect(screen.getByText("members.confirm_abo")).toBeInTheDocument();
    expect(screen.queryByText(HINT)).not.toBeInTheDocument();
  });

  it("is shown for a pending subscription while onboarding mode is on", () => {
    tenantState.onboardingMode = true;
    renderModal(pendingSubscription());

    expect(screen.getByText(HINT)).toBeInTheDocument();
  });

  it("is not shown for a confirmed subscription", () => {
    tenantState.onboardingMode = true;
    renderModal(pendingSubscription({ admin_confirmed: true }));

    expect(screen.queryByText(HINT)).not.toBeInTheDocument();
  });

  it("is not shown for a rejected subscription", () => {
    tenantState.onboardingMode = true;
    renderModal(pendingSubscription({ admin_rejected_at: "2026-07-01T09:00:00Z" }));

    expect(screen.queryByText(HINT)).not.toBeInTheDocument();
  });
});

describe("AdminConfirmationModalSubscriptions email note", () => {
  const trial = { is_trial: true, email: "ada@example.org" };

  it.each([
    ["a trial subscription", trial, false, "members.confirm_abo_trial_email"],
    ["a regular one", { ...trial, is_trial: false }, false, "members.confirm_abo_no_email"],
    ["a member without an address", { ...trial, email: "" }, false, "members.confirm_abo_no_email"],
    ["onboarding mode", trial, true, "members.confirm_abo_no_email"],
  ])("says which email goes out: %s", (_case, overrides, onboardingMode, note) => {
    tenantState.onboardingMode = onboardingMode;
    renderModal(pendingSubscription(overrides));

    expect(screen.getByText(/confirm_abo_intro/)).toHaveTextContent(
      `members.confirm_abo_intro ${note}`,
    );
  });
});

describe("AdminConfirmationModalSubscriptions mandate", () => {
  const TEXTS = [
    "common.loading",
    "table.load_failed_title",
    "sepa.mandate_missing",
    "sepa.mandate_active",
  ];

  it.each([
    ["is loading", { data: undefined, isError: false }, "common.loading"],
    ["couldn't be loaded", { data: undefined, isError: true }, "table.load_failed_title"],
    ["is known to be missing", { data: [], isError: false }, "sepa.mandate_missing"],
    [
      "is there",
      { data: [{ id: "bp", is_sepa_ready: true }], isError: false },
      "sepa.mandate_active",
    ],
  ])("says that it %s, and nothing else", (_case, query, text) => {
    billing.query = query;
    renderModal(pendingSubscription());

    for (const other of TEXTS) {
      expect(screen.queryAllByText(other)).toHaveLength(other === text ? 1 : 0);
    }
  });
});

describe("AdminConfirmationModalSubscriptions delivery count", () => {
  it("shows the deliveries a draft would bring", () => {
    renderModal(
      pendingSubscription({ deliveries_count: 0, expected_deliveries_count: 26 }),
    );

    expect(screen.getByText("26x")).toBeInTheDocument();
  });

  it("shows the deliveries a confirmed subscription has", () => {
    renderModal(
      pendingSubscription({
        admin_confirmed: true,
        deliveries_count: 24,
        expected_deliveries_count: 26,
      }),
    );

    expect(screen.getByText("24x")).toBeInTheDocument();
  });
});
