import dayjs from "dayjs";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  activeAtDateForWeek,
  dateForWeekDayNumber,
  formatWeekKey,
  hasWeekBegun,
  hasWeekEnded,
  isDayInPast,
  isoWeekRangeLabel,
  isWeekInPast,
  isYearInPast,
  mondayOfIsoWeek,
  nextIsoWeek,
  previousIsoWeek,
  remainingTermWeekKeys,
  termWeekKeys,
  weeksInIsoYear,
  workDayDate,
} from "../weekRange";

// The ISO weeks around New Year belong to the year they mostly lie in, not to
// the calendar date: 1–3 January 2027 are week 53 of 2026, 29–31 December 2025
// week 1 of 2026. The helpers must give the same dates on those days as on any
// other.
function at(isoDate: string) {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(`${isoDate}T12:00:00`));
}

afterEach(() => {
  vi.useRealTimers();
});

const day = (value: { format: (pattern: string) => string }) =>
  value.format("YYYY-MM-DD");

describe("mondayOfIsoWeek", () => {
  it("finds the Monday of an ISO week, also when it lies in the other calendar year", () => {
    expect(day(mondayOfIsoWeek(2026, 1))).toBe("2025-12-29");
    expect(day(mondayOfIsoWeek(2026, 53))).toBe("2026-12-28");
    expect(day(mondayOfIsoWeek(2027, 1))).toBe("2027-01-04");
    expect(day(mondayOfIsoWeek(2025, 10))).toBe("2025-03-03");
  });
});

describe("nextIsoWeek", () => {
  it.each([
    [2026, 41, 2026, 42],
    [2026, 52, 2026, 53],
    [2026, 53, 2027, 1],
    [2027, 52, 2028, 1],
  ])("follows %i week %i with %i week %i", (year, week, nextYear, nextWeek) => {
    expect(nextIsoWeek(year, week)).toEqual({ year: nextYear, week: nextWeek });
  });
});

describe("previousIsoWeek", () => {
  it.each([
    [2026, 42, 2026, 41],
    [2027, 1, 2026, 53],
    [2026, 1, 2025, 52],
  ])("precedes %i week %i with %i week %i", (year, week, lastYear, lastWeek) => {
    expect(previousIsoWeek(year, week)).toEqual({ year: lastYear, week: lastWeek });
  });
});

describe("weeksInIsoYear", () => {
  it.each([
    [2025, 52],
    [2026, 53],
    [2027, 52],
    [2020, 53],
  ])("%i has %i ISO weeks", (year, weeks) => {
    expect(weeksInIsoYear(year)).toBe(weeks);
  });
});

describe("dateForWeekDayNumber", () => {
  it.each(["2027-01-01", "2026-12-31", "2026-10-06"])(
    "dates a delivery day the same on %s",
    (today) => {
      at(today);

      expect(day(dateForWeekDayNumber(2027, 5, 0))).toBe("2027-02-01");
      expect(day(dateForWeekDayNumber(2026, 53, 3))).toBe("2026-12-31");
      expect(day(dateForWeekDayNumber(2025, 10, 0))).toBe("2025-03-03");
      expect(day(dateForWeekDayNumber(2027, 1, 6))).toBe("2027-01-10");
    },
  );
});

describe("workDayDate", () => {
  // Week 15 of 2026 starts on Monday, 6 April; the delivery is on Wednesday.
  it.each([
    ["a day before the delivery day", 1, "2026-04-07"],
    ["the delivery day itself", 2, "2026-04-08"],
    ["a day after the delivery day, in the week before", 4, "2026-04-03"],
  ])("dates %s", (_label, dayNumber, expected) => {
    expect(day(workDayDate(2026, 15, dayNumber, 2))).toBe(expected);
  });

  it("reaches back into the year before from the first week", () => {
    expect(day(workDayDate(2027, 1, 4, 1))).toBe("2027-01-01");
  });

  it("stays in the week without a delivery day", () => {
    expect(day(workDayDate(2026, 15, 4, null))).toBe("2026-04-10");
  });
});

describe("isWeekInPast", () => {
  it("keeps next week open on New Year's Day", () => {
    at("2027-01-01");

    expect(isWeekInPast(2027, 1)).toBe(false);
    expect(isWeekInPast(2026, 52)).toBe(false);
    expect(isWeekInPast(2026, 51)).toBe(true);
  });

  it("does not count a missing week as past", () => {
    at("2027-01-01");

    expect(isWeekInPast(2026, null)).toBe(false);
    expect(isWeekInPast(null, 51)).toBe(false);
  });
});

describe("isYearInPast", () => {
  it("counts only the years before this one as past", () => {
    at("2026-11-12");

    expect(isYearInPast(2025)).toBe(true);
    expect(isYearInPast(2026)).toBe(false);
    expect(isYearInPast(2027)).toBe(false);
    expect(isYearInPast(null)).toBe(false);
  });

  it.each([
    // Week 53 of 2026 runs until 3 January 2027.
    ["2027-01-01", 2025, 2026],
    ["2027-01-03", 2025, 2026],
    ["2027-01-04", 2026, 2027],
    // Week 1 of 2026 begins on 29 December 2025.
    ["2025-12-28", 2024, 2025],
    ["2025-12-29", 2025, 2026],
  ])("counts by ISO year on %s: %i is past, %i isn't", (today, past, running) => {
    at(today);

    expect(isYearInPast(past)).toBe(true);
    expect(isYearInPast(running)).toBe(false);
  });
});

describe("isoWeekRangeLabel", () => {
  it.each([
    ["a single week", "2026-06-29", "2026-07-05", "KW 27"],
    ["weeks of one ISO year", "2026-06-29", "2026-07-26", "KW 27–30"],
    ["the ISO week across New Year", "2026-12-28", "2027-01-03", "KW 53"],
    // The dash between two years sits between thin spaces.
    ["weeks across New Year", "2026-12-14", "2027-01-10", "KW 51/2026 – KW 1/2027"],
    ["the same week of two years", "2025-12-29", "2027-01-10", "KW 1/2026 – KW 1/2027"],
  ])("names %s", (_label, validFrom, validUntil, expected) => {
    expect(isoWeekRangeLabel(validFrom, validUntil, "KW")).toBe(expected);
  });

  it("is empty when a bound is missing or no date", () => {
    expect(isoWeekRangeLabel("2026-06-29", undefined, "KW")).toBe("");
    expect(isoWeekRangeLabel(null, "2026-07-05", "KW")).toBe("");
    expect(isoWeekRangeLabel("2026-06-29", "not a date", "KW")).toBe("");
    expect(isoWeekRangeLabel("not a date", "2026-07-05", "KW")).toBe("");
  });
});

describe("isDayInPast", () => {
  it("counts the days before today as past, and not today", () => {
    at("2026-11-12"); // the Thursday of week 46

    expect(isDayInPast(2026, 46, 2)).toBe(true);
    expect(isDayInPast(2026, 46, 3)).toBe(false);
    expect(isDayInPast(2026, 46, 4)).toBe(false);
    expect(isDayInPast(2026, 45, 6)).toBe(true);
  });

  it("finds the day across New Year", () => {
    at("2027-01-01"); // the Friday of week 53 of 2026

    expect(isDayInPast(2026, 53, 3)).toBe(true);
    expect(isDayInPast(2026, 53, 4)).toBe(false);
    expect(isDayInPast(2027, 1, 0)).toBe(false);
  });

  it("does not count a missing day as past", () => {
    at("2026-11-12");

    expect(isDayInPast(2026, 46, null)).toBe(false);
    expect(isDayInPast(2026, null, 0)).toBe(false);
  });
});

describe("hasWeekBegun", () => {
  it("counts a week as begun from its Monday on", () => {
    at("2026-10-11"); // a Sunday, the last day of week 41

    expect(hasWeekBegun(2026, 41)).toBe(true);
    expect(hasWeekBegun(2026, 42)).toBe(false);

    at("2026-10-12"); // the Monday of week 42

    expect(hasWeekBegun(2026, 42)).toBe(true);
    expect(hasWeekBegun(2026, 43)).toBe(false);
  });

  it("finds the week across New Year", () => {
    at("2027-01-01"); // week 53 of 2026

    expect(hasWeekBegun(2026, 53)).toBe(true);
    expect(hasWeekBegun(2027, 1)).toBe(false);
  });

  it("does not count a missing week as begun", () => {
    expect(hasWeekBegun(2026, null)).toBe(false);
  });
});

describe("hasWeekEnded", () => {
  it("counts a week as over from the Monday after it", () => {
    at("2026-10-11"); // a Sunday, the last day of week 41

    expect(hasWeekEnded(2026, 40)).toBe(true);
    expect(hasWeekEnded(2026, 41)).toBe(false);

    at("2026-10-12"); // the Monday of week 42

    expect(hasWeekEnded(2026, 41)).toBe(true);
    expect(hasWeekEnded(2026, 42)).toBe(false);
  });

  it("finds the week across New Year", () => {
    at("2027-01-01"); // week 53 of 2026

    expect(hasWeekEnded(2026, 52)).toBe(true);
    expect(hasWeekEnded(2026, 53)).toBe(false);
    expect(hasWeekEnded(2027, 1)).toBe(false);
  });

  it("does not count a missing week as over", () => {
    expect(hasWeekEnded(2026, null)).toBe(false);
    expect(hasWeekEnded(null, 41)).toBe(false);
  });
});

describe("activeAtDateForWeek", () => {
  it("takes the week's Saturday on New Year's Day", () => {
    at("2027-01-01");

    expect(activeAtDateForWeek(2027, 1)).toBe("2027-01-09");
    expect(activeAtDateForWeek(2026, 53)).toBe("2027-01-02");
  });
});

describe("termWeekKeys", () => {
  it("keys every ISO week a range touches, across New Year", () => {
    // A Wednesday start counts its whole week.
    expect(termWeekKeys(dayjs("2025-12-24"), dayjs("2026-01-11"))).toEqual([
      "2025-52",
      "2026-1",
      "2026-2",
    ]);
  });

  it.each([
    ["without an end", null],
    ["with an end that is no date", dayjs("")],
  ])("keys 104 weeks ahead of an open term %s", (_label, until) => {
    // Wednesday of week 15 of 2026; 104 weeks on is the Wednesday of week 14
    // of 2028, as 2026 has 53 ISO weeks.
    const keys = termWeekKeys(dayjs("2026-04-08"), until);

    expect(keys).toHaveLength(105);
    expect(keys[0]).toBe("2026-15");
    expect(keys.at(-1)).toBe("2028-14");
  });
});

describe("remainingTermWeekKeys", () => {
  // Wednesday of week 43 of 2026.
  const today = dayjs("2026-10-21");

  it("leaves out the weeks of a term that are over", () => {
    expect(
      remainingTermWeekKeys(dayjs("2026-10-05"), dayjs("2026-11-08"), today),
    ).toEqual(["2026-43", "2026-44", "2026-45"]);
  });

  it("keeps the current week of a term that started in it", () => {
    // The week's Monday, two days before today.
    expect(
      remainingTermWeekKeys(dayjs("2026-10-19"), dayjs("2026-10-25"), today),
    ).toEqual(["2026-43"]);
  });

  it("starts a future term at its own first week", () => {
    expect(
      remainingTermWeekKeys(dayjs("2026-11-02"), dayjs("2026-11-15"), today),
    ).toEqual(["2026-45", "2026-46"]);
  });

  it("has no week left of a term that has ended", () => {
    expect(
      remainingTermWeekKeys(dayjs("2026-09-07"), dayjs("2026-10-11"), today),
    ).toEqual([]);
  });
});

describe("formatWeekKey", () => {
  it("reads a week key as week/year", () => {
    expect(formatWeekKey("2026-30")).toBe("30/2026");
  });
});
