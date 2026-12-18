import dayjs from "dayjs";
import * as fc from "fast-check";
import { describe, expect, it } from "vitest";

import {
  dateForWeekDayNumber,
  mondayOfIsoWeek,
  nextIsoWeek,
  previousIsoWeek,
  termWeekKeys,
  weeksInIsoYear,
} from "../weekRange";

// The reference counts days in UTC with the plain Date API, independent of
// dayjs: ISO week 1 is the week holding the year's first Thursday, so a day
// belongs to the ISO year and week of the Thursday in its week.

const DAY_MS = 86_400_000;
const FIRST_YEAR = 1990;
const LAST_YEAR = 2100;

/** Days since 1970-01-01 as YYYY-MM-DD. */
function isoDate(day: number): string {
  return new Date(day * DAY_MS).toISOString().slice(0, 10);
}

function referenceIsoWeek(day: number) {
  const weekday = ((new Date(day * DAY_MS).getUTCDay() + 6) % 7) + 1;
  const thursday = day + 4 - weekday;
  const year = new Date(thursday * DAY_MS).getUTCFullYear();
  const firstOfYear = Date.UTC(year, 0, 1) / DAY_MS;
  return { year, week: Math.floor((thursday - firstOfYear) / 7) + 1, weekday };
}

/** 53 weeks when the year starts on a Thursday, or on a Wednesday in a leap
 * year; 52 otherwise. */
function referenceWeeksInYear(year: number): number {
  const firstWeekday = new Date(Date.UTC(year, 0, 1)).getUTCDay();
  const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  return firstWeekday === 4 || (leap && firstWeekday === 3) ? 53 : 52;
}

const years: number[] = [];
for (let year = FIRST_YEAR; year <= LAST_YEAR; year += 1) years.push(year);
const longYears = years.filter((year) => referenceWeeksInYear(year) === 53);

const RUNS = { numRuns: 300 };

const anyDay = fc.integer({
  min: Date.UTC(FIRST_YEAR, 0, 1) / DAY_MS,
  max: Date.UTC(LAST_YEAR, 11, 31) / DAY_MS,
});

// Half the weeks come from a 53-week year, which a uniform pick would reach
// only one time in six.
const anyWeek = fc
  .oneof(fc.constantFrom(...years), fc.constantFrom(...longYears))
  .chain((year) =>
    fc.tuple(fc.constant(year), fc.integer({ min: 1, max: referenceWeeksInYear(year) })),
  );

describe("ISO weeks against an independent reference", () => {
  it("counts 52 or 53 weeks exactly as the Thursday rule does", () => {
    for (const year of years) {
      expect(weeksInIsoYear(year)).toBe(referenceWeeksInYear(year));
    }
  });

  it("snaps every day to the Monday of its ISO week and back", async () => {
    await fc.assert(
      fc.property(anyDay, (day) => {
        const { year, week, weekday } = referenceIsoWeek(day);
        expect(mondayOfIsoWeek(year, week).format("YYYY-MM-DD")).toBe(
          isoDate(day - (weekday - 1)),
        );
        expect(dateForWeekDayNumber(year, week, weekday - 1).format("YYYY-MM-DD")).toBe(
          isoDate(day),
        );
        const parsed = dayjs(isoDate(day));
        expect([parsed.isoWeekYear(), parsed.isoWeek()]).toEqual([year, week]);
      }),
      RUNS,
    );
  });

  it("steps one week forward and back, across 52- and 53-week years", async () => {
    await fc.assert(
      fc.property(anyWeek, ([year, week]) => {
        const next = nextIsoWeek(year, week);
        const previous = previousIsoWeek(year, week);

        expect(next).toEqual(
          week === referenceWeeksInYear(year)
            ? { year: year + 1, week: 1 }
            : { year, week: week + 1 },
        );
        expect(previous).toEqual(
          week === 1
            ? { year: year - 1, week: referenceWeeksInYear(year - 1) }
            : { year, week: week - 1 },
        );
        expect(previousIsoWeek(next.year, next.week)).toEqual({ year, week });
        expect(nextIsoWeek(previous.year, previous.week)).toEqual({ year, week });
        expect(
          mondayOfIsoWeek(next.year, next.week).diff(mondayOfIsoWeek(year, week), "day"),
        ).toBe(7);
      }),
      RUNS,
    );
  });

  it("lists every ISO week a term touches, oldest first", async () => {
    await fc.assert(
      fc.property(anyDay, fc.integer({ min: 0, max: 800 }), (from, length) => {
        const expected: string[] = [];
        for (let day = from; day <= from + length; day += 1) {
          const { year, week } = referenceIsoWeek(day);
          const key = `${year}-${week}`;
          if (expected[expected.length - 1] !== key) expected.push(key);
        }
        expect(termWeekKeys(dayjs(isoDate(from)), dayjs(isoDate(from + length)))).toEqual(
          expected,
        );
      }),
      RUNS,
    );
  });
});
