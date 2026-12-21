import { describe, expect, it } from "vitest";

import { formatFixedDate, formatFixedDateTime } from "../fixedDateFormat";

describe("formatFixedDate", () => {
  it("writes a date as DD.MM.YYYY with leading zeros", () => {
    expect(formatFixedDate("2025-03-07T12:00:00")).toBe("07.03.2025");
    expect(formatFixedDate(new Date(2026, 11, 21))).toBe("21.12.2026");
  });

  it.each([null, undefined, ""])("is null for %j", (value) => {
    expect(formatFixedDate(value)).toBeNull();
  });
});

describe("formatFixedDateTime", () => {
  it("writes a timestamp as DD.MM.YYYY HH:mm on the 24-hour clock", () => {
    expect(formatFixedDateTime("2026-09-30T08:05:59")).toBe("30.09.2026 08:05");
    expect(formatFixedDateTime(new Date(2026, 0, 2, 17, 45))).toBe(
      "02.01.2026 17:45",
    );
  });

  it.each([null, undefined, ""])("is null for %j", (value) => {
    expect(formatFixedDateTime(value)).toBeNull();
  });
});
