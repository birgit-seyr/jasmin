/**
 * The weekly plan while a save still runs or after the server refused one: what
 * the week holds when the office leaves it, comes back or edits on. And what it
 * offers when the week itself couldn't be loaded.
 */
import { screen, waitFor } from "@testing-library/react";
import { message } from "antd";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  StaffWeeklyPlanGridRetrieveParams,
  WeeklyPlanGrid,
  WeeklyPlanReplaceRequest,
} from "@shared/api/generated/models";
import { flushMicrotasks } from "@/test/profileRenders";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "user-1", roles: ["office"] } }),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

const staffApi = vi.hoisted(() => ({
  fetchGrid: vi.fn(),
  replaceWeek: vi.fn(),
  copyWeek: vi.fn(),
}));

vi.mock("@shared/api/generated/staff/staff", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@shared/api/generated/staff/staff")>();
  const { staffClientHooks } = await import("./weeklyStaffPlan.staffClient");
  return {
    ...actual,
    ...staffClientHooks(actual.getStaffWeeklyPlanGridRetrieveQueryKey, staffApi),
  };
});

import {
  ANNA,
  BEN,
  cellButton,
  FRIDAY,
  HARVEST,
  MONDAY,
  noToast,
  paletteChip,
  PLANNED,
  renderPlan,
  weekGrid,
} from "./weeklyStaffPlan.helpers";

beforeEach(() => {
  // A Monday in ISO week 41 of 2026; the page opens on "now".
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 5, 12));
  staffApi.replaceWeek.mockReset();
  staffApi.fetchGrid
    .mockReset()
    .mockImplementation(async (params: StaffWeeklyPlanGridRetrieveParams) =>
      weekGrid({ ...params, assignments: PLANNED }),
    );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("WeeklyStaffPlan saving", () => {
  it("keeps an edit when the office comes back to the week before its save has landed", async () => {
    const confirms: (() => void)[] = [];
    staffApi.replaceWeek.mockImplementation(
      (data: WeeklyPlanReplaceRequest) =>
        new Promise<WeeklyPlanGrid>((resolve) => {
          confirms.push(() => resolve(weekGrid({ ...data })));
        }),
    );
    const { user } = renderPlan({ gcTime: 60_000 });
    await screen.findByText("Harvest", { selector: "th" });

    await user.click(paletteChip("Ben"));
    await user.click(cellButton("Harvest", 2, MONDAY));
    await waitFor(() => expect(confirms).toHaveLength(1));
    await user.click(screen.getByRole("button", { name: "common.next" }));
    await user.click(screen.getByRole("button", { name: "common.previous" }));
    expect(cellButton("Harvest", 2, MONDAY)).toHaveTextContent("Ben");

    await user.click(paletteChip("Anna"));
    await user.click(cellButton("Packing", 1, FRIDAY));
    confirms[0]!();
    await waitFor(() => expect(staffApi.replaceWeek).toHaveBeenCalledTimes(2));

    const saved = staffApi.replaceWeek.mock.calls[1]![0] as WeeklyPlanReplaceRequest;
    expect(saved.assignments).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          category_id: HARVEST.id,
          row_index: 1,
          day: MONDAY,
          employee_id: BEN.id,
        }),
        expect.objectContaining({ employee_id: ANNA.id, day: FRIDAY }),
      ]),
    );
  });

  it("names the state of the week each save builds on, a queued one the state the save before it left", async () => {
    const confirms: (() => void)[] = [];
    staffApi.replaceWeek.mockImplementation(
      (data: WeeklyPlanReplaceRequest) =>
        new Promise<WeeklyPlanGrid>((resolve) => {
          confirms.push(() => resolve(weekGrid({ ...data })));
        }),
    );
    const { user } = renderPlan({ gcTime: 60_000 });
    await screen.findByText("Harvest", { selector: "th" });

    await user.click(paletteChip("Ben"));
    await user.click(cellButton("Harvest", 2, MONDAY));
    await waitFor(() => expect(confirms).toHaveLength(1));
    await user.click(paletteChip("Anna"));
    await user.click(cellButton("Packing", 1, FRIDAY));
    confirms[0]!();
    await waitFor(() => expect(staffApi.replaceWeek).toHaveBeenCalledTimes(2));

    const [first, second] = staffApi.replaceWeek.mock.calls.map(
      (call) => call[0] as WeeklyPlanReplaceRequest,
    );
    expect(first!.base_revision).toBe(weekGrid({ assignments: PLANNED }).revision);
    expect(second!.base_revision).toBe(
      weekGrid({ assignments: first!.assignments }).revision,
    );
    expect(second!.base_revision).not.toBe(first!.base_revision);
  });

  it("takes a refused edit back though the week can't be read again", async () => {
    vi.spyOn(message, "error").mockImplementation(noToast);
    const { user } = renderPlan({ gcTime: 60_000 });
    await screen.findByText("Harvest", { selector: "th" });
    staffApi.replaceWeek.mockRejectedValue(new Error("Bad gateway"));
    staffApi.fetchGrid.mockRejectedValue(new Error("Bad gateway"));

    await user.click(paletteChip("Ben"));
    await user.click(cellButton("Harvest", 2, MONDAY));

    await waitFor(() =>
      expect(cellButton("Harvest", 2, MONDAY)).toBeEmptyDOMElement(),
    );
    expect(cellButton("Harvest", 1, MONDAY)).toHaveTextContent("Anna");
  });

  it("loads another week while a save still runs, and takes a refused edit out of the week left behind", async () => {
    vi.spyOn(message, "error").mockImplementation(noToast);
    let refuse: (error: Error) => void = () => {};
    staffApi.replaceWeek.mockImplementation(
      () =>
        new Promise<WeeklyPlanGrid>((_resolve, reject) => {
          refuse = reject;
        }),
    );
    const { user } = renderPlan({ gcTime: 60_000 });
    await screen.findByText("Harvest", { selector: "th" });

    await user.click(paletteChip("Ben"));
    await user.click(cellButton("Harvest", 2, MONDAY));
    await waitFor(() => expect(staffApi.replaceWeek).toHaveBeenCalledTimes(1));
    await user.click(screen.getByRole("button", { name: "common.next" }));
    await screen.findByText("Harvest", { selector: "th" });
    expect(staffApi.fetchGrid).toHaveBeenLastCalledWith({ year: 2026, week: 42 });

    refuse(new Error("Bad gateway"));
    await flushMicrotasks();
    staffApi.fetchGrid.mockRejectedValue(new Error("Bad gateway"));
    await user.click(screen.getByRole("button", { name: "common.previous" }));

    expect(cellButton("Harvest", 2, MONDAY)).toBeEmptyDOMElement();
    expect(cellButton("Harvest", 1, MONDAY)).toHaveTextContent("Anna");
  });
});

describe("WeeklyStaffPlan after a failed load", () => {
  it("says the week couldn't be loaded, offers no copy into it, and loads it on retry", async () => {
    staffApi.fetchGrid
      .mockRejectedValueOnce(new Error("grid down"))
      .mockImplementation(async (params: StaffWeeklyPlanGridRetrieveParams) =>
        weekGrid({ ...params }),
      );
    const { user } = renderPlan();

    expect(
      await screen.findByText("table.load_failed_title"),
    ).toBeInTheDocument();
    expect(screen.queryByText("common.loading")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "staff.copy_into_this_week" }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "table.retry" }));

    await screen.findByText("Harvest", { selector: "th" });
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
    // The week turns out empty, so it takes a copy.
    expect(
      screen.getByRole("button", { name: "staff.copy_into_this_week" }),
    ).toBeInTheDocument();
  });
});
