/**
 * @vitest-environment node
 *
 * Lays the list documents out with the real react-pdf engine (Node's Blob has
 * ``arrayBuffer()``, jsdom's does not): a long list must flow onto more pages
 * rather than fail or get cut off, and every document must come out as a PDF.
 */
import { inflateSync } from "node:zlib";
import { Document, type DocumentProps, Page, Text, View, pdf } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import type { HarvestSheetRow } from "@features/commissioning/utils/harvestSheet";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The size labels are read through the hooks, which load the app's i18n
// setup; that touches ``document`` and has no place in Node.
vi.mock("@shared/i18n", () => ({
  default: { t: (key: string) => key, language: "de", on: () => {} },
}));

import { pageTexts, printedTexts } from "../../__tests__/pdfPageText";
import "../../registerFonts";
import CleaningListPDF from "../CleaningListPDF";
import HarvestingListPDF from "../HarvestingListPDF";
import { HeadedSection } from "../ListPDFSharedComponents";
import MarketMemberListPDF from "../MarketMemberListPDF";
import MarketOrderListPDF from "../MarketOrderListPDF";
import MarketPriceListPDF from "../MarketPriceListPDF";
import OrganicPurchasesPDF from "../OrganicPurchasesPDF";
import PurchaseListPDF from "../PurchaseListPDF";
import WashingListPDF from "../WashingListPDF";

const t = ((key: string) => key) as unknown as TFunction;

async function layout(document: ReactElement<DocumentProps>) {
  const blob = await pdf(document).toBlob();
  const text = Buffer.from(await blob.arrayBuffer()).toString("latin1");
  return {
    isPdf: text.startsWith("%PDF-"),
    pages: (text.match(/\/Type \/Page\b/g) ?? []).length,
  };
}

/** How many of the document's pages print any text: each page's content is
 *  a deflated stream, and only one that prints text shows a text operator.
 *  Only for documents in the standard fonts, which aren't embedded: an
 *  embedded font's deflated bytes could show the operator too. */
async function pagesWithText(document: ReactElement<DocumentProps>) {
  const blob = await pdf(document).toBlob();
  const bytes = Buffer.from(await blob.arrayBuffer());
  const raw = bytes.toString("latin1");
  let count = 0;
  for (const match of raw.matchAll(/stream\r?\n/g)) {
    const start = match.index + match[0].length;
    const content = bytes.subarray(start, raw.indexOf("endstream", start));
    try {
      if (/\bT[Jj]\b/.test(inflateSync(content).toString("latin1"))) count += 1;
    } catch {
      // Not deflated: a font or an image, no page's content.
    }
  }
  return count;
}

/** What the washing and cleaning lists print besides their rows. */
const tickListDay = {
  tenant: { name: "Farm", logoUrl: null },
  year: 2026,
  week: 12,
  dayName: "Tue",
  decimalChar: ",",
  t,
};

const washItems = (count: number) =>
  Array.from({ length: count }, (_, index) => ({
    id: index,
    computed_article_with_size: `Article ${index}`,
    computed_total_amount_text: `${index},50`,
    computed_unit_label: "kg",
    note: index % 3 === 0 ? "A longer note that has to wrap ".repeat(4) : "",
  }));

// A farm's market range: 384 PLUs in 17 product groups.
const marketGroups = Array.from({ length: 17 }, (_, group) => ({
  label: `${group + 1} Group ${group + 1}`,
  number: group + 1,
  name: `Group ${group + 1}`,
  rows: Array.from({ length: group < 10 ? 23 : 22 }, (_, index) => {
    const plu = group * 100 + index;
    return { id: String(plu), plu_number: plu, name: `Organic produce ${plu} DE/FR` };
  }),
}));

const farm = { name: "Farm", logoUrl: null };

/** ``rowsPerPlot`` rows on each plot, the first ones on none; every fifth
 *  note wraps over several lines. */
const harvestRows = (plots: number, rowsPerPlot: number): HarvestSheetRow[] =>
  Array.from({ length: plots * rowsPerPlot }, (_, index) => {
    const plot = Math.floor(index / rowsPerPlot);
    return {
      key: String(index),
      article: `Article ${index}`,
      unitLabel: "kg",
      shares: { amount: { whole: String(index), fraction: ",50" }, packagingUnits: "2,5" },
      resellers: index % 2 ? null : { amount: { whole: "4", fraction: ",00" }, packagingUnits: "" },
      amountPerPu: { whole: "5", fraction: ",00" },
      crate: "E1",
      note: index % 5 === 0 ? "A longer note that has to wrap ".repeat(3) : "",
      plot: plot === 0 ? "" : `Plot ${plot}`,
      bed: plot === 0 ? "" : String((index % rowsPerPlot) + 1),
    };
  });

describe("list PDF layout", () => {
  it("lays a short washing list out on one page", async () => {
    const result = await layout(
      <WashingListPDF data={washItems(3)} {...tickListDay} />,
    );
    expect(result).toEqual({ isPdf: true, pages: 1 });
  }, 30_000);

  it("flows a long cleaning list onto further pages", async () => {
    const result = await layout(
      <CleaningListPDF data={washItems(120)} {...tickListDay} />,
    );
    expect(result.isPdf).toBe(true);
    expect(result.pages).toBeGreaterThan(2);
  }, 30_000);

  it("lays a purchase list of a few articles out on one page", async () => {
    const result = await layout(
      <PurchaseListPDF
        rows={Array.from({ length: 12 }, (_, index) => ({
          key: String(index),
          article: `Article ${index}`,
          unitLabel: "kg",
          amountPerPu: { whole: "12", fraction: ",50" },
          packagingUnits: index % 4 ? { whole: "3", fraction: ",00" } : null,
          note: index % 3 ? "" : "A longer note that has to wrap ".repeat(3),
        }))}
        tenant={farm}
        year={2026}
        week={47}
        nextWeek={{ year: 2026, week: 48 }}
        supplier="Supplier"
        t={t}
      />,
    );
    expect(result).toEqual({ isPdf: true, pages: 1 });
  }, 30_000);

  const harvestingList = (plots: number, rowsPerPlot: number, showsResellers = true) => (
    <HarvestingListPDF
      rows={harvestRows(plots, rowsPerPlot)}
      variationsTotals={[{ id: 1, size: "M", totalQuantity: 30 }]}
      crates={[{ crate_name: "E1", quantity: 4 }]}
      showsResellers={showsResellers}
      tenant={{ name: "Farm", logoUrl: null }}
      year={2026}
      week={12}
      dayName="TUESDAY"
      t={t}
    />
  );

  it("moves a section to the next page rather than leave its repeated heading alone at a page's foot", async () => {
    // 30 pt left under the blank: room for the heading, not for a row too.
    const nearlyFullPage = (
      <Document>
        <Page size="A4">
          <View style={{ height: 812 }} />
          <HeadedSection room={40}>
            <View fixed style={{ height: 20 }}>
              <Text>Heading</Text>
            </View>
            {[1, 2, 3].map((row) => (
              <View key={row} wrap={false} style={{ height: 20 }}>
                <Text>{`Row ${row}`}</Text>
              </View>
            ))}
          </HeadedSection>
        </Page>
      </Document>
    );
    expect(await pagesWithText(nearlyFullPage)).toBe(1);
  }, 30_000);

  it("lays a short harvesting list out on one landscape page", async () => {
    expect(await layout(harvestingList(2, 2))).toEqual({ isPdf: true, pages: 1 });
  }, 30_000);

  it("lays a short harvesting list without resellers out on one landscape page too", async () => {
    expect(await layout(harvestingList(2, 2, false))).toEqual({ isPdf: true, pages: 1 });
  }, 30_000);

  it("flows a long harvesting list onto further pages", async () => {
    const result = await layout(harvestingList(8, 10));
    expect(result.isPdf).toBe(true);
    expect(result.pages).toBeGreaterThan(2);
  }, 30_000);

  it("keeps a market price list of 384 PLUs in 17 groups, their headings repeated, to 10 pages", async () => {
    const result = await layout(
      <MarketPriceListPDF
        tenant={farm}
        year={2026}
        week={47}
        subtitle="Changed prices only"
        t={t}
        groups={marketGroups.map((group) => ({
          ...group,
          rows: group.rows.map((row) => ({
            ...row,
            price_text: "12,90 €",
            unit_label: "kg",
            is_changed: row.plu_number % 9 === 0,
          })),
        }))}
      />,
    );
    expect(result.isPdf).toBe(true);
    expect(result.pages).toBeLessThanOrEqual(10);
  }, 30_000);

  it("keeps the order list of the same PLUs, with room to write, to 11 pages", async () => {
    const result = await layout(
      <MarketOrderListPDF
        tenant={farm}
        year={2026}
        week={47}
        subtitle="1 Group 1, 2 Group 2"
        t={t}
        groups={marketGroups.map((group) => ({
          ...group,
          rows: group.rows.map((row) => ({ ...row, unit_label: "kg", price_text: "12,90 €" })),
        }))}
      />,
    );
    expect(result.isPdf).toBe(true);
    expect(result.pages).toBeLessThanOrEqual(11);
  }, 30_000);

  it("keeps a member list of 300 members to 7 pages", async () => {
    const result = await layout(
      <MarketMemberListPDF
        tenant={farm}
        asOf="12.11.2026"
        t={t}
        members={Array.from({ length: 300 }, (_, index) => ({
          id: String(index),
          last_name: `Schwarzwälder-Müller ${index}`,
          first_name: "Maximilian",
          member_number: index + 1,
        }))}
      />,
    );
    expect(result.isPdf).toBe(true);
    expect(result.pages).toBeLessThanOrEqual(7);
  }, 30_000);

  const CERTIFICATE_NUMBER = "DE/ÖKO/006/0012345/2026/001";
  const organicPurchases = (count: number) => (
    <OrganicPurchasesPDF
      purchases={Array.from({ length: count }, (_, index) => ({
        key: String(index),
        week: "36/2026",
        article: `Article ${index}`,
        inConversion: index % 3 === 0,
        amount: "1.234,50",
        unit: "kg",
        supplier: "Supplier",
        controlNumber: "DE-ÖKO-006",
        certificateNumber: CERTIFICATE_NUMBER,
        certificateMissing: false,
      }))}
      tenant={farm}
      period="01.09.2026 – 30.09.2026"
      asOf="05.10.2026"
      decimalChar=","
      // A label as short as the real one, so that it stays on one line.
      t={((key: string) =>
        key === "resellers.certificates_pdf.certificate_number"
          ? "Certificate no."
          : key) as unknown as TFunction}
    />
  );

  it("flows a long list of organic purchases onto further pages, its column labels repeated", async () => {
    expect((await layout(organicPurchases(150))).isPdf).toBe(true);
    const pages = await pageTexts(organicPurchases(150));
    expect(pages.length).toBeGreaterThan(2);
    expect(pages[1]).toContain("certificate no.");
    expect(pages.at(-1)).toContain("article 149");
  }, 30_000);

  it("breaks a long certificate number after its own marks to keep it in its column", async () => {
    const texts = await printedTexts(organicPurchases(1));
    const number = texts.find(({ lines }) => lines.join("") === CERTIFICATE_NUMBER);
    expect(number?.lines.length).toBeGreaterThan(1);
    expect(number?.overflows).toBe(false);
  }, 30_000);
});
