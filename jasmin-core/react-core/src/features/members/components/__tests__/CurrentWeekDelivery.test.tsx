/**
 * The amounts on the member's delivery card read as on the station notice:
 * grams below a kilogram, the farm's decimal separator, and no floating-point
 * noise where two deliveries hold the same article. Whether the card names a
 * bought-in article's seller is the member pages' own setting.
 */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ShareDelivery } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The farm's settings, per test; one left out takes the caller's default.
const farm = vi.hoisted(() => ({ settings: {} as Record<string, unknown> }));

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
  useTenant: () => ({
    getSetting: (key: string, fallback?: unknown) => farm.settings[key] ?? fallback,
  }),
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

beforeEach(() => {
  farm.settings = {};
});

describe("CurrentWeekDelivery", () => {
  it.each([
    { onMemberPages: true, onNotices: false, named: true },
    { onMemberPages: false, onNotices: true, named: false },
  ])(
    "names the seller of a bought-in article by the member pages' own setting ($onMemberPages), whatever the notices show",
    ({ onMemberPages, onNotices, named }) => {
      farm.settings = {
        show_seller_name_of_share_article_in_share_for_member_on_page:
          onMemberPages,
        show_seller_name_on_station_notices: onNotices,
      };
      const withApples = {
        ...delivery("d-1", []),
        share_content: [
          {
            share_article_name: "Äpfel",
            amount: "1.500",
            unit: "KG",
            size: "M",
            seller_name_for_member_pages: "Obsthof Huber",
          },
        ],
      } as unknown as ShareDelivery;

      render(
        <CurrentWeekDelivery
          shareDeliveries={[withApples]}
          currentWeek={50}
          currentYear={2026}
        />,
      );

      expect(screen.getByText("1,5 kg")).toBeInTheDocument();
      expect(screen.queryAllByText("(Obsthof Huber)")).toHaveLength(named ? 1 : 0);
    },
  );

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
