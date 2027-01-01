/**
 * The two sheets printed for a delivery station: the members' notice
 * (StationContentsPDF) and the pickup list (DeliveryStationDetailsPDF).
 */
import { render, screen, within } from "@testing-library/react";
import type { TFunction } from "i18next";
import { describe, expect, it, vi } from "vitest";

import type {
  PackingBoxesMatrixAddOn,
  PackingBoxesMatrixColumn,
} from "@shared/api/generated/models";
import type { StationContentsPage } from "@features/commissioning/utils/stationContents";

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

import { styleOf } from "@features/commissioning/pdfs/__tests__/pdfDomPrimitives";
import DeliveryStationDetailsPDF from "../DeliveryStationDetailsPDF";
import { pdfTheme } from "../pdfTheme";
import StationContentsPDF from "../StationContentsPDF";
import { StationDeliveryNotePage } from "../StationDeliveryNotePDF";

const t = ((key: string, options?: { count?: number }) =>
  options?.count === undefined
    ? key
    : `${key}:${options.count}`) as unknown as TFunction;

const TENANT = {
  name: "Green Acres",
  logoUrl: null,
  email: "office@example.test",
  phone: "+49 30 1234567",
};
const SHEET_DATE = { week: 41, weekday: "Tuesday", date: "06.10.2026" };

const textOf = (container: HTMLElement) => container.textContent ?? "";

/** The head shows the week large, with the weekday and date under it. */
function expectSheetDate() {
  expect(screen.getByText("commissioning.KW")).toBeInTheDocument();
  expect(screen.getByText("41")).toBeInTheDocument();
  expect(screen.getByText("Tuesday")).toBeInTheDocument();
  expect(screen.getByText("06.10.2026")).toBeInTheDocument();
}

// ── The members' notice ─────────────────────────────────────────────────────

const noticePage = (marksKind: boolean): StationContentsPage => ({
  key: "1-farm-shop",
  stationName: "Farm shop",
  sheetDate: SHEET_DATE,
  marksKind,
  organicControlNumber: "",
  cards: [
    {
      key: "var-veg-s",
      shareTypeName: "Vegetables",
      sizeLabel: "S",
      loose: false,
      lines: [
        {
          key: "carrots",
          name: "Carrots",
          sizeLabel: "",
          amount: "500",
          unit: "g",
          backup: null,
          note: "",
          sellerName: "",
          organicStatus: null,
        },
        {
          key: "leek",
          name: "Leek",
          sizeLabel: "large",
          amount: "2",
          unit: "pcs",
          backup: null,
          note: "The thin ones",
          sellerName: "",
          organicStatus: null,
        },
      ],
    },
    {
      key: "var-fruit",
      shareTypeName: "Fruit",
      sizeLabel: "",
      loose: true,
      lines: [
        {
          key: "apples",
          name: "Apples",
          sizeLabel: "",
          amount: "1,5",
          unit: "kg",
          backup: null,
          note: "",
          sellerName: "",
          organicStatus: null,
        },
      ],
    },
  ],
});

/** A card's outer view, found by its share type's name. */
function cardOf(container: HTMLElement, shareTypeName: string): HTMLElement {
  const card = Array.from(
    container.querySelectorAll<HTMLElement>("[data-wrap='false']"),
  ).find((element) => element.textContent?.includes(shareTypeName));
  if (!card) throw new Error(`No card for ${shareTypeName}`);
  return card;
}

describe("StationContentsPDF", () => {
  it("heads the page with the station and its day and prints a card per share with what one share holds", () => {
    const { container } = render(
      <StationContentsPDF pages={[noticePage(false)]} tenant={TENANT} t={t} />,
    );

    expect(
      screen.getByText("commissioning.station_contents.pill"),
    ).toBeInTheDocument();
    expect(screen.getByText("Farm shop")).toBeInTheDocument();
    expectSheetDate();
    const vegetables = cardOf(container, "Vegetables");
    expect(within(vegetables).getByText("S")).toBeInTheDocument();
    expect(
      within(vegetables).getByText(
        "commissioning.station_contents.article_count:2",
      ),
    ).toBeInTheDocument();
    expect(textOf(vegetables)).toContain("Carrots500g");
    expect(textOf(vegetables)).toContain("Leek · large");
    expect(within(vegetables).getByText("The thin ones")).toBeInTheDocument();
  });

  it("prints a size's name in the share type's type at most, smaller where a longer title needs the room", () => {
    // The article count stands under the title and takes its width too.
    const shortCounts = ((key: string) =>
      key.endsWith("article_count") ? "2 articles" : key) as unknown as TFunction;
    const named = (marksKind: boolean, shareTypeName: string, sizeLabel: string) => {
      const page = noticePage(marksKind);
      const { unmount } = render(
        <StationContentsPDF
          pages={[
            { ...page, cards: [{ ...page.cards[0]!, shareTypeName, sizeLabel }] },
          ]}
          tenant={TENANT}
          t={shortCounts}
        />,
      );
      const { fontSize, fontWeight } = styleOf(screen.getByText(sizeLabel));
      const title = styleOf(screen.getByText(shareTypeName)).fontSize;
      unmount();
      return { fontSize: Number(fontSize), fontWeight, title };
    };

    expect(named(false, "Vegetables", "S")).toMatchObject({ fontSize: 21, title: 12 });
    expect(named(false, "Vegetables", "Familienkiste")).toEqual({
      fontSize: 12,
      fontWeight: 700,
      title: 12,
    });
    const squeezed = named(true, "Milchprodukteauswahl", "mittelmittelmittel");
    expect(squeezed.fontSize).toBeLessThan(12);
    expect(squeezed.fontSize).toBeGreaterThanOrEqual(6);
    expect(squeezed.title).toBe(12);
  });

  it("heads a boxed share with a solid green rule and a loose one with a dashed one, on no filled band", () => {
    const { container } = render(
      <StationContentsPDF pages={[noticePage(false)]} tenant={TENANT} t={t} />,
    );

    const head = (shareTypeName: string) =>
      styleOf(cardOf(container, shareTypeName).firstElementChild);
    expect(head("Vegetables")).toMatchObject({
      borderBottomColor: pdfTheme.colors.sheet.accent,
      borderBottomStyle: "solid",
    });
    expect(head("Fruit").borderBottomStyle).toBe("dashed");
    expect(head("Vegetables").backgroundColor).toBeUndefined();
    expect(head("Fruit").backgroundColor).toBeUndefined();
  });

  it("says boxed or loose only when the page marks it", () => {
    const { container, rerender } = render(
      <StationContentsPDF pages={[noticePage(false)]} tenant={TENANT} t={t} />,
    );
    expect(textOf(container)).not.toContain(
      "commissioning.station_contents.in_box",
    );
    expect(textOf(container)).not.toContain(
      "commissioning.station_contents.take_yourself",
    );

    rerender(
      <StationContentsPDF pages={[noticePage(true)]} tenant={TENANT} t={t} />,
    );

    // The legend explains both kinds, each after the rule its cards are
    // headed with; each card carries its own.
    const legendRules = Array.from(
      container.querySelectorAll("[data-pdf='view']"),
    )
      .map((view) => styleOf(view).borderTopStyle)
      .filter(Boolean);
    expect(legendRules).toEqual(["solid", "dashed"]);
    expect(
      screen.getByText("commissioning.station_contents.in_box_hint", {
        exact: false,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("commissioning.station_contents.take_yourself_hint", {
        exact: false,
      }),
    ).toBeInTheDocument();
    expect(
      within(cardOf(container, "Vegetables")).getByText(
        "commissioning.station_contents.in_box",
      ),
    ).toBeInTheDocument();
    // A word in green capitals, with no icon and no filled band to print.
    const looseLabel = within(cardOf(container, "Fruit")).getByText(
      "commissioning.station_contents.take_yourself",
    );
    expect(styleOf(looseLabel).color).toBe(pdfTheme.colors.sheet.accent);
    expect(styleOf(looseLabel).backgroundColor).toBeUndefined();
  });

  it("puts a square to tick before each line of a loose share, without marking it loose when every share is", () => {
    const everythingLoose = {
      ...noticePage(false),
      cards: noticePage(false).cards.map((card) => ({ ...card, loose: true })),
    };
    const { container } = render(
      <StationContentsPDF pages={[everythingLoose]} tenant={TENANT} t={t} />,
    );

    const ticks = (card: HTMLElement) =>
      Array.from(card.querySelectorAll("[data-pdf='view']")).filter(
        (view) =>
          styleOf(view).borderColor === pdfTheme.colors.sheet.tick &&
          styleOf(view).width === 10.5,
      );
    expect(ticks(cardOf(container, "Vegetables"))).toHaveLength(2);
    expect(ticks(cardOf(container, "Fruit"))).toHaveLength(1);
    expect(textOf(container)).not.toContain(
      "commissioning.station_contents.take_yourself",
    );
  });

  it("tags organic articles and names the control number below the cards", () => {
    const certified = {
      ...noticePage(false),
      organicControlNumber: "DE-ÖKO-123",
      cards: noticePage(false).cards.map((card) => ({
        ...card,
        lines: card.lines.map((line) =>
          line.name === "Leek"
            ? { ...line, organicStatus: "organic" as const }
            : line,
        ),
      })),
    };
    const { container } = render(
      <StationContentsPDF pages={[certified]} tenant={TENANT} t={t} />,
    );

    expect(textOf(cardOf(container, "Vegetables"))).toContain(
      "Leek · large  commissioning.organic.organic",
    );
    // The note names the mark as the cards print it, then what it means.
    const note = screen.getByText(
      "commissioning.organic.organic_footer, DE-ÖKO-123",
    ).parentElement!;
    expect(note.textContent).toBe(
      "commissioning.organic.organiccommissioning.organic.organic_footer, DE-ÖKO-123",
    );
    expect(textOf(container)).not.toContain(
      "commissioning.organic.in_conversion_footer",
    );
  });

  it("names the seller of a bought-in article in brackets", () => {
    const withSeller = {
      ...noticePage(false),
      cards: noticePage(false).cards.map((card) => ({
        ...card,
        lines: card.lines.map((line) =>
          line.name === "Apples"
            ? { ...line, sellerName: "Obsthof Huber" }
            : line,
        ),
      })),
    };
    const { container } = render(
      <StationContentsPDF pages={[withSeller]} tenant={TENANT} t={t} />,
    );

    expect(textOf(cardOf(container, "Fruit"))).toContain(
      "Apples (Obsthof Huber)",
    );
  });

  it("names an article's backup in a quieter line under it, not as one more article", () => {
    const page = noticePage(false);
    const withBackups = {
      ...page,
      cards: page.cards.map((card) => ({
        ...card,
        loose: true,
        lines: card.lines.map((line) => ({
          ...line,
          backup:
            line.name === "Carrots"
              ? {
                  name: "Parsnips",
                  sizeLabel: "large",
                  amount: "300",
                  unit: "g",
                  organicStatus: null,
                }
              : line.name === "Leek"
                ? {
                    name: "Kohlrabi",
                    sizeLabel: "",
                    amount: "1",
                    unit: "",
                    organicStatus: null,
                  }
                : null,
        })),
      })),
    };
    const { container } = render(
      <StationContentsPDF pages={[withBackups]} tenant={TENANT} t={t} />,
    );

    const vegetables = cardOf(container, "Vegetables");
    const backup = within(vegetables).getByText(
      "commissioning.station_contents.backup: Parsnips · large, 300 g",
    );
    expect(Number(styleOf(backup).fontSize)).toBeLessThan(
      Number(styleOf(within(vegetables).getByText("Carrots")).fontSize),
    );
    expect(textOf(backup.parentElement!)).toMatch(/^Carrots/);
    expect(
      within(vegetables).getByText(
        "commissioning.station_contents.backup: Kohlrabi, 1",
      ),
    ).toBeInTheDocument();
    expect(
      within(vegetables).getByText(
        "commissioning.station_contents.article_count:2",
      ),
    ).toBeInTheDocument();
    expect(textOf(cardOf(container, "Fruit"))).not.toContain(
      "commissioning.station_contents.backup",
    );
  });

  it("tags an organic backup and explains the mark though no planned article carries it", () => {
    const page = noticePage(false);
    const withOrganicBackup = {
      ...page,
      organicControlNumber: "DE-ÖKO-123",
      cards: page.cards.map((card) => ({
        ...card,
        lines: card.lines.map((line) => ({
          ...line,
          backup:
            line.name === "Carrots"
              ? {
                  name: "Parsnips",
                  sizeLabel: "",
                  amount: "300",
                  unit: "g",
                  organicStatus: "organic" as const,
                }
              : null,
        })),
      })),
    };
    const { container } = render(
      <StationContentsPDF pages={[withOrganicBackup]} tenant={TENANT} t={t} />,
    );

    expect(textOf(cardOf(container, "Vegetables"))).toMatch(
      /backup: Parsnips, 300\sg {2}commissioning\.organic\.organic/,
    );
    expect(
      screen.getByText("commissioning.organic.organic_footer, DE-ÖKO-123"),
    ).toBeInTheDocument();
  });

  it("names no control number on a page without organic articles", () => {
    const { container } = render(
      <StationContentsPDF
        pages={[{ ...noticePage(false), organicControlNumber: "DE-ÖKO-123" }]}
        tenant={TENANT}
        t={t}
      />,
    );

    expect(textOf(container)).not.toContain("DE-ÖKO-123");
  });

  it("asks members to report what is missing, but only with a way to reach the farm", () => {
    const { rerender } = render(
      <StationContentsPDF pages={[noticePage(false)]} tenant={TENANT} t={t} />,
    );
    expect(
      screen.getByText("commissioning.station_contents.missing"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("+49 30 1234567 · office@example.test", {
        exact: false,
      }),
    ).toBeInTheDocument();

    rerender(
      <StationContentsPDF
        pages={[noticePage(false)]}
        tenant={{ ...TENANT, email: "", phone: "" }}
        t={t}
      />,
    );
    expect(
      screen.queryByText("commissioning.station_contents.missing"),
    ).not.toBeInTheDocument();
  });
});

// ── The pickup list ─────────────────────────────────────────────────────────

const HONEY: PackingBoxesMatrixAddOn = {
  variation_id: "var-honey",
  size: "ONE_SIZE",
  size_name: "",
  sort_order: 1,
  share_type_id: "st-honey",
  share_type_short_name: "Honey",
  share_type_sort_index: 0,
  is_packed_bulk: false,
};

const vegetableColumn = (
  size: string,
  count: number,
  { loose = false, addOns = [] as PackingBoxesMatrixAddOn[] } = {},
): PackingBoxesMatrixColumn => ({
  key: `combo_veg-${size}|${addOns.map((addOn) => addOn.variation_id).join("-")}`,
  base_variation_id: `veg-${size}`,
  base_size: size,
  base_size_name: "",
  base_sort_order: 1,
  base_share_type_id: "st-veg",
  base_share_type_name: "Vegetables",
  base_share_type_short_name: "Veg",
  base_share_type_sort_index: 0,
  base_is_packed_bulk: loose,
  add_ons: addOns,
  count,
});

const SMALL = vegetableColumn("S", 2);
const MEDIUM_HONEY = vegetableColumn("M", 1, { addOns: [HONEY] });
const LARGE_LOOSE = vegetableColumn("L", 1, { loose: true });

const pickupPage = {
  stationName: "Farm shop",
  sheetDate: SHEET_DATE,
  columns: [SMALL, MEDIUM_HONEY, LARGE_LOOSE],
  rows: [
    { id: "ana", name: "Ana Example", [SMALL.key]: 1 },
    { id: "anton", name: "Anton Muster", [MEDIUM_HONEY.key]: 1 },
    { id: "bea", name: "Bea Beispiel", [SMALL.key]: 1, [LARGE_LOOSE.key]: 1 },
  ],
};

/** Each member's row as printed: name, boxes per column. */
const memberRows = (container: HTMLElement) =>
  Array.from(
    container.querySelectorAll<HTMLElement>("[data-wrap='false']"),
  ).map((row) =>
    Array.from(row.querySelectorAll("[data-pdf='text']")).map(
      (cell) => cell.textContent ?? "",
    ),
  );

function renderPickupList(packingMode: "BOXES" | "BULK" | "MIXED" = "BOXES") {
  return render(
    <DeliveryStationDetailsPDF
      pages={[pickupPage]}
      packingMode={packingMode}
      tenant={TENANT}
      t={t}
    />,
  );
}

describe("DeliveryStationDetailsPDF", () => {
  it("heads the page with the station and its day and prints each member's boxes", () => {
    const { container } = renderPickupList();

    expect(
      screen.getByText("commissioning.pickup_sheet.pill"),
    ).toBeInTheDocument();
    expect(screen.getByText("Farm shop")).toBeInTheDocument();
    expectSheetDate();
    expect(memberRows(container)).toEqual([
      ["Ana Example", "1", "", ""],
      ["Anton Muster", "", "1", ""],
      ["Bea Beispiel", "1", "", "1"],
      // The boxes of each combination at the station.
      ["commissioning.pickup_sheet.total", "2", "1", "1"],
    ]);
  });

  it("numbers a station's pages after the station's name", () => {
    renderPickupList();
    expect(
      screen.getByText("Farm shop · common.page 1 common.of 2"),
    ).toBeInTheDocument();
  });

  it("numbers the pages even where the farm gives no contact", () => {
    const { container } = render(
      <DeliveryStationDetailsPDF
        pages={[pickupPage]}
        packingMode="BOXES"
        tenant={{ ...TENANT, email: "", phone: "" }}
        t={t}
      />,
    );

    expect(textOf(container)).toContain("Farm shop · common.page 1 common.of 2");
    expect(textOf(container)).not.toContain(
      "commissioning.pickup_sheet.missing",
    );
  });

  it("labels each column with its size and add-ons under its share type's name, the share type's first column set off", () => {
    const { container } = renderPickupList();

    const header = Array.from(
      container.querySelectorAll<HTMLElement>("[data-fixed='true']"),
    )[1]!;
    expect(within(header).getByText("commissioning.S")).toBeInTheDocument();
    expect(within(header).getByText("commissioning.M")).toBeInTheDocument();
    // An add-on in one size shows no size.
    expect(within(header).getByText("+ Honey")).toBeInTheDocument();
    expect(within(container).getByText("Veg")).toBeInTheDocument();
    const columnOf = (size: string) =>
      within(header).getByText(size).closest("[data-pdf='view']");
    expect(styleOf(columnOf("commissioning.S")).borderLeftColor).toBe(
      pdfTheme.colors.sheet.groupRule,
    );
    expect(styleOf(columnOf("commissioning.M")).borderLeftColor).toBe(
      pdfTheme.colors.sheet.guide,
    );
  });

  it("labels a column with its size's name where it has one, a named add-on in one size too", () => {
    const named = {
      ...vegetableColumn("M", 1, {
        addOns: [{ ...HONEY, size_name: "Jar" }],
      }),
      base_size_name: "Family box",
    };
    const { container } = render(
      <DeliveryStationDetailsPDF
        pages={[
          {
            ...pickupPage,
            columns: [SMALL, named],
            rows: [{ id: "ana", name: "Ana Example", [named.key]: 1 }],
          },
        ]}
        packingMode="BOXES"
        tenant={TENANT}
        t={t}
      />,
    );

    const header = Array.from(
      container.querySelectorAll<HTMLElement>("[data-fixed='true']"),
    )[1]!;
    const code = within(header).getByText("commissioning.S");
    const name = within(header).getByText("Family box");
    expect(within(header).getByText("+ Honey Jar")).toBeInTheDocument();
    // The name is smaller than the code, its column as wide.
    expect(styleOf(code).fontSize).toBe(15);
    expect(Number(styleOf(name).fontSize)).toBeLessThanOrEqual(10);
    const [, codeColumn, nameColumn] = Array.from(header.children);
    expect(codeColumn).toContainElement(code);
    expect(nameColumn).toContainElement(name);
    expect(styleOf(nameColumn!).width).toBe(styleOf(codeColumn!).width);
  });

  it("counts a combination without a base as loose when all its add-ons are", () => {
    const breadOnly: PackingBoxesMatrixColumn = {
      ...vegetableColumn("S", 1),
      key: "combo_none|bread",
      base_variation_id: null,
      base_size: "",
      base_share_type_id: null,
      base_share_type_short_name: "",
      add_ons: [
        {
          ...HONEY,
          variation_id: "bread",
          share_type_short_name: "Bread",
          is_packed_bulk: true,
        },
      ],
    };
    render(
      <DeliveryStationDetailsPDF
        pages={[
          {
            ...pickupPage,
            columns: [SMALL, breadOnly],
            rows: [{ id: "ana", name: "Ana Example", [breadOnly.key]: 1 }],
          },
        ]}
        packingMode="MIXED"
        tenant={TENANT}
        t={t}
      />,
    );

    expect(
      screen.getAllByText("commissioning.pickup_sheet.box_chip"),
    ).toHaveLength(1);
    expect(
      screen.getAllByText("commissioning.pickup_sheet.loose_chip"),
    ).toHaveLength(1);
    expect(screen.getByText("+ Bread")).toBeInTheDocument();
  });

  it("prints no delivery note unless the farm asks for one", () => {
    const { container } = renderPickupList();

    expect(container.querySelectorAll("[data-pdf='page']")).toHaveLength(1);
    expect(textOf(container)).not.toContain(
      "commissioning.station_delivery_note.title",
    );
  });

  it("gives a station that gets only loose goods no delivery note", () => {
    const { container } = render(
      <DeliveryStationDetailsPDF
        pages={[
          {
            ...pickupPage,
            columns: [LARGE_LOOSE],
            rows: [{ id: "bea", name: "Bea Beispiel", [LARGE_LOOSE.key]: 1 }],
          },
        ]}
        packingMode="BULK"
        tenant={TENANT}
        deliveryNote={{ sender: ["Green Acres"], organicControlNumber: "", crateNameOfVariation: {} }}
        t={t}
      />,
    );

    expect(container.querySelectorAll("[data-pdf='page']")).toHaveLength(1);
    expect(textOf(container)).not.toContain("commissioning.station_delivery_note.title");
  });

  it("puts each station's delivery note in front of its list: who sends what to whom, its shares, crates and room to sign", () => {
    const { container } = render(
      <DeliveryStationDetailsPDF
        pages={[{ ...pickupPage, recipient: ["Farm shop GmbH", "Main St 1", "04109 Leipzig"] }]}
        packingMode="MIXED"
        tenant={TENANT}
        deliveryNote={{
          sender: ["Green Acres", "Field Road 2", "04103 Leipzig"],
          organicControlNumber: "DE-ÖKO-006",
          crateNameOfVariation: { "veg-S": "E2", "veg-M": "Large crate" },
        }}
        t={t}
      />,
    );

    const pages = Array.from(
      container.querySelectorAll<HTMLElement>("[data-pdf='page']"),
    );
    const note = pages[0]!;
    const list = pages[1]!;
    expect(within(list).getByText("commissioning.pickup_sheet.pill")).toBeInTheDocument();
    const noteText = textOf(note);
    expect(noteText).toContain("commissioning.station_delivery_note.title");
    expect(noteText).toContain("Field Road 2");
    expect(noteText).toContain("Farm shop GmbH");
    expect(noteText).toContain("04109 Leipzig");
    expect(
      within(note).getByText("commissioning.station_delivery_note.organic_control_number: DE-ÖKO-006"),
    ).toBeInTheDocument();
    expect(
      within(note).getByText("commissioning.station_delivery_note.received"),
    ).toBeInTheDocument();
    // The loose large share is on the list, not on the note.
    expect(memberRows(note)).toEqual([
      ["Vegetables commissioning.S", "2"],
      ["Vegetables commissioning.M + Honey", "1"],
      ["commissioning.station_delivery_note.total", "3"],
      [
        "commissioning.station_delivery_note.crates",
        "commissioning.station_delivery_note.crate",
        "commissioning.station_delivery_note.delivered",
        "commissioning.station_delivery_note.returned",
        "E2",
        "2",
        "Large crate",
        "1",
      ],
      [
        "commissioning.station_delivery_note.received",
        "commissioning.station_delivery_note.date",
      ],
    ]);
  });

  it("says which columns are boxes and which loose only when the farm packs both ways", () => {
    const { container, unmount } = renderPickupList("BOXES");
    expect(textOf(container)).not.toContain(
      "commissioning.pickup_sheet.box_hint",
    );
    expect(textOf(container)).not.toContain(
      "commissioning.pickup_sheet.loose_chip",
    );
    unmount();

    renderPickupList("MIXED");

    expect(
      screen.getByText("commissioning.pickup_sheet.box_hint", { exact: false }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("commissioning.pickup_sheet.loose_hint", {
        exact: false,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText("commissioning.pickup_sheet.box_chip"),
    ).toHaveLength(2);
    expect(
      screen.getAllByText("commissioning.pickup_sheet.loose_chip"),
    ).toHaveLength(1);
  });
});

describe("StationDeliveryNotePage", () => {
  it("names each box by its size's name where it has one, by its size otherwise", () => {
    const named = { ...vegetableColumn("M", 1), base_size_name: "Family box" };
    render(
      <StationDeliveryNotePage
        stationName="Farm shop"
        recipient={[]}
        sheetDate={SHEET_DATE}
        boxes={[SMALL, named]}
        details={{ sender: ["Green Acres"], organicControlNumber: "", crateNameOfVariation: {} }}
        tenant={TENANT}
        t={t}
      />,
    );

    // Both have the page's width, and print in the same type.
    for (const label of ["Vegetables commissioning.S", "Vegetables Family box"]) {
      expect(styleOf(screen.getByText(label))).toMatchObject({ fontSize: 11.25, flex: 1 });
    }
  });
});
