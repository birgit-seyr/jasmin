/**
 * The weekly plan's copy tools: after a copy, the toast names the employees it
 * planned again after their absence, and a warning those no row was left for.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WeeklyPlanCopyResult } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { employees?: string }) =>
      options?.employees ? `${key}: ${options.employees}` : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { copied, notifyMock } = vi.hoisted(() => ({
  copied: { result: undefined as unknown },
  notifyMock: {
    success: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: notifyMock,
}));

vi.mock("@shared/api/generated/staff/staff", async (importOriginal) => ({
  ...(await importOriginal<
    typeof import("@shared/api/generated/staff/staff")
  >()),
  useStaffWeeklyPlanCopyCreate: (options: {
    mutation: { onSuccess: (result: unknown) => void };
  }) => ({
    mutate: () => options.mutation.onSuccess(copied.result),
    isPending: false,
  }),
}));

import WeeklyPlanCopyTools from "../WeeklyPlanCopyTools";

const MONDAY = 0;
const TUESDAY = 1;
const SATURDAY = 5;

/** A copied week; `harvestDays` is who its first harvest row holds per day. */
function copyResult(
  restoration: Pick<WeeklyPlanCopyResult, "restored" | "not_restored">,
  harvestDays: Record<number, string> = { [MONDAY]: "emp-anna" },
): WeeklyPlanCopyResult {
  return {
    year: 2026,
    week: 41,
    revision: "copied",
    categories: [
      {
        id: "cat-harvest",
        name: "Harvest",
        max_lines: 2,
        rows: [{ row_index: 0, days: harvestDays }],
      },
      { id: "cat-packing", name: "Packing", max_lines: 1, rows: [] },
    ],
    employees: [
      { id: "emp-anna", short_name_for_weekly_plan: "Anna" },
      { id: "emp-ben", short_name_for_weekly_plan: "Ben" },
    ].map((employee) => ({
      ...employee,
      first_name: null,
      last_name: null,
      is_active: true,
      hours_per_week: null,
      absent_days: [],
    })),
    ...restoration,
  };
}

const onCopied = vi.fn();

async function copy() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WeeklyPlanCopyTools year={2026} week={41} onCopied={onCopied} />
    </QueryClientProvider>,
  );
  await userEvent.click(
    screen.getByRole("button", { name: "staff.copy_into_this_week" }),
  );
}

beforeEach(() => {
  notifyMock.success.mockReset();
  notifyMock.warning.mockReset();
  notifyMock.info.mockReset();
  onCopied.mockReset();
});

describe("WeeklyPlanCopyTools", () => {
  it("names each employee planned again with their days", async () => {
    copied.result = copyResult({
      restored: [
        { employee_id: "emp-anna", day: MONDAY, category_id: "cat-harvest", row_index: 0 },
        { employee_id: "emp-anna", day: TUESDAY, category_id: "cat-harvest", row_index: 1 },
        { employee_id: "emp-ben", day: TUESDAY, category_id: "cat-packing", row_index: 0 },
      ],
      not_restored: [],
    });

    await copy();

    expect(notifyMock.success).toHaveBeenCalledWith(
      "staff.weekly_plan_copied_with_restored: Anna (commissioning.weekdays.0, " +
        "commissioning.weekdays.1), Ben (commissioning.weekdays.1)",
    );
    expect(notifyMock.warning).not.toHaveBeenCalled();
  });

  it("warns about the cells no row was left for, with their category", async () => {
    copied.result = copyResult({
      restored: [],
      not_restored: [
        { employee_id: "emp-ben", day: TUESDAY, category_id: "cat-packing" },
      ],
    });

    await copy();

    expect(notifyMock.success).toHaveBeenCalledWith(
      "staff.weekly_plan_copied_success",
    );
    expect(notifyMock.warning).toHaveBeenCalledWith(
      "staff.weekly_plan_copy_not_restored: Ben (commissioning.weekdays.1 Packing)",
    );
    expect(onCopied).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["without anyone", {}],
    ["planned on the Saturday alone", { [SATURDAY]: "emp-anna" }],
  ])("says the source week is empty for one %s", async (_case, harvestDays) => {
    copied.result = copyResult({ restored: [], not_restored: [] }, harvestDays);

    await copy();

    expect(notifyMock.info).toHaveBeenCalledWith("staff.copy_source_empty");
    expect(notifyMock.success).not.toHaveBeenCalled();
    expect(onCopied).not.toHaveBeenCalled();
  });
});
