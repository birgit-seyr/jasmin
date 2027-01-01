/**
 * shareSizeText: how the printed sheets set a share size's name, where a size
 * code has room for one or two letters.
 */
import { render } from "@testing-library/react";
import type { TFunction } from "i18next";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@react-pdf/renderer", async (importOriginal) => {
  const { pdfDomPrimitives } =
    await import("@features/commissioning/pdfs/__tests__/pdfDomPrimitives");
  return {
    ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
    ...pdfDomPrimitives(),
  };
});

import { styleOf } from "../../__tests__/pdfDomPrimitives";
import {
  estimatedTextWidth,
  fittingFontSize,
  keepWordsWhole,
  longestWordWidth,
  printsAsName,
  ShareSizeText,
} from "../shareSizeText";

const LABELS: Record<string, string> = {
  "commissioning.M": "M",
  "commissioning.HALF": "HALB",
};
const t = ((key: string) => LABELS[key] ?? key) as unknown as TFunction;

/** The font size and the lines ``text`` is printed in. */
function printed(text: string, named: boolean, width: number, maxFontSize = 10) {
  const { container } = render(
    <ShareSizeText
      text={text}
      named={named}
      width={width}
      maxFontSize={maxFontSize}
      style={{ fontSize: 15, color: "green" }}
    />,
  );
  const element = container.querySelector("[data-pdf='text']");
  return {
    fontSize: styleOf(element).fontSize,
    color: styleOf(element).color,
    lines: (element?.textContent ?? "").replace(/ /g, " ").split("\n"),
  };
}

describe("printsAsName", () => {
  it("takes a name for a name, and no name for the code", () => {
    expect(printsAsName("Familienkiste", t)).toBe(true);
    expect(printsAsName("", t)).toBe(false);
    expect(printsAsName(undefined, t)).toBe(false);
    expect(printsAsName(null, t)).toBe(false);
  });

  it("prints a name that reads like a size code as the code", () => {
    expect(printsAsName("M", t)).toBe(false);
    expect(printsAsName("HALB", t)).toBe(false);
  });
});

describe("the estimated width", () => {
  it("is at least what Inter Bold takes, by little", () => {
    // Measured in the font, in parts of the font size.
    for (const [word, measured] of [
      ["mittelmittelmittel", 8.287],
      ["Familienkiste", 6.458],
      ["Kartoffeln", 4.918],
    ] as const) {
      expect(estimatedTextWidth(word, 1)).toBeGreaterThanOrEqual(measured);
      expect(estimatedTextWidth(word, 1)).toBeLessThan(measured * 1.05);
    }
  });

  it("counts an accented letter as its base letter", () => {
    expect(estimatedTextWidth("Größe", 10)).toBe(estimatedTextWidth("Große", 10));
  });

  it("takes a hyphen or a space as the end of a word", () => {
    expect(longestWordWidth("Brot-Familienkiste", 10)).toBe(
      estimatedTextWidth("Familienkiste", 10),
    );
    expect(longestWordWidth("Kleiner Anteil", 10)).toBe(
      estimatedTextWidth("Kleiner", 10),
    );
    expect(longestWordWidth("", 10)).toBe(0);
  });
});

describe("fittingFontSize", () => {
  it("keeps the largest size where the name fits", () => {
    expect(fittingFontSize("Familienkiste", 100, 10)).toBe(10);
  });

  it("shrinks until the longest word fits the width", () => {
    const fontSize = fittingFontSize("Familienkiste", 50, 10);
    expect(fontSize).toBeLessThan(10);
    expect(fontSize).toBeGreaterThan(6);
    expect(estimatedTextWidth("Familienkiste", fontSize)).toBeLessThanOrEqual(50);
    expect(estimatedTextWidth("Familienkiste", fontSize + 0.25)).toBeGreaterThan(50);
  });

  it("never goes below 6 pt", () => {
    expect(fittingFontSize("mittelmittelmittel", 30, 10)).toBe(6);
  });
});

describe("ShareSizeText", () => {
  it("prints a code in the sheet's own style, however narrow its room", () => {
    expect(printed("M", false, 5)).toEqual({
      fontSize: 15,
      color: "green",
      lines: ["M"],
    });
  });

  it("prints a name in the size that fits, broken between words into two lines", () => {
    const name = printed("Kleiner Anteil ohne Kartoffeln", true, 62);
    expect(name.lines).toEqual(["Kleiner Anteil", "ohne Kartoffeln"]);
    expect(name.color).toBe("green");
    expect(name.fontSize).toBeGreaterThanOrEqual(6);
    expect(name.fontSize).toBeLessThan(10);
  });

  it("takes more lines where two have no room for the words", () => {
    const name = printed("Kleiner Anteil ohne Kartoffeln", true, 40);
    expect(name.lines).toEqual(["Kleiner", "Anteil", "ohne", "Kartoffeln"]);
  });

  it("breaks inside a word only where it doesn't fit at 6 pt, evenly and without a hyphen", () => {
    expect(printed("mittelmittelmittel", true, 62).lines).toEqual([
      "mittelmittelmittel",
    ]);
    expect(printed("mittelmittelmittel", true, 40)).toMatchObject({
      fontSize: 6,
      lines: ["mittelmit", "telmittel"],
    });
  });

  it("leaves react-pdf no syllables to break a word at", () => {
    expect(keepWordsWhole("mittelmittelmittel")).toEqual(["mittelmittelmittel"]);
  });
});
