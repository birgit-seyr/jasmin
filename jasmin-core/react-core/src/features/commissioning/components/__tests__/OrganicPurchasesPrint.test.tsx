/**
 * OrganicPurchasesPrint: the button and range dialog behind the PDF of the
 * organic purchases for the organic inspection. The dialog and the hooks run;
 * the PDF renderer records the document's props instead of drawing it, and the
 * download is recorded, not saved.
 *
 * The clock is frozen on Tuesday 6 October 2026.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key),
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { farm, auth, purchasesList, printed, saved, notify } = vi.hoisted(() => ({
  farm: {
    record: { organic_control_number: "DE-ÖKO-100" },
    settings: {} as Record<string, unknown>,
  },
  auth: { roles: ["office"] },
  purchasesList: vi.fn<(params: unknown) => Promise<unknown>>(),
  printed: { props: null as unknown },
  saved: { names: [] as string[] },
  notify: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenantName: "Sunny Acre Farm",
    logoUrl: null,
    tenant: farm.record,
    getSetting: (key: string, defaultValue?: unknown) =>
      key in farm.settings ? farm.settings[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "user-1", roles: auth.roles } }),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningOrganicPurchasesList: (params: unknown) => purchasesList(params),
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify,
}));
vi.mock("@shared/utils/downloadBlob", () => ({
  downloadBlob: (_blob: Blob, filename: string) => saved.names.push(filename),
}));

vi.mock("@react-pdf/renderer", () => ({
  pdf: (element: ReactElement) => {
    printed.props = element.props;
    return { toBlob: async () => new Blob(["%PDF"]) };
  },
}));
vi.mock("@features/commissioning/pdfs/exports/OrganicPurchasesPDF", () => ({
  default: () => null,
}));

import type { OrganicPurchase } from "@shared/api/generated/models";
import type { OrganicPurchasesPDFProps } from "@features/commissioning/pdfs/exports/OrganicPurchasesPDF";
import OrganicPurchasesPrint from "../OrganicPurchasesPrint";

const purchase = (overrides: Partial<OrganicPurchase> = {}): OrganicPurchase => ({
  year: 2026, delivery_week: 40, share_article_name: "Carrots", organic_status: "organic",
  amount: "30.00", unit: "PCS", size: "M", seller_name: "Sunny Hill Farm",
  organic_control_number: "DE-ÖKO-006", organic_certificate_number: "No. 12",
  organic_certificate_missing: false,
  ...overrides,
});

const PRINT = /organic_purchases_pdf\.button/;
const printButton = () => screen.queryByRole("button", { name: PRINT });
const documentProps = () => printed.props as OrganicPurchasesPDFProps;

async function openDialog() {
  render(<OrganicPurchasesPrint />);
  await userEvent.click(screen.getByRole("button", { name: PRINT }));
  return screen.findByRole("dialog");
}

const downloadIn = (dialog: HTMLElement) =>
  within(dialog).getByRole("button", { name: /common\.download/ });

/** Asks for last month's purchases, September 2026. */
async function downloadLastMonth() {
  const dialog = await openDialog();
  await userEvent.click(within(dialog).getAllByRole("textbox")[0]!);
  await userEvent.click(await screen.findByText("common.last_month"));
  await waitFor(() => expect(downloadIn(dialog)).toBeEnabled());
  await userEvent.click(downloadIn(dialog));
}

/** The rows of the PDF for ``purchases``. */
async function printedRows(purchases: OrganicPurchase[]) {
  purchasesList.mockResolvedValue(purchases);
  await downloadLastMonth();
  await waitFor(() => expect(saved.names).toHaveLength(1));
  return documentProps().purchases;
}

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 9, 6, 12, 0), toFake: ["Date"] });
  auth.roles = ["office"];
  farm.record.organic_control_number = "DE-ÖKO-100";
  farm.settings = {};
  purchasesList.mockReset().mockResolvedValue([]);
  printed.props = null;
  saved.names = [];
  notify.error.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("OrganicPurchasesPrint", () => {
  it("isn't offered on a farm without an organic control number", () => {
    farm.record.organic_control_number = "";
    render(<OrganicPurchasesPrint />);

    expect(printButton()).not.toBeInTheDocument();
  });

  it("isn't offered on a farm that switched its organic documentation off", () => {
    farm.settings = { uses_organic_documentation: false };
    render(<OrganicPurchasesPrint />);

    expect(printButton()).not.toBeInTheDocument();
  });

  it("isn't offered to the crew", () => {
    auth.roles = ["staff"];
    render(<OrganicPurchasesPrint />);

    expect(printButton()).not.toBeInTheDocument();
  });

  it("fetches nothing before a range is picked", async () => {
    const dialog = await openDialog();

    expect(downloadIn(dialog)).toBeDisabled();
    expect(purchasesList).not.toHaveBeenCalled();
  });

  it("prints the picked period with its weeks, saves it under title and range, and closes", async () => {
    await downloadLastMonth();

    await waitFor(() =>
      expect(saved.names).toEqual([
        "commissioning.organic_purchases_pdf.title_2026-09-01_2026-09-30.pdf",
      ]),
    );
    expect(purchasesList).toHaveBeenCalledExactlyOnceWith({
      date_from: "2026-09-01", date_to: "2026-09-30",
    });
    expect(documentProps()).toMatchObject({
      purchases: [],
      tenant: { name: "Sunny Acre Farm", logoUrl: null },
      period: "01.09.2026 – 30.09.2026 (commissioning.KW 36–40)",
      asOf: "06.10.2026",
      decimalChar: ",",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("prints a purchase with its week, article, amount, supplier and certificate", async () => {
    const [row] = await printedRows([purchase({ organic_control_number: " DE-ÖKO-006 " })]);

    expect(row).toEqual({
      key: "0", week: "40/2026", article: "Carrots", inConversion: false,
      amount: "30", unit: "commissioning.units.pcs", supplier: "Sunny Hill Farm",
      controlNumber: "DE-ÖKO-006", certificateNumber: "No. 12", certificateMissing: false,
    });
  });

  it("prints a fraction with both decimals, whatever the unit", async () => {
    const rows = await printedRows([
      purchase({ amount: "2.25", unit: "KG" }),
      purchase({ amount: "2.50", unit: "PCS" }),
      purchase({ amount: "1250.00", unit: "KG" }),
    ]);

    expect(rows.map(({ amount }) => amount)).toEqual(["2,25", "2,50", "1.250"]);
  });

  it("names a size other than the default and marks goods in conversion", async () => {
    const rows = await printedRows([
      purchase({ size: "S", organic_status: "in_conversion" }),
      purchase({ size: "M" }),
    ]);

    expect(rows.map(({ article, inConversion }) => [article, inConversion])).toEqual([
      ["Carrots (commissioning.small)", true],
      ["Carrots", false],
    ]);
  });

  it("tells a certificate without a number from a missing one, and leaves the supplier empty where none is recorded", async () => {
    const rows = await printedRows([
      purchase({ organic_certificate_number: null }),
      purchase({ organic_certificate_number: null, organic_certificate_missing: true }),
      purchase({
        seller_name: null, organic_control_number: null,
        organic_certificate_number: null, organic_certificate_missing: true,
      }),
    ]);

    expect(
      rows.map((row) => [
        row.supplier, row.controlNumber, row.certificateNumber, row.certificateMissing,
      ]),
    ).toEqual([
      ["Sunny Hill Farm", "DE-ÖKO-006", "", false],
      ["Sunny Hill Farm", "DE-ÖKO-006", "", true],
      ["", "", "", true],
    ]);
  });

  it("tells the office why the request was refused and stays open", async () => {
    purchasesList.mockRejectedValue(
      Object.assign(new Error("Request failed with status code 400"), {
        isAxiosError: true,
        response: { status: 400, data: { code: "invalid_date_range", message: "Bad range" } },
      }),
    );

    await downloadLastMonth();

    await waitFor(() => expect(notify.error).toHaveBeenCalledWith("Bad range"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(saved.names).toEqual([]);
  });

  it("reports a failure without an answer from the server in the app's own words", async () => {
    purchasesList.mockRejectedValue(new Error("Failed to fetch dynamically imported module"));

    await downloadLastMonth();

    await waitFor(() =>
      expect(notify.error).toHaveBeenCalledWith("common.error_exporting"),
    );
  });
});
