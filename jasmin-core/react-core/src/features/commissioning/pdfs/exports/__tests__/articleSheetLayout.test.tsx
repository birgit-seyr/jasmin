/**
 * @vitest-environment node
 *
 * Lays the team's lists of a day out with the real react-pdf engine and its
 * fonts: a short list fits one page, a long one runs onto further pages
 * rather than failing or getting cut off. That the column labels repeat on
 * those pages, the DOM tests read off their ``fixed`` flag.
 */
import { type DocumentProps, pdf } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import type { CommissioningListResellersEntry } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The resellers' list reads its labels through the hooks barrel, which loads
// the app's i18n setup; that touches ``document`` and has no place in Node.
vi.mock("@shared/i18n", () => ({
  default: { t: (key: string) => key, language: "de", on: () => {} },
}));

import "../../registerFonts";
import CommissioningListPackingPDF from "../CommissioningListPackingPDF";
import CommissioningListResellersPDF from "../CommissioningListResellersPDF";
import PackingListBulkPDF from "../PackingListBulkPDF";
import WashingListPDF from "../WashingListPDF";

const t = ((key: string) => key) as unknown as TFunction;

const DAY = {
  tenant: { name: "Green Acres", logoUrl: null },
  year: 2026,
  week: 41,
  dayName: "TUESDAY",
};

async function layout(document: ReactElement<DocumentProps>) {
  const blob = await pdf(document).toBlob();
  const text = Buffer.from(await blob.arrayBuffer()).toString("latin1");
  return {
    isPdf: text.startsWith("%PDF-"),
    pages: (text.match(/\/Type \/Page\b/g) ?? []).length,
  };
}

/** Every fourth note wraps over several lines. */
const note = (index: number) =>
  index % 4 === 0 ? "A longer note that has to wrap ".repeat(3) : "";

const packingGroups = (groups: number, rowsPerGroup: number) =>
  Array.from({ length: groups }, (_, group) => ({
    label: `Share option ${group}`,
    rows: Array.from({ length: rowsPerGroup }, (_, index) => ({
      id: `${group}-${index}`,
      share_article_name: `Article ${index}`,
      unit_label: "kg",
      size_label: index % 3 ? "" : "small",
      total_amount_text: `${index * 7},50`,
    })),
  }));

const bulkPage = (station: string, rows: number) => ({
  deliveryStationName: station,
  data: Array.from({ length: rows }, (_, index) => ({
    id: index,
    share_article_name: `Article ${index}`,
    unit_label: "kg",
    size_label: "medium",
    total_amount_text: `${index},30`,
    note: note(index),
    // Every other article has a backup under it.
    backups:
      index % 2
        ? [
            {
              share_article_name: `Backup ${index}`,
              unit: "KG",
              size: "M",
              unit_label: "kg",
              size_label: "medium",
              total_amount_text: `${index},10`,
            },
          ]
        : [],
  })),
});

const reseller = (name: string, lines: number) =>
  ({
    id: name,
    name,
    order: {
      contents: Array.from({ length: lines }, (_, index) => ({
        id: `${name}-${index}`,
        share_article_id: `article-${index}`,
        share_article_name: `Article ${index}`,
        organic_status: null,
        amount: 10 + index,
        amount_per_pu: 2.5,
        size: "M",
        unit: "KG",
        sort: null,
        note: note(index),
      })),
    },
  }) as unknown as CommissioningListResellersEntry;

describe("article sheet layout", () => {
  it("lays a short washing list out on one page and a long one onto further pages", async () => {
    const items = (count: number) =>
      Array.from({ length: count }, (_, index) => ({
        id: index,
        computed_article_with_size: `Article ${index}`,
        computed_total_amount_text: index % 5 ? `${index},50` : "",
        computed_unit_label: "kg",
        note: note(index),
      }));
    expect(
      await layout(<WashingListPDF {...DAY} data={items(6)} decimalChar="," t={t} />),
    ).toEqual({ isPdf: true, pages: 1 });
    const long = await layout(
      <WashingListPDF {...DAY} data={items(90)} decimalChar="," t={t} />,
    );
    expect(long.isPdf).toBe(true);
    expect(long.pages).toBeGreaterThan(2);
  }, 30_000);

  it("lays a short packing list out on one page and runs long groups onto further pages", async () => {
    const list = (groups: number, rows: number) => (
      <CommissioningListPackingPDF
        {...DAY}
        groups={packingGroups(groups, rows)}
        decimalChar=","
        showSize
        t={t}
      />
    );
    expect(await layout(list(2, 5))).toEqual({ isPdf: true, pages: 1 });
    const long = await layout(list(3, 30));
    expect(long.isPdf).toBe(true);
    expect(long.pages).toBeGreaterThan(2);
  }, 30_000);

  it("lays the resellers' short orders out on one page and long ones onto further pages", async () => {
    const list = (resellers: number, lines: number) => (
      <CommissioningListResellersPDF
        {...DAY}
        data={Array.from({ length: resellers }, (_, index) =>
          reseller(`Reseller ${index}`, lines),
        )}
        t={t}
      />
    );
    expect(await layout(list(2, 4))).toEqual({ isPdf: true, pages: 1 });
    const long = await layout(list(4, 25));
    expect(long.isPdf).toBe(true);
    expect(long.pages).toBeGreaterThan(2);
  }, 30_000);

  it("starts each station's loose list on a page of its own and runs a long one onto further pages", async () => {
    const list = (pages: ReturnType<typeof bulkPage>[]) => (
      <PackingListBulkPDF {...DAY} pages={pages} decimalChar="," showSize t={t} />
    );
    expect(await layout(list([bulkPage("Farm shop", 3)]))).toEqual({
      isPdf: true,
      pages: 1,
    });
    const day = await layout(list([bulkPage("Farm shop", 3), bulkPage("Market", 70)]));
    expect(day.isPdf).toBe(true);
    expect(day.pages).toBeGreaterThanOrEqual(3);
  }, 30_000);
});
