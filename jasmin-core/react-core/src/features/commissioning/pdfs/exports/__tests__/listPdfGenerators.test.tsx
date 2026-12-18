/**
 * The list-PDF download buttons: each wrapper loads its own document on click
 * and hands it the props it needs, under the file name it was given.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { TFunction } from "i18next";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { rendered, downloadBlobMock, notifyMock } = vi.hoisted(() => ({
  rendered: { element: null as ReactElement | null },
  downloadBlobMock: vi.fn(),
  notifyMock: { error: vi.fn() },
}));

vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  pdf: (element: ReactElement) => {
    rendered.element = element;
    return { toBlob: async () => new Blob(["%PDF"]) };
  },
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  downloadBlob: downloadBlobMock,
  notify: notifyMock,
}));

import ArticleAmountTickListPDF from "../ArticleAmountTickListPDF";
import ArticleAmountTickListPDFGenerator from "../ArticleAmountTickListPDFGenerator";
import CleaningListPDFGenerator from "../CleaningListPDFGenerator";
import HarvestingListPDF from "../HarvestingListPDF";
import HarvestingListPDFGenerator from "../HarvestingListPDFGenerator";
import PurchaseListPDF from "../PurchaseListPDF";
import PurchaseListPDFGenerator from "../PurchaseListPDFGenerator";
import WashingListPDFGenerator from "../WashingListPDFGenerator";

const t = ((key: string) => key) as unknown as TFunction;

const items = [
  {
    id: 1,
    computed_article_with_size: "Carrots",
    computed_total_amount_text: "4,00",
    computed_unit_label: "kg",
  },
];

/** What the washing and cleaning lists print besides their rows. */
const tickListDay = {
  tenant: { name: "Farm", logoUrl: null },
  year: 2026,
  week: 12,
  dayName: "Tuesday",
  decimalChar: ",",
  t,
};

beforeEach(() => {
  rendered.element = null;
  downloadBlobMock.mockReset();
  notifyMock.error.mockReset();
});

async function clickDownload() {
  await userEvent.click(screen.getByRole("button", { name: /Download/ }));
  await waitFor(() => expect(downloadBlobMock).toHaveBeenCalled());
}

describe("ArticleAmountTickListPDFGenerator", () => {
  it("renders the tick list under the chosen title with its farm and day and downloads it under the file name", async () => {
    render(
      <ArticleAmountTickListPDFGenerator
        {...tickListDay}
        data={items}
        filename="washing-list-kw12"
        buttonText="Download"
        titleKey="commissioning.washing_list"
      />,
    );
    await clickDownload();

    expect(rendered.element!.type).toBe(ArticleAmountTickListPDF);
    expect(rendered.element!.props).toEqual({
      ...tickListDay,
      data: items,
      titleKey: "commissioning.washing_list",
    });
    expect(downloadBlobMock.mock.calls[0]![1]).toBe("washing-list-kw12.pdf");
    expect(notifyMock.error).not.toHaveBeenCalled();
  });

  it("keeps the button disabled without data", () => {
    render(
      <ArticleAmountTickListPDFGenerator
        {...tickListDay}
        data={null}
        filename="list"
        buttonText="Download"
        titleKey="commissioning.washing_list"
      />,
    );
    expect(screen.getByRole("button", { name: /Download/ })).toBeDisabled();
  });

  it("keeps the button disabled for an empty list", () => {
    render(
      <ArticleAmountTickListPDFGenerator
        {...tickListDay}
        data={[]}
        filename="list"
        buttonText="Download"
        titleKey="commissioning.washing_list"
      />,
    );
    expect(screen.getByRole("button", { name: /Download/ })).toBeDisabled();
  });
});

describe("WashingListPDFGenerator / CleaningListPDFGenerator", () => {
  it("the washing button prints under the washing list's title", async () => {
    render(
      <WashingListPDFGenerator
        {...tickListDay}
        data={items}
        filename="washing"
        buttonText="Download"
      />,
    );
    await clickDownload();
    expect(rendered.element!.props).toMatchObject({
      titleKey: "commissioning.washing_list",
    });
    expect(downloadBlobMock.mock.calls[0]![1]).toBe("washing.pdf");
  });

  it("the cleaning button prints under the cleaning list's title", async () => {
    render(
      <CleaningListPDFGenerator
        {...tickListDay}
        data={items}
        filename="cleaning"
        buttonText="Download"
      />,
    );
    await clickDownload();
    expect(rendered.element!.props).toMatchObject({
      titleKey: "commissioning.cleaning_list",
    });
    expect(downloadBlobMock.mock.calls[0]![1]).toBe("cleaning.pdf");
  });
});

describe("HarvestingListPDFGenerator", () => {
  const sheet = {
    rows: [
      {
        key: "carrots",
        article: "Carrots",
        unitLabel: "kg",
        shares: { amount: { whole: "25", fraction: ",00" }, packagingUnits: "2,5" },
        resellers: null,
        amountPerPu: { whole: "10", fraction: ",00" },
        crate: "E2",
        note: "",
        plot: "Field A",
        bed: "3",
      },
    ],
    variationsTotals: [{ id: 1, size: "M", totalQuantity: 20 }],
    crates: [{ crate_name: "E2", quantity: 3 }],
    showsResellers: true,
    tenant: { name: "Farm", logoUrl: null },
    year: 2026,
    week: 12,
    dayName: "TUESDAY",
    t,
  };

  it("renders the harvesting list with its rows, counts, farm and day and downloads it under the file name", async () => {
    render(
      <HarvestingListPDFGenerator
        {...sheet}
        filename="harvest-kw12"
        buttonText="Download"
      />,
    );
    await clickDownload();
    expect(rendered.element!.type).toBe(HarvestingListPDF);
    expect(rendered.element!.props).toEqual(sheet);
    expect(downloadBlobMock.mock.calls[0]![1]).toBe("harvest-kw12.pdf");
  });

  it("keeps the button disabled while there is nothing to harvest", () => {
    render(
      <HarvestingListPDFGenerator
        {...sheet}
        rows={[]}
        filename="harvest"
        buttonText="Download"
      />,
    );
    expect(screen.getByRole("button", { name: /Download/ })).toBeDisabled();
  });
});

describe("PurchaseListPDFGenerator", () => {
  const list = {
    rows: [
      {
        key: "pears",
        article: "Pears",
        unitLabel: "kg",
        amountPerPu: { whole: "12", fraction: ",50" },
        packagingUnits: { whole: "2", fraction: ",00" },
        note: "",
      },
    ],
    tenant: { name: "Farm", logoUrl: null },
    year: 2026,
    week: 49,
    nextWeek: { year: 2026, week: 50 },
    supplier: "Green Farm",
    t,
  };

  it("renders the purchase list with its rows, farm, weeks and supplier and downloads it under the file name", async () => {
    render(
      <PurchaseListPDFGenerator {...list} filename="purchase-kw49" buttonText="Download" />,
    );
    await clickDownload();
    expect(rendered.element!.type).toBe(PurchaseListPDF);
    expect(rendered.element!.props).toEqual(list);
    expect(downloadBlobMock.mock.calls[0]![1]).toBe("purchase-kw49.pdf");
  });

  it("keeps the button disabled while there is nothing to order", () => {
    render(
      <PurchaseListPDFGenerator {...list} rows={[]} filename="purchase" buttonText="Download" />,
    );
    expect(screen.getByRole("button", { name: /Download/ })).toBeDisabled();
  });
});
