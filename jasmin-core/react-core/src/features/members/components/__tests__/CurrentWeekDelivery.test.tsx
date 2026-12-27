/**
 * The amounts on the member's delivery card read as on the station notice:
 * grams below a kilogram, the farm's decimal separator, and no floating-point
 * noise where two deliveries hold the same article.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ShareDelivery } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  organicStatusLabel: () => "",
  organicStatusTagColor: () => undefined,
  useDateFormat: () => ({ formatDate: () => "7.12.", mobileDateFormat: "D.M." }),
  useNumberFormat: () => ({
    format: (value: number, decimals: number) =>
      value.toFixed(decimals).replace(".", ","),
  }),
  useOrganicGate: () => ({ enabled: false }),
  useShareTypeVariationSizeOptions: () => ({
    getShareTypeVariationSizeLabel: (size: string) => size,
  }),
  useTenant: () => ({ getSetting: (_key: string, fallback?: unknown) => fallback }),
  useTenantLanguageT: () => (key: string) => key,
  useUnitOptions: () => ({ getUnitLabel: (unit: string) => unit.toLowerCase() }),
}));

import CurrentWeekDelivery from "../CurrentWeekDelivery";

const delivery = (id: string, articles: [string, string, string][]) =>
  ({
    id,
    year: 2026,
    delivery_week: 50,
    delivery_day_number: 0,
    share_type_name: "Gemüse",
    share_type_variation_size: "M",
    share_content: articles.map(([name, amount, unit]) => ({
      share_article_name: name,
      amount,
      unit,
      size: "M",
    })),
  }) as unknown as ShareDelivery;

describe("CurrentWeekDelivery", () => {
  it("shows amounts in the farm's number format, below a kilogram in grams", () => {
    render(
      <CurrentWeekDelivery
        shareDeliveries={[
          delivery("d-1", [
            ["Möhren", "1.500", "KG"],
            ["Spinat", "0.100", "KG"],
            ["Salat", "2.000", "PCS"],
          ]),
          delivery("d-2", [["Spinat", "0.200", "KG"]]),
        ]}
        currentWeek={50}
        currentYear={2026}
      />,
    );

    expect(screen.getByText("1,5 kg")).toBeInTheDocument();
    expect(screen.getByText("300 g")).toBeInTheDocument();
    expect(screen.getByText("2 pcs")).toBeInTheDocument();
  });
});
