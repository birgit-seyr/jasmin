/**
 * ``CreateBillingRunModal``: the office picks a billing month and a SEPA
 * collection date, and the modal sends the month's first and last day with the
 * collection date through the generated client.
 *
 * Boundary mocked: ``paymentsBillingRunsCreate``, ``notify``, the tenant and
 * date-format hooks, and AntD's ``DatePicker`` (a plain date input that hands
 * the form a dayjs value). The form, its validation and the payload shaping
 * run for real. Only ``Date`` is faked, so the "never in the past" rule of the
 * default collection date sees a fixed today.
 */
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import dayjs, { type Dayjs } from "dayjs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  createRun: vi.fn(),
  notify: { success: vi.fn(), error: vi.fn() },
  collectionDay: 5 as number | null,
  disabledDate: undefined as ((current: Dayjs) => boolean) | undefined,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async (importOriginal) => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "sepa_collection_day_of_month"
        ? state.collectionDay
        : defaultValue,
  });
  return {
    ...(await importOriginal<Record<string, unknown>>()),
    useTenant: () => tenant,
    useDateFormat: () => ({ dateFormat: "DD.MM.YYYY", monthFormat: "MM.YYYY" }),
  };
});

vi.mock(
  "@shared/api/generated/payments-—-billing-runs/payments-—-billing-runs",
  () => ({
    paymentsBillingRunsCreate: (...args: unknown[]) => state.createRun(...args),
  }),
);

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("antd", async (importOriginal) => {
  const actual = await importOriginal<typeof import("antd")>();
  const StubPicker = ({
    value,
    onChange,
    picker,
    disabledDate,
  }: {
    value?: Dayjs | null;
    onChange?: (d: Dayjs | null) => void;
    picker?: string;
    disabledDate?: (current: Dayjs) => boolean;
  }) => {
    if (picker !== "month") state.disabledDate = disabledDate;
    return (
      <input
        data-testid={picker === "month" ? "period-month" : "collection-date"}
        value={value ? value.format("YYYY-MM-DD") : ""}
        onChange={(e) =>
          onChange?.(e.target.value ? dayjs(e.target.value) : null)
        }
      />
    );
  };
  return { ...actual, DatePicker: StubPicker };
});

import { CreateBillingRunModal } from "../CreateBillingRunModal";

function renderModal(initialMonth: Dayjs | null = null) {
  const onClose = vi.fn();
  const onCreated = vi.fn();
  render(
    <CreateBillingRunModal
      open
      initialMonth={initialMonth}
      onClose={onClose}
      onCreated={onCreated}
    />,
  );
  return { onClose, onCreated };
}

function pick(testId: string, value: string) {
  fireEvent.change(screen.getByTestId(testId), { target: { value } });
}

async function clickCreate() {
  await userEvent.click(screen.getByRole("button", { name: "common.create" }));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 2, 10, 12, 0));
  state.createRun.mockReset().mockResolvedValue({ id: "run-1" });
  state.notify.success.mockReset();
  state.notify.error.mockReset();
  state.collectionDay = 5;
  state.disabledDate = undefined;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("CreateBillingRunModal", () => {
  it("sends the whole month and the collection date, then closes and refreshes", async () => {
    const { onClose, onCreated } = renderModal();

    pick("period-month", "2026-04-01");
    await clickCreate();

    await waitFor(() => expect(state.createRun).toHaveBeenCalledOnce());
    expect(state.createRun).toHaveBeenCalledWith({
      period_start: "2026-04-01",
      period_end: "2026-04-30",
      collection_date: "2026-04-05",
    });
    expect(state.notify.success).toHaveBeenCalledWith("abos.debits_run_created");
    expect(onClose).toHaveBeenCalledOnce();
    expect(onCreated).toHaveBeenCalledOnce();
    expect(state.notify.error).not.toHaveBeenCalled();
  });

  it("starts with the given month and the tenant's collection day of it", () => {
    renderModal(dayjs("2026-05-01"));

    expect(screen.getByTestId("period-month")).toHaveValue("2026-05-01");
    expect(screen.getByTestId("collection-date")).toHaveValue("2026-05-05");
  });

  it("moves a collection day already past this month to today", () => {
    renderModal(dayjs("2026-03-01"));

    expect(screen.getByTestId("collection-date")).toHaveValue("2026-03-10");
  });

  it("falls back to the 5th when the tenant has no collection day set", () => {
    state.collectionDay = null;
    renderModal();

    pick("period-month", "2026-06-01");

    expect(screen.getByTestId("collection-date")).toHaveValue("2026-06-05");
  });

  it("sends the collection date the office changed it to", async () => {
    renderModal(dayjs("2026-04-01"));

    pick("collection-date", "2026-04-15");
    await clickCreate();

    await waitFor(() => expect(state.createRun).toHaveBeenCalledOnce());
    expect(state.createRun).toHaveBeenCalledWith({
      period_start: "2026-04-01",
      period_end: "2026-04-30",
      collection_date: "2026-04-15",
    });
  });

  it("refuses to create a run without a billing month", async () => {
    const { onClose } = renderModal();

    await clickCreate();

    await waitFor(() =>
      expect(document.querySelector(".ant-form-item-explain-error")).not.toBeNull(),
    );
    expect(state.createRun).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("refuses to create a run whose collection date was cleared", async () => {
    renderModal(dayjs("2026-04-01"));

    pick("collection-date", "");
    await clickCreate();

    await waitFor(() =>
      expect(document.querySelector(".ant-form-item-explain-error")).not.toBeNull(),
    );
    expect(state.createRun).not.toHaveBeenCalled();
  });

  it("offers no collection date before today", () => {
    renderModal();

    expect(state.disabledDate?.(dayjs("2026-03-09"))).toBe(true);
    expect(state.disabledDate?.(dayjs("2026-03-10"))).toBe(false);
    expect(state.disabledDate?.(dayjs("2026-04-05"))).toBe(false);
  });

  it("offers no collection date before the billing month", () => {
    renderModal(dayjs("2026-05-01"));

    expect(state.disabledDate?.(dayjs("2026-04-30"))).toBe(true);
    expect(state.disabledDate?.(dayjs("2026-05-01"))).toBe(false);

    pick("period-month", "2026-04-15");

    expect(state.disabledDate?.(dayjs("2026-03-31"))).toBe(true);
    expect(state.disabledDate?.(dayjs("2026-04-01"))).toBe(false);
  });

  it("shows the server's reason and stays open when the run is refused", async () => {
    state.createRun.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        status: 400,
        data: { message: "A run for this month already exists." },
      },
    });
    const { onClose, onCreated } = renderModal(dayjs("2026-04-01"));

    await clickCreate();

    await waitFor(() =>
      expect(state.notify.error).toHaveBeenCalledWith(
        "A run for this month already exists.",
      ),
    );
    expect(state.notify.success).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("shows its own message when the server gives no reason", async () => {
    state.createRun.mockRejectedValueOnce({
      isAxiosError: true,
      message: "Network Error",
    });
    renderModal(dayjs("2026-04-01"));

    await clickCreate();

    await waitFor(() =>
      expect(state.notify.error).toHaveBeenCalledWith(
        "abos.debits_run_create_error",
      ),
    );
  });
});
