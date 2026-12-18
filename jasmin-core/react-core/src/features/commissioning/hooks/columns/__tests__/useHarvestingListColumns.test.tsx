/**
 * useHarvestingListColumns: the office's grouped share/order columns, the
 * gardener's flat layout, their amount cells in the farm's number format at
 * the unit's precision, and what stays editable on which row and screen.
 */
import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  carrotRow,
  crates,
  newRow,
  radishRow,
} from "./useHarvestingListColumns.fixtures";
import {
  cellText,
  columnIds,
  findColumn,
  isDisabled,
  renderCell,
  titleText,
  type Column,
} from "./columnTestHelpers";

const translation = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
  i18n: { language: "de", changeLanguage: () => Promise.resolve() },
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => translation,
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const tenantState = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  return {
    useTenant: () =>
      makeUseTenantMock({
        getSetting: (key: string, defaultValue?: unknown) =>
          key in tenantState.settings ? tenantState.settings[key] : defaultValue,
      }),
  };
});

const shareArticleQueries = vi.hoisted(() => [] as unknown[]);

vi.mock("@features/commissioning/hooks/useShareArticles", () => ({
  useShareArticles: (filters: unknown) => {
    shareArticleQueries.push(filters);
    return { shareArticles: [], loading: false };
  },
}));

vi.mock("@features/commissioning/hooks/useCrates", async () => {
  const fixtures = await import("./useHarvestingListColumns.fixtures");
  return { useCrates: () => ({ crates: fixtures.crates }) };
});

import { useHarvestingListColumns } from "../useHarvestingListColumns";

type View = Parameters<typeof useHarvestingListColumns>[0];
const office: View = { isMobile: false, isGardenerView: false, showsResellers: true };
const gardener: View = { isMobile: false, isGardenerView: true, showsResellers: true };
const phone: View = { isMobile: true, isGardenerView: true, showsResellers: true };

const build = (view: View = office) =>
  renderHook(() => useHarvestingListColumns(view)).result.current;

const columnsFor = (view: View = office): Column[] => build(view).columns;

const groupChildren = (id: string, view: View = office): Column[] =>
  findColumn(columnsFor(view), id).children ?? [];

const shareAndOrder = (id: string): [Column, Column] => {
  const [share, order] = groupChildren(id);
  return [share!, order!];
};

beforeEach(() => {
  tenantState.settings = { show_size_column: true };
  shareArticleQueries.length = 0;
});

describe("useHarvestingListColumns office layout", () => {
  it("lists article, unit, size, the five amount groups, per-PU, crate and note", () => {
    expect(columnIds(columnsFor())).toEqual([
      "share_article_name",
      "unit",
      "size",
      "theoretical_harvest_amount",
      "computed_still_in_stock",
      "computed_to_harvest",
      "amount",
      "amount_harvesting_list",
      "amount_per_pu",
      "harvesting_crate_name",
      "note",
    ]);
  });

  it("splits every amount group into a share-content and an order-content column", () => {
    const children = (id: string) =>
      groupChildren(id).map((column) => column.dataIndex);

    expect(children("theoretical_harvest_amount")).toEqual([
      "theoretical_harvest_amount_share_content",
      "theoretical_harvest_amount_order_content",
    ]);
    expect(children("computed_still_in_stock")).toEqual([
      "computed_still_in_stock_share_content",
      "computed_still_in_stock_order_content",
    ]);
    expect(children("computed_to_harvest")).toEqual([
      "computed_to_harvest_share_content",
      "computed_to_harvest_order_content",
    ]);
    expect(children("amount")).toEqual([
      "amount_share_content",
      "amount_order_content",
    ]);
    expect(children("amount_harvesting_list")).toEqual([
      "computed_amount_combined_share_content",
      "computed_amount_combined_order_content",
    ]);
  });

  it("starts each group, and its share-content column, a new column group", () => {
    for (const id of [
      "theoretical_harvest_amount",
      "computed_still_in_stock",
      "computed_to_harvest",
      "amount",
      "amount_harvesting_list",
    ]) {
      const [share, order] = shareAndOrder(id);
      expect(findColumn(columnsFor(), id).className).toBe("column-group-start");
      expect(share.className).toBe("column-group-start");
      expect(order.className).toBeUndefined();
    }
  });

  it("titles the children share content and order content", () => {
    const [share, order] = shareAndOrder("computed_to_harvest");

    expect(titleText(share.title)).toBe("commissioning.title_share_content");
    expect(titleText(order.title)).toBe("commissioning.title_order_content");
  });

  it("lets the office edit only the additional harvest of the amount columns", () => {
    for (const id of [
      "theoretical_harvest_amount",
      "computed_still_in_stock",
      "computed_to_harvest",
    ]) {
      for (const child of groupChildren(id)) {
        expect(isDisabled(child, carrotRow)).toBe(true);
        expect(child.hideInModal).toBe(true);
      }
    }
    for (const child of groupChildren("amount_harvesting_list")) {
      expect(isDisabled(child, carrotRow)).toBe(true);
    }
    for (const child of groupChildren("amount")) {
      expect(child.inputType).toBe("negative_integer");
      expect(isDisabled(child, carrotRow)).toBe(false);
      expect(child.hideInModal).toBe(false);
    }
  });

  it("marks stock and to-harvest read-only, the others not", () => {
    const readOnly = (id: string) => groupChildren(id).map((c) => c.readOnly);

    expect(readOnly("computed_still_in_stock")).toEqual([true, true]);
    expect(readOnly("computed_to_harvest")).toEqual([true, true]);
    expect(readOnly("theoretical_harvest_amount")).toEqual([undefined, undefined]);
    expect(readOnly("amount")).toEqual([undefined, undefined]);
  });

  it("shows the unit and size", () => {
    const columns = columnsFor();

    expect(findColumn(columns, "unit").hidden).toBe(false);
    expect(findColumn(columns, "size").hidden).toBe(false);
  });

  it("hides the size on a farm without sizes", () => {
    tenantState.settings = {};

    expect(findColumn(columnsFor(), "size").hidden).toBe(true);
  });

  it.each(["share_article_name", "unit", "size"])(
    "lets %s be chosen on a new row only",
    (key) => {
      const column = findColumn(columnsFor(), key);

      expect(isDisabled(column, newRow)).toBe(false);
      expect(isDisabled(column, carrotRow)).toBe(true);
    },
  );

  it("reapplies the article's per-PU defaults when the unit changes", () => {
    expect(typeof findColumn(columnsFor(), "unit").onFieldChange).toBe(
      "function",
    );
  });

  it("offers active harvested fruit and vegetables only", () => {
    const column = findColumn(columnsFor(), "share_article_name");

    expect(shareArticleQueries.at(-1)).toEqual({
      is_harvest_share_article: "true",
      is_active: "true",
      is_purchased: "false",
    });
    expect(column.title).toBe("commissioning.vegetables_and_fruits");
  });

  it("shows the article name as stored in the office layout", () => {
    expect(findColumn(columnsFor(), "share_article_name").render).toBeUndefined();
  });

  it("offers the farm's crates for the harvesting crate, writing the crate id", () => {
    const column = findColumn(columnsFor(), "harvesting_crate_name");

    expect(column.options).toEqual(crates);
    expect(column.foreignKey).toEqual({
      valueField: "harvesting_crate",
      displayField: "harvesting_crate_name",
    });
  });

  it("lets the office edit the note", () => {
    expect(isDisabled(findColumn(columnsFor(), "note"), carrotRow)).toBe(false);
  });
});

describe("useHarvestingListColumns amount cells", () => {
  it("shows a kilo amount at two decimals in the farm's format", () => {
    const [share] = shareAndOrder("theoretical_harvest_amount");

    expect(cellText(share, "12.5", carrotRow)).toBe("12,50");
    expect(cellText(share, 1234.5, carrotRow)).toBe("1.234,50");
  });

  it("shows a bunch amount at one decimal", () => {
    const [share] = shareAndOrder("theoretical_harvest_amount");

    expect(cellText(share, 30, radishRow)).toBe("30,0");
  });

  it("shows an amount without a unit at two decimals", () => {
    const [share] = shareAndOrder("computed_to_harvest");

    expect(cellText(share, 4, { key: "x" })).toBe("4,00");
  });

  it("follows the farm's number locale", () => {
    tenantState.settings = { show_size_column: true, number_locale: "en-US" };
    const [share] = shareAndOrder("theoretical_harvest_amount");

    expect(cellText(share, 1234.5, carrotRow)).toBe("1,234.50");
  });

  it.each([0, null, undefined, "", "n/a"])(
    "leaves an amount of %s blank",
    (value) => {
      const [, order] = shareAndOrder("computed_still_in_stock");

      expect(cellText(order, value, carrotRow)).toBe("");
    },
  );

  it("colours share content and order content apart", () => {
    const [share, order] = shareAndOrder("computed_to_harvest");

    expect(
      renderCell(share, 9.5, carrotRow).querySelector("span"),
    ).toHaveClass("text-share-content");
    expect(
      renderCell(order, 4, carrotRow).querySelector("span"),
    ).toHaveClass("text-order-content");
    expect(
      renderCell(order, 4, carrotRow).querySelector("span"),
    ).not.toHaveClass("text-bold");
  });

  it("shows the additional harvest, in bold, from its own field", () => {
    const [share, order] = shareAndOrder("amount");

    const shareCell = renderCell(share, 2, carrotRow);
    expect(shareCell.textContent).toBe("2,25");
    expect(shareCell.querySelector("span")).toHaveClass(
      "text-share-content",
      "text-bold",
    );
    expect(cellText(order, null, carrotRow)).toBe("");
  });

  it("shows the harvesting-list amount with its PU count below", () => {
    const [share] = shareAndOrder("amount_harvesting_list");

    const cell = renderCell(share, undefined, carrotRow);

    expect(cell.textContent).toBe("12,00 kg1 PU");
    expect(cell.querySelector("br")).not.toBeNull();
  });

  it("shows the harvesting-list amount alone when there is no PU count", () => {
    const [, order] = shareAndOrder("amount_harvesting_list");

    const cell = renderCell(order, undefined, carrotRow);

    expect(cell.textContent).toBe("4,00 kg");
    expect(cell.querySelector("br")).toBeNull();
  });

  it("leaves the harvesting-list amount blank for a row without one", () => {
    const [share] = shareAndOrder("amount_harvesting_list");

    expect(cellText(share, undefined, radishRow)).toBe("");
  });

  it("colours the harvesting-list amounts by share and order content", () => {
    const [share, order] = shareAndOrder("amount_harvesting_list");

    const shareCell = renderCell(share, undefined, carrotRow).firstElementChild;
    const orderCell = renderCell(order, undefined, carrotRow).firstElementChild;

    expect(shareCell).toHaveClass("text-share-content");
    expect(orderCell).toHaveClass("text-order-content");
    expect((shareCell as HTMLElement).style.color).toBe("");
  });

  it("shows the per-PU hint, and nothing without one", () => {
    const column = findColumn(columnsFor(), "amount_per_pu");

    const cell = renderCell(column, undefined, carrotRow);
    expect(cell.textContent).toBe("12,00 kg/PU");
    expect(cell.firstElementChild).toHaveClass("text-hint-md");
    expect(renderCell(column, undefined, radishRow)).toBeEmptyDOMElement();
  });

  it("shows the note alone, without the plot or the bed", () => {
    const column = findColumn(columnsFor(), "note");

    expect(renderCell(column, carrotRow.note, carrotRow).textContent).toBe(
      "vom Feld 3",
    );
    expect(renderCell(column, null, radishRow)).toBeEmptyDOMElement();
  });

  it("adds the plot and the bed after the note where rows name them, each on its own", () => {
    const withBoth = { ...office, showsPlot: true, showsBed: true };
    expect(columnIds(columnsFor(withBoth)).slice(-3)).toEqual([
      "note",
      "forecast_plot_name",
      "forecast_bed_number",
    ]);
    expect(columnIds(columnsFor({ ...office, showsBed: true })).slice(-2)).toEqual([
      "note",
      "forecast_bed_number",
    ]);
    const plot = findColumn(columnsFor(withBoth), "forecast_plot_name");
    expect(cellText(plot, "Feld 3", carrotRow)).toBe("Feld 3");
    expect(isDisabled(plot, carrotRow)).toBe(true);
    expect(plot.hideInModal).toBe(true);
  });
});

describe("useHarvestingListColumns gardener and phone layouts", () => {
  it("shows the two harvesting-list amounts flat instead of the groups", () => {
    expect(columnIds(columnsFor(gardener))).toEqual([
      "share_article_name",
      "unit",
      "size",
      "amount_share_content_flat",
      "amount_order_content_flat",
      "amount_per_pu",
      "harvesting_crate_name",
      "note",
    ]);
  });

  it("titles the flat amounts by what they hold", () => {
    const columns = columnsFor(gardener);

    expect(titleText(findColumn(columns, "amount_share_content_flat").title)).toBe(
      "commissioning.amount_harvesting_list(commissioning.title_share_content)",
    );
    expect(findColumn(columns, "amount_share_content_flat").className).toBe(
      "column-group-start",
    );
    expect(
      findColumn(columns, "amount_order_content_flat").className,
    ).toBeUndefined();
  });

  it("shows a flat amount with its PU count, locked", () => {
    const column = findColumn(columnsFor(gardener), "amount_share_content_flat");

    expect(cellText(column, undefined, carrotRow)).toBe("12,00 kg1 PU");
    expect(isDisabled(column, carrotRow)).toBe(true);
  });

  it.each([
    ["gardener", gardener],
    ["phone", phone],
  ])("hides the unit and size on the %s screen", (_label, view) => {
    const columns = columnsFor(view);

    expect(findColumn(columns, "unit").hidden).toBe(true);
    expect(findColumn(columns, "size").hidden).toBe(true);
  });

  it("hides the office's grouped amounts on a phone in office layout", () => {
    const columns = columnsFor({ ...office, isMobile: true });

    for (const child of groupChildren("computed_to_harvest", {
      ...office,
      isMobile: true,
    })) {
      expect(child.hidden).toBe(true);
    }
    expect(findColumn(columns, "unit").hidden).toBe(true);
  });

  it.each([
    ["gardener", gardener],
    ["phone", phone],
  ])("locks the note on the %s screen", (_label, view) => {
    expect(isDisabled(findColumn(columnsFor(view), "note"), carrotRow)).toBe(
      true,
    );
  });

  it("names a plot only on the row that starts it", () => {
    const plot = findColumn(
      columnsFor({
        ...gardener,
        showsPlot: true,
        plotGroupFirstIds: new Set([carrotRow.id]),
      }),
      "forecast_plot_name",
    );

    expect(cellText(plot, "Feld 3", carrotRow)).toBe("Feld 3");
    expect(cellText(plot, "Feld 3", { ...carrotRow, id: "next" })).toBe("");
  });

  it("adds a size other than medium to the article name", () => {
    const column = findColumn(columnsFor(gardener), "share_article_name");

    expect(cellText(column, "Karotten", carrotRow)).toBe(
      "Karotten (commissioning.large)",
    );
  });

  it("shows the article name alone for a medium size or none", () => {
    const column = findColumn(columnsFor(gardener), "share_article_name");

    expect(cellText(column, "Radieschen", radishRow)).toBe("Radieschen");
    expect(cellText(column, "Radieschen", { key: "x" })).toBe("Radieschen");
  });
});

describe("useHarvestingListColumns on a farm that doesn't sell to resellers", () => {
  const withoutResellers: View = { ...office, showsResellers: false };

  const shareAmounts = [
    "theoretical_harvest_amount_share_content",
    "computed_still_in_stock_share_content",
    "computed_to_harvest_share_content",
    "amount_share_content",
    "computed_amount_combined_share_content",
  ];

  it("turns every amount group into its share-content column alone", () => {
    expect(columnIds(columnsFor(withoutResellers))).toEqual([
      "share_article_name",
      "unit",
      "size",
      ...shareAmounts,
      "amount_per_pu",
      "harvesting_crate_name",
      "note",
    ]);
  });

  it("titles each such column after its group and gives it the pair's width", () => {
    const columns = columnsFor(withoutResellers);

    expect(titleText(findColumn(columns, "computed_to_harvest_share_content").title)).toBe(
      "commissioning.to_harvest",
    );
    expect(findColumn(columns, "computed_to_harvest_share_content").width).toBe("9em");
    expect(
      titleText(findColumn(columns, "computed_amount_combined_share_content").title),
    ).toBe("commissioning.amount_harvesting_list");
    expect(findColumn(columns, "computed_amount_combined_share_content").width).toBe(
      "16em",
    );
  });

  it("keeps the additional harvest editable", () => {
    const column = findColumn(columnsFor(withoutResellers), "amount_share_content");

    expect(column.inputType).toBe("negative_integer");
    expect(isDisabled(column, carrotRow)).toBe(false);
  });

  it("shows only the share-content amount flat, without the share qualifier", () => {
    const columns = columnsFor({ ...gardener, showsResellers: false });

    expect(columnIds(columns)).toEqual([
      "share_article_name",
      "unit",
      "size",
      "amount_share_content_flat",
      "amount_per_pu",
      "harvesting_crate_name",
      "note",
    ]);
    expect(titleText(findColumn(columns, "amount_share_content_flat").title)).toBe(
      "commissioning.amount_harvesting_list",
    );
  });
});

// ``useRoles`` is real; a user without roles gets no edit arrows.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: [] } }),
}));
