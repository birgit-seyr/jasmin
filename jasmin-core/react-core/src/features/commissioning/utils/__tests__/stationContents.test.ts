import { describe, expect, it } from "vitest";
import type { StationContentsShare } from "@shared/api/generated/models";
import { buildStationContentsCards, marksPackingKind } from "../stationContents";

const share = (
  overrides: Partial<StationContentsShare> = {},
): StationContentsShare => ({
  variation_id: "var-veg-m",
  size: "M",
  size_name: "",
  share_type_id: "st-veg",
  share_type_name: "Vegetables",
  is_packed_bulk: false,
  items: [
    {
      id: "row-bread",
      share_article_id: "sa-bread",
      share_article_name: "Bread",
      amount: "1.000",
      unit: "PCS",
      size: "M",
      note: "",
      seller_name_for_member_pages: "",
      organic_status: "organic",
      backup: null,
    },
    {
      id: "row-carrots",
      share_article_id: "sa-carrots",
      share_article_name: "Carrots",
      amount: "0.750",
      unit: "KG",
      size: "M",
      note: "",
      seller_name_for_member_pages: "",
      organic_status: "conventional",
      backup: {
        share_article_name: "Parsnips Zukauf",
        amount: "0.300",
        unit: "KG",
        size: "L",
        organic_status: "organic",
      },
    },
    {
      id: "row-leek",
      share_article_id: "sa-leek",
      share_article_name: "Leek Zukauf",
      amount: "2.000",
      unit: "PCS",
      size: "M",
      note: "",
      seller_name_for_member_pages: "Gärtnerei Moser",
      organic_status: "in_conversion",
      backup: null,
    },
  ],
  ...overrides,
});

const labels = (overrides = {}) => ({
  marksOrganic: true,
  showsSellers: true,
  articleName: (name: string) => name.replace(" Zukauf", ""),
  shareSizeLabel: (size: string) => `size ${size}`,
  articleSizeLabel: (size: string) => `article ${size}`,
  unitLabel: (unit: string) => unit.toLowerCase(),
  format: (value: number, decimals: number) => value.toFixed(decimals),
  ...overrides,
});

describe("buildStationContentsCards", () => {
  it("marks organic and in-conversion articles where the farm is certified", () => {
    const [card] = buildStationContentsCards([share()], labels());

    expect(card!.lines.map((line) => [line.name, line.organicStatus])).toEqual([
      ["Bread", "organic"],
      ["Carrots", null],
      ["Leek", "in_conversion"],
    ]);
  });

  it("names a bought-in article as members read it, with its seller where the farm shows sellers", () => {
    const [shown] = buildStationContentsCards([share()], labels());
    const [hidden] = buildStationContentsCards(
      [share()],
      labels({ showsSellers: false }),
    );

    expect(shown!.lines[2]).toMatchObject({
      name: "Leek",
      sellerName: "Gärtnerei Moser",
    });
    expect(hidden!.lines[2]).toMatchObject({ name: "Leek", sellerName: "" });
  });

  it("gives an article's backup in the words and amounts of the articles, and nothing where none is planned", () => {
    const [card] = buildStationContentsCards([share()], labels());

    expect(card!.lines.map((line) => line.backup)).toEqual([
      null,
      {
        name: "Parsnips",
        sizeLabel: "article L",
        amount: "300",
        unit: "g",
        organicStatus: "organic",
      },
      null,
    ]);
    expect(card!.lines[1]).toMatchObject({ name: "Carrots", amount: "750", unit: "g" });
  });

  it("marks nothing organic where the farm has no control number", () => {
    const [card] = buildStationContentsCards(
      [share()],
      labels({ marksOrganic: false }),
    );

    expect(card!.lines.every((line) => line.organicStatus === null)).toBe(true);
    expect(card!.lines[1]!.backup!.organicStatus).toBeNull();
  });

  it("leaves out the size of a one-size share", () => {
    const [card] = buildStationContentsCards(
      [share({ size: "ONE_SIZE" })],
      labels(),
    );

    expect(card!.sizeLabel).toBe("");
  });

  it("names a share's size by its name where it has one, by its size otherwise", () => {
    const [named, unnamed, namedOneSize] = buildStationContentsCards(
      [
        share({ size_name: "Family box" }),
        share(),
        share({ size: "ONE_SIZE", size_name: "Bag" }),
      ],
      labels(),
    );

    expect(named!.sizeLabel).toBe("Family box");
    expect(unnamed!.sizeLabel).toBe("size M");
    expect(namedOneSize!.sizeLabel).toBe("Bag");
  });
});

describe("packing kind", () => {
  it.each([true, false])(
    "lays a share loose as its own size says (loose=%s), a past week's too",
    (flag) => {
      const [card] = buildStationContentsCards(
        [share({ is_packed_bulk: flag })],
        labels(),
      );

      expect(card!.loose).toBe(flag);
    },
  );

  it("is marked only where the farm packs both ways", () => {
    expect(marksPackingKind("MIXED")).toBe(true);
    expect(marksPackingKind("BOXES")).toBe(false);
    expect(marksPackingKind("BULK")).toBe(false);
  });
});
