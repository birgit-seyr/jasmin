// PaymentsCard reads the ChargeSchedule ledger (the source of truth): the next
// payment as its headline, the SEPA mandate it is collected under, the last
// payments made, and on request the whole plan. These tests lock the ledger
// logic: the no-member empty state, that a WAIVED (forgiven) charge is shown
// but excluded from the date total, and the monthly recap.

import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dayjs from "dayjs";
import { MemoryRouter, useLocation } from "react-router";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (k: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : k,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const chargesHook = vi.fn();
vi.mock(
  "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule",
  () => ({
    usePaymentsChargeSchedulesList: (...args: unknown[]) => chargesHook(...args),
  }),
);

const profilesHook = vi.fn();
vi.mock(
  "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles",
  () => ({
    usePaymentsBillingProfilesList: (...args: unknown[]) =>
      profilesHook(...args),
  }),
);

vi.mock("@hooks/index", () => ({
  useCurrency: () => ({
    currencySymbol: "€",
    formatCurrency: (n: number) => `${n.toFixed(2)} €`,
  }),
  useNumberFormat: () => ({ format: (n: number) => n.toFixed(2) }),
  useVariationLabel: () => (label: string) => label.replace("HALF", "HALB"),
  useDateFormat: () => ({
    dateFormat: "DD.MM.YYYY",
    mobileDateFormat: "DD.MM.",
    monthFormat: "MMMM YYYY",
    formatDate: (v: unknown) =>
      v == null || v === ""
        ? null
        : dayjs(v as dayjs.ConfigType).format("DD.MM.YYYY"),
  }),
}));

vi.mock("@shared/auth", () => ({ useMemberSelfService: () => false }));

vi.mock("@features/members/modals/SepaSetupModal", () => ({
  default: ({ open, onClose }: { open: boolean; onClose: () => void }) =>
    open ? (
      <button type="button" onClick={onClose}>
        close-sepa-dialog
      </button>
    ) : null,
}));

import { FailedIcon, PendingIcon, SuccessIcon } from "@shared/icons";
import PaymentsCard from "../PaymentsCard";

function LocationProbe() {
  return <span data-testid="search">{useLocation().search}</span>;
}

function renderCard(props: { memberId: string }, url = "/members/members/m1") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <PaymentsCard {...props} />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function openPlan() {
  await userEvent.setup().click(screen.getByText("members.payment_plan_show"));
}

/** The "next payment" tags inside the opened plan, without the headline's. */
function nextPaymentTags() {
  const plan = document.querySelector<HTMLElement>(".payment-plan");
  return within(plan!).queryAllByText("members.next_payment");
}

/** A charge that was due long ago. */
function charge(status: string) {
  return {
    id: "past",
    due_date: "2000-01-01",
    expected_amount: "30.00",
    subscription_label: "Veggie",
    status,
  };
}

/** Opens the plan with its past dates; the markup of the only date's icon. */
async function pastMark() {
  await openPlan();
  await userEvent.click(screen.getByRole("button", { name: /common.load_more/ }));
  const icons = document.querySelectorAll(
    ".payment-plan .ant-timeline-item-icon svg",
  );
  expect(icons).toHaveLength(1);
  return icons[0]!.outerHTML;
}

beforeEach(() => {
  chargesHook.mockReset();
  chargesHook.mockReturnValue({ data: [], isError: false });
  profilesHook.mockReset();
  profilesHook.mockReturnValue({ data: [], isError: false });
});

describe("PaymentsCard", () => {
  it("shows the empty state for a member without charges", () => {
    renderCard({ memberId: "m1" });
    expect(screen.getByText("members.no_payments")).toBeInTheDocument();
    expect(chargesHook.mock.calls[0]![0]).toEqual({ member: "m1" });
    expect(profilesHook.mock.calls[0]![0]).toEqual({ member: "m1" });
    expect(
      screen.queryByText("members.payment_plan_show"),
    ).not.toBeInTheDocument();
  });

  it("excludes a WAIVED charge from the next payment and the date total, but still shows it", async () => {
    chargesHook.mockReturnValue({
      data: [
        {
          id: "1",
          due_date: "2099-02-01",
          expected_amount: "45.00",
          subscription_label: "HarvestShare HALF",
          status: "PLANNED",
        },
        {
          id: "2",
          due_date: "2099-02-01",
          expected_amount: "5.00",
          subscription_label: "EggShare",
          status: "PLANNED",
        },
        {
          id: "3",
          due_date: "2099-02-01",
          expected_amount: "100.00",
          subscription_label: "Forgiven",
          status: "WAIVED",
        },
      ],
    });
    renderCard({ memberId: "m1" });

    // The headline is the payable total, 50.00 (45 + 5), NOT 150.00.
    expect(screen.getByText("50.00 €")).toBeInTheDocument();
    expect(screen.queryByText(/150\.00/)).not.toBeInTheDocument();

    await openPlan();
    // A size without a name shows in the reader's language.
    expect(screen.getByText("HarvestShare HALB")).toBeInTheDocument();
    // The WAIVED line is rendered (visible) with its status tag …
    expect(screen.getByText("abos.charge_status.WAIVED")).toBeInTheDocument();
    expect(screen.getByText(/100\.00/)).toBeInTheDocument();
    // … and the date total is 50.00 too.
    expect(screen.getByText("members.total")).toBeInTheDocument();
    expect(screen.getAllByText("50.00 €")).toHaveLength(2);
    expect(screen.queryByText(/150\.00/)).not.toBeInTheDocument();
  });

  it("sums a monthly batch labelled by month when every sub is monthly", async () => {
    chargesHook.mockReturnValue({
      data: [
        // Two monthly subs (30-day periods), different due dates, same month.
        {
          id: "a",
          due_date: "2099-01-15",
          period_start: "2099-01-15",
          period_end: "2099-02-14",
          expected_amount: "20.00",
          subscription_label: "Veggie",
          status: "PLANNED",
        },
        {
          id: "b",
          due_date: "2099-01-20",
          period_start: "2099-01-20",
          period_end: "2099-02-19",
          expected_amount: "30.00",
          subscription_label: "Eggs",
          status: "PLANNED",
        },
      ],
    });
    renderCard({ memberId: "m1" });
    await openPlan();

    expect(screen.getByText("members.batch_total")).toBeInTheDocument();
    // Labelled by the MONTH name (dayjs default en in tests), not a date range.
    expect(screen.getByText(/January 2099/)).toBeInTheDocument();
    // 20 + 30 across the month.
    expect(screen.getByText(/50\.00/)).toBeInTheDocument();
    // The headline label, and the "next payment" tag on the batch line only.
    expect(screen.getAllByText("members.next_payment")).toHaveLength(2);
  });

  it("keeps a plain timeline (no batch subtotal) when cycles are mixed", async () => {
    chargesHook.mockReturnValue({
      data: [
        // Weekly (7-day period)…
        {
          id: "w",
          due_date: "2099-01-05",
          period_start: "2099-01-05",
          period_end: "2099-01-11",
          expected_amount: "10.00",
          subscription_label: "Veggie",
          status: "PLANNED",
        },
        // …plus monthly (30-day period) → mixed → no recap.
        {
          id: "m",
          due_date: "2099-01-05",
          period_start: "2099-01-05",
          period_end: "2099-02-04",
          expected_amount: "20.00",
          subscription_label: "Eggs",
          status: "PLANNED",
        },
      ],
    });
    renderCard({ memberId: "m1" });
    await openPlan();

    expect(screen.queryByText("members.batch_total")).not.toBeInTheDocument();
    // The headline label, and the Next tag on the upcoming row.
    expect(screen.getAllByText("members.next_payment")).toHaveLength(2);
  });

  it("shows no batch subtotal for a pure-weekly member (no period dates)", async () => {
    chargesHook.mockReturnValue({
      data: [
        {
          id: "1",
          due_date: "2099-04-06",
          expected_amount: "10.00",
          subscription_label: "Veggie",
          status: "PLANNED",
        },
      ],
    });
    renderCard({ memberId: "m1" });
    await openPlan();
    expect(screen.queryByText("members.batch_total")).not.toBeInTheDocument();
    expect(screen.getAllByText("members.next_payment")).toHaveLength(2);
  });

  it("lists the last two paid dates, newest first", () => {
    chargesHook.mockReturnValue({
      data: ["2000-01-01", "2000-02-01", "2000-03-01"].map((due, i) => ({
        id: `paid-${i}`,
        due_date: due,
        expected_amount: `${i + 1}0.00`,
        subscription_label: "Veggie",
        status: "PAID",
      })),
    });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("members.recently_paid")).toBeInTheDocument();
    const dates = screen
      .getAllByText(/^\d{2}\.\d{2}\.2000$/)
      .map((node) => node.textContent);
    expect(dates).toEqual(["01.03.2000", "01.02.2000"]);
    // Nothing is due any more.
    expect(screen.getByText("members.no_payment_due")).toBeInTheDocument();
  });

  it("shows the mandate's state and masked IBAN when the member has one", () => {
    profilesHook.mockReturnValue({
      data: [
        {
          id: "bp",
          payment_method: "SEPA_DD",
          is_active: true,
          is_sepa_ready: true,
          iban_masked: "DE89 •••• 3000",
        },
      ],
    });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("sepa.status_ready")).toBeInTheDocument();
    expect(screen.getByText("DE89 •••• 3000")).toBeInTheDocument();
    expect(
      screen.queryByText("members.sepa_no_mandate"),
    ).not.toBeInTheDocument();
  });

  it("says there is no mandate yet when the member has no billing profile", () => {
    profilesHook.mockReturnValue({ data: [] });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("members.sepa_no_mandate")).toBeInTheDocument();
    expect(screen.queryByText("sepa.status_ready")).not.toBeInTheDocument();
  });

  it("shows no mandate state for a member paying by bank transfer who never had one", () => {
    profilesHook.mockReturnValue({
      data: [
        {
          id: "bp",
          payment_method: "BANK_TRANSFER",
          is_active: true,
          is_sepa_ready: false,
          iban_masked: "",
          sepa_mandate_reference: null,
        },
      ],
    });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("members.sepa_no_mandate")).toBeInTheDocument();
    expect(screen.queryByText("sepa.status_revoked")).not.toBeInTheDocument();
  });

  it("shows a mandate revoked when its profile switched to bank transfer", () => {
    profilesHook.mockReturnValue({
      data: [
        {
          id: "bp",
          payment_method: "BANK_TRANSFER",
          is_active: true,
          is_sepa_ready: false,
          iban_masked: "DE89 •••• 3000",
          sepa_mandate_reference: "M-0142",
        },
      ],
    });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("sepa.status_revoked")).toBeInTheDocument();
    expect(screen.getByText("DE89 •••• 3000")).toBeInTheDocument();
  });

  it("says neither that no payment is due nor that the mandate is missing while loading", () => {
    chargesHook.mockReturnValue({ data: undefined, isError: false });
    profilesHook.mockReturnValue({ data: undefined, isError: false });
    renderCard({ memberId: "m1" });

    expect(screen.getAllByText("common.loading")).toHaveLength(2);
    expect(screen.queryByText("members.no_payments")).not.toBeInTheDocument();
    expect(screen.queryByText("members.sepa_no_mandate")).not.toBeInTheDocument();
  });

  it("says when the charges couldn't be loaded, still shows the mandate, and tries again", async () => {
    const refetch = vi.fn().mockResolvedValue(undefined);
    chargesHook.mockReturnValue({ data: undefined, isError: true, refetch });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText("members.no_payments")).not.toBeInTheDocument();
    expect(screen.getByText("members.sepa_no_mandate")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("says when the mandate couldn't be loaded, still shows the payments, and tries again", async () => {
    const refetch = vi.fn().mockResolvedValue(undefined);
    profilesHook.mockReturnValue({ data: undefined, isError: true, refetch });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText("members.sepa_no_mandate")).not.toBeInTheDocument();
    expect(screen.getByText("members.no_payments")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("opens the mandate dialog from the link also when nothing could be loaded", () => {
    chargesHook.mockReturnValue({ data: undefined, isError: true });
    profilesHook.mockReturnValue({ data: undefined, isError: true });
    renderCard({ memberId: "m1" }, "/members/members/m1?sepa_mandate=open");

    expect(
      screen.getByRole("button", { name: "close-sepa-dialog" }),
    ).toBeInTheDocument();
  });

  it("opens the mandate dialog when the link asks for it, and drops the parameter on close", async () => {
    renderCard(
      { memberId: "m1" },
      "/members/members/m1?sepa_mandate=open&tab=x",
    );

    await userEvent.click(
      screen.getByRole("button", { name: "close-sepa-dialog" }),
    );

    expect(
      screen.queryByRole("button", { name: "close-sepa-dialog" }),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("search")).toHaveTextContent("?tab=x");
  });

  it("keeps the mandate dialog closed until its button is clicked", async () => {
    renderCard({ memberId: "m1" });
    expect(
      screen.queryByRole("button", { name: "close-sepa-dialog" }),
    ).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: "sepa.setup_action" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "close-sepa-dialog" }),
    );

    expect(
      screen.queryByRole("button", { name: "close-sepa-dialog" }),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("search")).toBeEmptyDOMElement();
  });

  it("skips a date paid ahead of time and one whose charges are all waived", async () => {
    chargesHook.mockReturnValue({
      data: [
        {
          id: "early",
          due_date: "2099-01-01",
          expected_amount: "30.00",
          subscription_label: "Veggie",
          status: "PAID",
        },
        {
          id: "waived",
          due_date: "2099-02-01",
          expected_amount: "30.00",
          subscription_label: "Veggie",
          status: "WAIVED",
        },
        {
          id: "due",
          due_date: "2099-03-01",
          expected_amount: "42.00",
          subscription_label: "Veggie",
          status: "PLANNED",
        },
      ],
    });
    renderCard({ memberId: "m1" });

    expect(screen.getByText("42.00 €")).toBeInTheDocument();
    expect(screen.queryByText("30.00 €")).not.toBeInTheDocument();
    expect(screen.queryByText("0.00 €")).not.toBeInTheDocument();

    // The plan marks the same date as the headline above it.
    await openPlan();
    const [tag, ...others] = nextPaymentTags();
    expect(others).toHaveLength(0);
    expect(tag!.closest("li")).toHaveTextContent("01.03.2099");
  });

  it("marks the first month with something to pay, not one paid ahead of time", async () => {
    chargesHook.mockReturnValue({
      data: [
        {
          id: "early",
          due_date: "2099-01-15",
          period_start: "2099-01-15",
          period_end: "2099-02-14",
          expected_amount: "20.00",
          subscription_label: "Veggie",
          status: "PAID",
        },
        {
          id: "due",
          due_date: "2099-02-15",
          period_start: "2099-02-15",
          period_end: "2099-03-14",
          expected_amount: "20.00",
          subscription_label: "Veggie",
          status: "PLANNED",
        },
      ],
    });
    renderCard({ memberId: "m1" });
    await openPlan();

    const [tag, ...others] = nextPaymentTags();
    expect(others).toHaveLength(0);
    expect(tag!.closest("li")).toHaveTextContent("February 2099");
  });

  it("marks no date as the next payment when nothing is left to pay", async () => {
    chargesHook.mockReturnValue({
      data: [
        { ...charge("PAID"), due_date: "2099-01-01" },
        { ...charge("WAIVED"), id: "waived", due_date: "2099-02-01" },
      ],
    });
    renderCard({ memberId: "m1" });
    await openPlan();

    expect(screen.getByText("01.01.2099")).toBeInTheDocument();
    expect(nextPaymentTags()).toHaveLength(0);
  });

  it.each([
    ["FAILED", <FailedIcon key="failed" />],
    ["PLANNED", <PendingIcon key="pending" />],
    ["PARTIAL", <PendingIcon key="pending" />],
    ["ISSUED", <SuccessIcon key="success" />],
    ["PAID", <SuccessIcon key="success" />],
    ["WAIVED", <SuccessIcon key="success" />],
  ])("marks a past %s charge with the icon of its state", async (status, icon) => {
    chargesHook.mockReturnValue({ data: [charge(status)] });
    renderCard({ memberId: "m1" });

    expect(await pastMark()).toBe(render(icon).container.innerHTML);
  });

  it("marks a past date as failed when one of its charges failed", async () => {
    chargesHook.mockReturnValue({
      data: [charge("PAID"), { ...charge("FAILED"), id: "failed" }],
    });
    renderCard({ memberId: "m1" });

    expect(await pastMark()).toBe(
      render(<FailedIcon />).container.innerHTML,
    );
  });

  it("keeps the check mark on a past date that had nothing to collect", async () => {
    chargesHook.mockReturnValue({
      data: [{ ...charge("PLANNED"), expected_amount: "0.00" }],
    });
    renderCard({ memberId: "m1" });

    expect(await pastMark()).toBe(
      render(<SuccessIcon />).container.innerHTML,
    );
  });
});
