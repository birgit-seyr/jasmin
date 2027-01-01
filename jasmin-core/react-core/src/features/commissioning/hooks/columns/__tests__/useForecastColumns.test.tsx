/** Which checkboxes the forecast offers per share. */
import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import { useForecastColumns } from "../useForecastColumns";

const column = (key: string): EditableColumnConfig<TableRecord> => ({
  title: key,
  dataIndex: key,
  key,
  inputType: "checkbox",
});

/** The columns of the shares: each with its key and its children's keys. */
function shareColumns(vegSizes: string[], fruitSizes: string[] = []) {
  const { result } = renderHook(() =>
    useForecastColumns({
      columnsReady: true,
      shareArticleColumn: column("share_article"),
      amountUnitSizeColumns: [],
      noteColumn: column("note"),
      fruit_and_veg_shares_are_separate: fruitSizes.length > 0,
      shareTypeVariationColumns: vegSizes.map(column),
      shareTypeVariationFruitsColumns: fruitSizes.map(column),
      onForAllVegChange: () => ({}),
      onForAllFruitChange: () => ({}),
      sells_to_resellers: false,
      offerGroupsCount: 0,
      offerGroupColumns: [],
      isResellerDisabled: () => false,
      has_markets: false,
      countPlots: 0,
      plots: [],
    }),
  );
  return result.current.slice(1, -1).map((shown) => ({
    key: shown.key,
    title: shown.title,
    children: shown.children?.map((child) => child.key),
  }));
}

describe("useForecastColumns", () => {
  it("offers a share with several sizes for all and for each size", () => {
    expect(shareColumns(["variation_s", "variation_m"])).toMatchObject([
      {
        key: "for_shares",
        children: ["for_all_harvest_shares", "variation_s", "variation_m"],
      },
    ]);
  });

  it("offers a share with one size as one checkbox, headed by the share", () => {
    expect(shareColumns(["variation_m"])).toEqual([
      {
        key: "variation_m",
        title: "commissioning.for_shares",
        children: undefined,
      },
    ]);
  });

  it("decides for vegetable and fruit shares apart", () => {
    expect(
      shareColumns(["variation_s", "variation_m"], ["variation_fruit"]),
    ).toMatchObject([
      {
        key: "for_veg_shares",
        children: ["for_all_harvest_shares", "variation_s", "variation_m"],
      },
      {
        key: "variation_fruit",
        title: "commissioning.for_fruit_shares",
        children: undefined,
      },
    ]);
  });
});
