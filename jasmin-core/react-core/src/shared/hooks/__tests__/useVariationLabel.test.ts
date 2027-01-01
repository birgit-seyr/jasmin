import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => children,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import { useVariationLabel } from "../useVariationLabel";

const variationLabel = () => renderHook(() => useVariationLabel()).result.current;

describe("useVariationLabel", () => {
  it("translates the size code the backend ends a variation's string with", () => {
    expect(variationLabel()("Gemüse FULL")).toBe("Gemüse commissioning.FULL");
    expect(variationLabel()("Obst - Bio FULL")).toBe("Obst - Bio commissioning.FULL");
  });

  it("joins a stored string's share type and size with a plain space", () => {
    expect(variationLabel()("Gemüse - FULL")).toBe("Gemüse commissioning.FULL");
  });

  it("leaves a size's name in the string as it is", () => {
    expect(variationLabel()("Gemüse Familienkiste")).toBe("Gemüse Familienkiste");
  });

  it("leaves a string without a size, and gives none for none", () => {
    expect(variationLabel()("Gemüse")).toBe("Gemüse");
    expect(variationLabel()(null)).toBe("");
  });
});
