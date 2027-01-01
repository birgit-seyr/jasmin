import { describe, expect, it } from "vitest";

import { textWidth, widthForNames, withSizeName } from "../nameColumnWidth";

const LONG_NAME = "mittelmittelmittel";

describe("widthForNames", () => {
  it("keeps the column's width where no size has a name", () => {
    expect(widthForNames("5em", [])).toBe("5em");
    expect(widthForNames("5em", ["", null, undefined], { besideName: 9 })).toBe("5em");
  });

  it("keeps the column's width for a name that fits it", () => {
    expect(widthForNames("14em", ["Klein"])).toBe("14em");
  });

  it("grows with the longest name, its padding included", () => {
    const width = parseFloat(widthForNames("5em", ["Klein", LONG_NAME, null]));

    expect(width).toBeGreaterThanOrEqual(textWidth(LONG_NAME) + 1.5);
    expect(width).toBeLessThan(textWidth(LONG_NAME) + 2);
  });

  it("adds what stands beside the name", () => {
    const bare = parseFloat(widthForNames("5em", [LONG_NAME]));
    const withButton = parseFloat(widthForNames("5em", [LONG_NAME], { besideName: 3 }));

    expect(withButton - bare).toBeCloseTo(3);
  });

  it("shares the name's width among the columns it heads", () => {
    const one = parseFloat(widthForNames("1em", [LONG_NAME]));
    const each = parseFloat(widthForNames("1em", [LONG_NAME], { columns: 3 }));

    expect(each * 3).toBeGreaterThanOrEqual(one - 0.1);
    expect(each).toBeLessThan(one / 2);
    expect(widthForNames("5.5em", [LONG_NAME], { columns: 3 })).toBe("5.5em");
  });

  it("stops at the widest the column may get", () => {
    expect(widthForNames("5em", [LONG_NAME], { maxWidth: "8em" })).toBe("8em");
    expect(widthForNames("5em", [LONG_NAME], { maxWidth: "90em" })).toBe(
      widthForNames("5em", [LONG_NAME]),
    );
  });
});

describe("withSizeName", () => {
  it("keeps the strings that end in a name and drops those ending in a code", () => {
    expect(
      withSizeName([
        "Gemüse Familienkiste",
        "Gemüse FULL",
        "Obst M",
        "Obst Große Kiste",
        "Gemüse",
        null,
        undefined,
      ]),
    ).toEqual(["Gemüse Familienkiste", "Obst Große Kiste"]);
  });
});
