/**
 * The deliveries card shows this week's delivery with its contents, and the
 * other weeks as rows: one per ordered share and week, the paused weeks among
 * them, an edit button on the coming ones and the earlier ones on request.
 */
import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import dayjs from "dayjs";
import type {
  DeliveryExceptionGap,
  ShareDelivery,
} from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return {
    useTenant: () => tenant,
    useDateFormat: () => ({
      mobileDateFormat: "DD.MM.",
      formatDate: (v: unknown, format?: string | null) =>
        v ? dayjs(v as dayjs.ConfigType).format(format || "DD.MM.YYYY") : null,
    }),
    useShareTypeVariationSizeOptions: () => ({
      getShareTypeVariationSizeLabel: (size: string, sizeName?: string | null) =>
        sizeName || size,
    }),
    useNumberFormat: () => ({
      format: (value: number, decimals: number) => value.toFixed(decimals),
    }),
    useUnitOptions: () => ({ getUnitLabel: (unit: string) => unit }),
    useTenantLanguageT: () => (key: string) => key,
    useOrganicGate: () => ({ enabled: false }),
    organicStatusLabel: () => "",
    organicStatusTagColor: () => undefined,
  };
});

import DeliveriesCard from "../DeliveriesCard";

const delivery = (over: Partial<ShareDelivery>): ShareDelivery =>
  ({
    id: "d",
    year: 2099,
    delivery_week: 10,
    delivery_day_number: 2,
    delivery_station_name: "Church lane",
    share_type_name: "Veg",
    share_type_variation_size: "L",
    share_type_variation_type: "physical",
    ordered_share_type_name: "Veg",
    ordered_variation_name: "L",
    ordered_variation_type: "physical",
    share_content: [],
    requires_optin: false,
    ...over,
  }) as unknown as ShareDelivery;

function renderCard(
  shareDeliveries: ShareDelivery[],
  exceptionGaps: DeliveryExceptionGap[] = [],
  onEditDelivery = vi.fn(),
  canEditDelivery?: (delivery: ShareDelivery) => boolean,
) {
  render(
    <DeliveriesCard
      shareDeliveries={shareDeliveries}
      loadState="loaded"
      onRetry={vi.fn()}
      exceptionGaps={exceptionGaps}
      currentYear={2099}
      currentWeek={10}
      onEditDelivery={onEditDelivery}
      canEditDelivery={canEditDelivery}
      onToggleOptin={vi.fn()}
      togglingOptinId={null}
    />,
  );
  return onEditDelivery;
}

describe("DeliveriesCard", () => {
  it("says so when the member has no deliveries", () => {
    renderCard([]);
    expect(screen.getByText("members.no_deliveries")).toBeInTheDocument();
  });

  it.each(["loading", "failed"] as const)(
    "doesn't say there are no deliveries while the load is %s",
    async (loadState) => {
      const onRetry = vi.fn();
      render(
        <DeliveriesCard
          shareDeliveries={[]}
          loadState={loadState}
          onRetry={onRetry}
          exceptionGaps={[]}
          currentYear={2099}
          currentWeek={10}
          onEditDelivery={vi.fn()}
          onToggleOptin={vi.fn()}
          togglingOptinId={null}
        />,
      );

      expect(screen.queryByText("members.no_deliveries")).not.toBeInTheDocument();
      if (loadState === "loading") {
        expect(screen.getByRole("status")).toHaveTextContent("common.loading");
        return;
      }
      expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
      expect(onRetry).toHaveBeenCalledTimes(1);
    },
  );

  it("shows this week's contents and lists only the other weeks as rows", () => {
    renderCard([
      delivery({
        id: "now",
        share_content: [
          { share_article_name: "Leek", amount: "2", unit: "pcs", size: "M" },
        ] as unknown as ShareDelivery["share_content"],
      }),
      delivery({ id: "next", delivery_week: 11 }),
    ]);

    expect(screen.getByText("members.this_week_heading")).toBeInTheDocument();
    expect(screen.getByText("Leek")).toBeInTheDocument();
    expect(screen.getByText("2 pcs")).toBeInTheDocument();
    // Only next week is a row, and it can be edited.
    expect(
      screen.getAllByRole("button", { name: "members.edit_delivery" }),
    ).toHaveLength(1);
  });

  it("counts the physical deliveries of one ordered share once and shows a paused week among them", () => {
    renderCard(
      [
        delivery({ id: "a", delivery_week: 11, share_type_variation_size: "S" }),
        delivery({ id: "b", delivery_week: 11, share_type_variation_size: "M" }),
        delivery({ id: "c", delivery_week: 13 }),
      ],
      [
        {
          year: 2099,
          delivery_week: 12,
          share_type_name: "Veg",
          share_type_variation_size: "L",
          note: "Holidays",
        } as unknown as DeliveryExceptionGap,
      ],
    );

    expect(
      screen.getAllByRole("button", { name: "members.edit_delivery" }),
    ).toHaveLength(2);
    expect(screen.getByText("members.pause_tag")).toBeInTheDocument();
    expect(screen.getByText(/Holidays/)).toBeInTheDocument();
  });

  it("names the sizes by their names where they have one, by their sizes otherwise", () => {
    renderCard(
      [
        // This week: a virtual family box packed as a named and an unnamed size.
        delivery({
          id: "now-s",
          share_type_variation_size: "S",
          share_type_variation_size_name: "Small box",
          ordered_variation_name: "XL",
          ordered_variation_size_name: "Family box",
          ordered_variation_type: "virtual",
        }),
        delivery({
          id: "now-m",
          share_type_variation_size: "M",
          share_type_variation_size_name: "",
          ordered_variation_name: "XL",
          ordered_variation_size_name: "Family box",
          ordered_variation_type: "virtual",
        }),
        delivery({ id: "named", delivery_week: 11, ordered_variation_size_name: "Big box" }),
        delivery({ id: "unnamed", delivery_week: 13, share_type_name: "Fruit", ordered_share_type_name: "Fruit" }),
      ],
      [
        {
          year: 2099,
          delivery_week: 12,
          share_type_name: "Veg",
          share_type_variation_size: "L",
          share_type_variation_size_name: "Big box",
          note: "",
        } as unknown as DeliveryExceptionGap,
      ],
    );

    expect(screen.getByText("Veg Family box")).toBeInTheDocument();
    expect(screen.getByText("Small box + M")).toBeInTheDocument();
    expect(screen.getAllByText(/Veg Big box/)).toHaveLength(2);
    expect(screen.getByText("Fruit L")).toBeInTheDocument();
  });

  it("shows earlier weeks on request, without an edit button", async () => {
    renderCard([delivery({ id: "old", delivery_week: 8 })]);

    expect(screen.queryByText(/commissioning\.KW 8/)).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByText("members.show_earlier"));
    expect(screen.getByText(/commissioning\.KW 8/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "members.edit_delivery" }),
    ).not.toBeInTheDocument();
  });

  it("offers the edit only on the coming deliveries the page allows", () => {
    renderCard(
      [
        delivery({ id: "changeable", delivery_week: 11 }),
        delivery({ id: "locked", delivery_week: 12 }),
      ],
      [],
      vi.fn(),
      (row) => row.id === "changeable",
    );

    expect(
      screen.getAllByRole("button", { name: "members.edit_delivery" }),
    ).toHaveLength(1);
  });

  it("opens the edit for a coming week's delivery", async () => {
    const onEdit = renderCard([delivery({ id: "next", delivery_week: 11 })]);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "members.edit_delivery" }));
    expect(onEdit).toHaveBeenCalledWith(
      expect.objectContaining({ id: "next" }),
    );
  });
});
