/**
 * Tour planning while a save still runs or after the server refused one: what
 * the day's plan holds when the office edits on, leaves the day or comes back.
 * The real generated client answers from an in-memory farm over MSW; every save
 * waits for the test to accept or refuse it.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { message } from "antd";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  DeliveryTourResponse,
  DeliveryToursUpdateRequest,
  DeliveryTourUpdateRequest,
} from "@shared/api/generated/models";
import { server } from "@/test/msw/server";
import { flushMicrotasks } from "@/test/profileRenders";

const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

vi.mock("@hooks/configuration/useIsMobile", () => ({ useIsMobile: () => false }));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] }, logout: () => {} }),
}));

import DeliveryTours from "../DeliveryTours";
import {
  at,
  BAKERY,
  CHURCH,
  dayLabel,
  FRIDAY,
  MARKET_HALL,
  MILL,
  nameOf,
  ORGANIC_SHOP,
  SCHOOL,
  TOWN_HALL,
  TUESDAY,
  TUESDAY_SHOWN,
  type Day,
  type Station,
} from "./deliveryTours.fixtures";

// ── The farm ────────────────────────────────────────────────────────────────

const TODAY = new Date(2026, 9, 6, 12, 0);
const REFUSAL = "Town Hall is not served on this delivery day.";

const STATIONS: Record<string, Station[]> = {
  [TUESDAY.id]: [MARKET_HALL, BAKERY, SCHOOL, TOWN_HALL, ORGANIC_SHOP],
  [FRIDAY.id]: [MILL, CHURCH],
};

interface HeldSave {
  body: DeliveryToursUpdateRequest;
  answer: (verdict: "accept" | "refuse") => void;
}

let plans: Record<string, DeliveryTourUpdateRequest[]>;
/** Every save sent so far, in the order it arrived. */
let saves: HeldSave[];
/** The days whose plan was read, in order. */
let planReads: string[];
/** What a read of a plan waits for before it answers. */
let planGate: Promise<void>;
let planReadsFail: boolean;

const listedPlan = (day: string): DeliveryTourResponse[] =>
  (plans[day] ?? []).map((tour) => ({
    tour_number: tour.tour_number,
    positions: tour.positions.map((stop) => ({
      ...stop,
      delivery_station_name: stop.delivery_station_id,
      delivery_station_day_id: `${stop.delivery_station_id}_${day}`,
    })),
  }));

const paramOf = (request: Request, name: string) =>
  new URL(request.url).searchParams.get(name);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(TODAY);
  plans = {
    [TUESDAY.id]: [
      { tour_number: 1, positions: [at(1, MARKET_HALL), at(2, BAKERY)] },
      { tour_number: 2, positions: [at(1, SCHOOL)] },
    ],
    [FRIDAY.id]: [{ tour_number: 3, positions: [at(2, CHURCH)] }],
  };
  saves = [];
  planReads = [];
  planGate = Promise.resolve();
  planReadsFail = false;
  server.use(
    http.get("/api/commissioning/shares_delivery_days/", ({ request }) =>
      HttpResponse.json(paramOf(request, "future") ? [] : [TUESDAY, FRIDAY]),
    ),
    http.get("/api/commissioning/delivery_stations/", ({ request }) =>
      HttpResponse.json(STATIONS[paramOf(request, "delivery_day") ?? ""] ?? []),
    ),
    http.get("/api/commissioning/delivery_tours/", async ({ request }) => {
      const day = paramOf(request, "delivery_day") ?? "";
      const plan = listedPlan(day);
      planReads.push(day);
      await planGate;
      if (planReadsFail) {
        return HttpResponse.json({ detail: "Bad gateway" }, { status: 502 });
      }
      return HttpResponse.json(plan);
    }),
    http.post(
      "/api/commissioning/delivery_tours/update_tours/",
      async ({ request }) => {
        const body = (await request.json()) as DeliveryToursUpdateRequest;
        const verdict = await new Promise<"accept" | "refuse">((answer) => {
          saves.push({ body, answer });
        });
        if (verdict === "refuse") {
          return HttpResponse.json(
            { code: "validation_error", message: REFUSAL },
            { status: 400 },
          );
        }
        plans = { ...plans, [body.delivery_day]: body.tours };
        return HttpResponse.json({ message: "Tours updated." });
      },
    ),
  );
});

afterEach(() => {
  vi.useRealTimers();
});

// ── Helpers ─────────────────────────────────────────────────────────────────

type User = ReturnType<typeof userEvent.setup>;

// Stands in for antd's toast, which would otherwise render into the body.
const noToast = () => undefined as never;

async function openPage() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false, gcTime: 60_000 } },
        })
      }
    >
      <DeliveryTours />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(shownTours()).toEqual(TUESDAY_SHOWN));
  return user;
}

const settle = () => act(() => flushMicrotasks());

/** Waits for the save with this number (from 1) and returns it. */
async function sentSave(number: number): Promise<HeldSave> {
  await waitFor(() => expect(saves).toHaveLength(number));
  return saves[number - 1]!;
}

function positionRows(): HTMLElement[] {
  const [, body] = within(screen.getByRole("table")).getAllByRole("rowgroup");
  return within(body!).queryAllByRole("row");
}

/** A cell's own button. A row's first cell shows the position number. */
const cellButton = (tour: number, position: number) =>
  within(
    within(positionRows()[position - 1]!).getAllByRole("cell")[tour]!,
  ).getAllByRole("button")[0]!;

/** The placed stations as the grid shows them: per tour, "position station". */
function shownTours(): string[][] {
  const shown: string[][] = [];
  positionRows().forEach((row, rowIndex) => {
    const [, ...tours] = within(row).getAllByRole("cell");
    tours.forEach((cell, tourIndex) => {
      const stops = (shown[tourIndex] ??= []);
      const station = within(cell).getAllByRole("button")[0]!.textContent;
      if (station) stops.push(`${rowIndex + 1} ${station}`);
    });
  });
  return shown;
}

/** Picks a station up from the palette by click. */
async function pickUp(user: User, station: Station) {
  const palette = screen.getByRole("heading", {
    name: "commissioning.available_delivery_stations",
  }).parentElement!;
  await user.click(within(palette).getByRole("button", { name: nameOf(station) }));
}

/** Picks a station up from the palette and puts it into a cell. */
async function place(user: User, station: Station, tour: number, position: number) {
  await pickUp(user, station);
  await user.click(cellButton(tour, position));
}

async function chooseDay(user: User, day: Day) {
  await user.click(
    screen.getByRole("combobox", {
      name: "placeholder.shares_delivery_day_selector",
    }),
  );
  const option = await waitFor(() => {
    const match = Array.from(
      document.querySelectorAll<HTMLElement>(
        ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option",
      ),
    ).find((item) => item.textContent === dayLabel(day));
    if (!match) throw new Error(`No option for ${day.id} is offered`);
    return match;
  });
  await user.click(option);
}

const WITH_TOWN_HALL = [
  ["1 Market Hall", "2 Bakery Lindner", "3 Town Hall"],
  ["1 Village School"],
];
const WITH_BOTH = [
  ["1 Market Hall", "2 Bakery Lindner", "3 Town Hall"],
  ["1 Village School", "2 Organic Shop Ltd"],
];
const SAVED_WITH_BOTH: DeliveryToursUpdateRequest = {
  delivery_day: TUESDAY.id,
  tours: [
    {
      tour_number: 1,
      positions: [at(1, MARKET_HALL), at(2, BAKERY), at(3, TOWN_HALL)],
    },
    { tour_number: 2, positions: [at(1, SCHOOL), at(2, ORGANIC_SHOP)] },
  ],
};

// ── Tests ───────────────────────────────────────────────────────────────────

describe("DeliveryTours saving", () => {
  it("sends a second quick edit only once the first save is through, with both edits in it", async () => {
    const user = await openPage();

    await place(user, TOWN_HALL, 1, 3);
    const first = await sentSave(1);
    await place(user, ORGANIC_SHOP, 2, 2);
    await settle();
    expect(saves).toHaveLength(1);

    first.answer("accept");
    const second = await sentSave(2);
    expect(second.body).toEqual(SAVED_WITH_BOTH);

    second.answer("accept");
    // Read again once no save of the day runs any more.
    await waitFor(() => expect(planReads).toEqual([TUESDAY.id, TUESDAY.id]));
    await settle();
    expect(shownTours()).toEqual(WITH_BOTH);
    expect(saves).toHaveLength(2);
  });

  it("keeps an edit when the office comes back to the day before its save has landed", async () => {
    const user = await openPage();

    await place(user, TOWN_HALL, 1, 3);
    const first = await sentSave(1);
    await chooseDay(user, FRIDAY);
    await waitFor(() =>
      expect(shownTours()).toEqual([[], [], ["2 Church Square"]]),
    );
    await chooseDay(user, TUESDAY);
    await waitFor(() => expect(shownTours()).toEqual(WITH_TOWN_HALL));

    await place(user, ORGANIC_SHOP, 2, 2);
    first.answer("accept");

    const second = await sentSave(2);
    expect(second.body).toEqual(SAVED_WITH_BOTH);
    second.answer("accept");
    await settle();
    expect(shownTours()).toEqual(WITH_BOTH);
  });

  it("keeps an edit when a read of the plan from before it answers late", async () => {
    const user = await openPage();
    let release: () => void = () => {};
    planGate = new Promise<void>((resolve) => {
      release = resolve;
    });
    // The office comes back to the tab, and the page fetches its data again.
    act(() => {
      window.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(planReads).toHaveLength(2));

    await place(user, TOWN_HALL, 1, 3);
    const save = await sentSave(1);
    release();
    await settle();
    expect(shownTours()).toEqual(WITH_TOWN_HALL);

    save.answer("accept");
    await waitFor(() => expect(planReads).toHaveLength(3));
    await settle();
    expect(shownTours()).toEqual(WITH_TOWN_HALL);
  });

  it("takes a refused edit back though the plan can't be read again", async () => {
    const toast = vi.spyOn(message, "error").mockImplementation(noToast);
    const user = await openPage();
    planReadsFail = true;

    await place(user, TOWN_HALL, 1, 3);
    (await sentSave(1)).answer("refuse");

    await waitFor(() => expect(shownTours()).toEqual(TUESDAY_SHOWN));
    await waitFor(() => expect(planReads).toHaveLength(2));
    await settle();
    expect(shownTours()).toEqual(TUESDAY_SHOWN);
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ content: REFUSAL }),
    );
  });

  it("moves no station of another day with one picked up before the day switch", async () => {
    plans[FRIDAY.id] = [{ tour_number: 1, positions: [at(2, MILL)] }];
    const user = await openPage();

    // Tuesday has the bakery where Friday has the mill.
    await user.click(cellButton(1, 2));
    await chooseDay(user, FRIDAY);
    const friday = [[`2 ${nameOf(MILL)}`]];
    await waitFor(() => expect(shownTours().slice(0, 1)).toEqual(friday));
    await user.click(cellButton(1, 4));
    await settle();

    expect(shownTours().slice(0, 1)).toEqual(friday);
    expect(saves).toHaveLength(0);
  });

  it("saves nothing for a station put down on a day that doesn't serve it", async () => {
    const user = await openPage();

    await pickUp(user, TOWN_HALL);
    await chooseDay(user, FRIDAY);
    await waitFor(() =>
      expect(shownTours()).toEqual([[], [], ["2 Church Square"]]),
    );
    await user.click(cellButton(1, 1));
    await settle();
    expect(shownTours()).toEqual([[], [], ["2 Church Square"]]);

    // Opening a day is no edit of its plan.
    await chooseDay(user, TUESDAY);
    await waitFor(() => expect(shownTours()).toEqual(TUESDAY_SHOWN));
    await settle();
    expect(saves).toHaveLength(0);
  });

  it("keeps the newer plan when only the save before it is refused", async () => {
    vi.spyOn(message, "error").mockImplementation(noToast);
    const user = await openPage();

    await place(user, TOWN_HALL, 1, 3);
    const first = await sentSave(1);
    await place(user, ORGANIC_SHOP, 2, 2);
    first.answer("refuse");
    const second = await sentSave(2);
    await settle();
    expect(shownTours()).toEqual(WITH_BOTH);

    second.answer("accept");
    await waitFor(() => expect(planReads).toHaveLength(2));
    await settle();
    expect(shownTours()).toEqual(WITH_BOTH);
  });
});
