/**
 * @vitest-environment node
 *
 * The offer PDFs that go out with the offer emails: one per reseller, each
 * with that reseller's offers only. ``OfferPDF`` is the real document, wrapped
 * to record what it is given.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { OfferSendingStatus } from "@shared/api/generated/models";

const { api, documents, loadTenantLanguageT } = vi.hoisted(() => ({
  api: { offersList: vi.fn(), upload: vi.fn() },
  documents: [] as Record<string, unknown>[],
  loadTenantLanguageT: vi.fn(),
}));

vi.mock("@hooks/configuration/useTenantLanguageT", () => ({ loadTenantLanguageT }));

vi.mock("@shared/i18n", () => ({
  default: { t: (key: string) => key, language: "de", on: () => {} },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningOffersList: (...args: unknown[]) => api.offersList(...args),
  commissioningUploadOfferPdfCreate: (...args: unknown[]) => api.upload(...args),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: {} });
  return { useTenant: () => tenant };
});

vi.mock("@hooks/index", () => import("@hooks/configuration/useTenant"));

vi.mock("../resellerPdfContext", async () => {
  const { SAMPLE_FOOTER_SETTINGS, SAMPLE_OFFER_LINE_SETTINGS, SAMPLE_TENANT_SETTINGS } =
    await import("../sampleResellerDocText");
  return {
    buildResellerPdfContext: () =>
      Promise.resolve({
        tenantSettings: SAMPLE_TENANT_SETTINGS,
        footerSettings: SAMPLE_FOOTER_SETTINGS,
        lineSettings: SAMPLE_OFFER_LINE_SETTINGS,
      }),
  };
});

vi.mock("../OfferPDF", async (importOriginal) => {
  const { default: OfferPDF } = await importOriginal<typeof import("../OfferPDF")>();
  return {
    default: (props: Parameters<typeof OfferPDF>[0]) => {
      documents.push(props as unknown as Record<string, unknown>);
      return OfferPDF(props);
    },
  };
});

import { generateAndUploadOfferPDFs } from "../generateOfferPDF";

const offer = (id: string, overrides: Record<string, unknown> = {}) => ({
  id,
  share_article_name: "Karotten",
  unit: "KG",
  size: "M",
  amount_per_pu: "5.00",
  price_1: "2.40",
  price_2: "2.20",
  price_3: "2.00",
  is_finalized: true,
  reseller: null,
  ...overrides,
});

const RESELLERS = [
  {
    id: "res-1",
    name: "Bistro Blau",
    address: "Lindenweg 2",
    zip_code: "10115",
    city: "Berlin",
    uid: "DE111",
  },
  { id: "res-2", name: "Cafe Gruen", address: null, zip_code: null, city: null, uid: null },
] as unknown as OfferSendingStatus[];

const generate = (overrides: Record<string, unknown> = {}) =>
  generateAndUploadOfferPDFs({
    year: 2026,
    deliveryWeek: 15,
    offerGroupId: "og-1",
    resellers: RESELLERS,
    personalized: true,
    pricesPerPU: false,
    tenant: {},
    getSetting: () => undefined,
    logoUrl: null,
    ...overrides,
  });

const offerIds = (document: Record<string, unknown>) =>
  (document.data as { offers: { id: string }[] }).offers.map(({ id }) => id);

beforeEach(() => {
  documents.length = 0;
  api.offersList.mockReset().mockResolvedValue([
    offer("for-all"),
    offer("draft", { is_finalized: false }),
    offer("for-res-1", { reseller: "res-1" }),
  ]);
  api.upload.mockReset().mockResolvedValue(undefined);
  loadTenantLanguageT
    .mockReset()
    .mockResolvedValue((key: string) => `farm:${key}`);
});

describe("generateAndUploadOfferPDFs", () => {
  it("gives each reseller a PDF without drafts and without another reseller's offers", async () => {
    await generate();

    expect(api.offersList).toHaveBeenCalledWith({
      year: 2026,
      delivery_week: 15,
      offer_group: "og-1",
    });
    expect(documents.map(offerIds)).toEqual([["for-all", "for-res-1"], ["for-all"]]);
  });

  it("uploads every PDF for its reseller, under a .pdf name", async () => {
    await generate();

    expect(api.upload.mock.calls.map(([body]) => body.reseller)).toEqual([
      "res-1",
      "res-2",
    ]);
    const [body] = api.upload.mock.calls[0]!;
    expect(body).toMatchObject({ offer_group: "og-1", year: 2026, delivery_week: 15 });
    expect(body.file.name).toBe("offer.pdf");
    expect(body.file.type).toBe("application/pdf");
    const start = new Uint8Array(await body.file.arrayBuffer()).slice(0, 5);
    expect(new TextDecoder().decode(start)).toBe("%PDF-");
  });

  it("prints the reseller's address only on personalized offers", async () => {
    await generate();
    await generate({ personalized: false });

    expect(documents.map(({ resellerInfo }) => resellerInfo)).toEqual([
      {
        reseller_name: "Bistro Blau",
        reseller_address: "Lindenweg 2",
        reseller_zip: "10115",
        reseller_city: "Berlin",
        reseller_uid: "DE111",
      },
      {
        reseller_name: "Cafe Gruen",
        reseller_address: "",
        reseller_zip: "",
        reseller_city: "",
        reseller_uid: undefined,
      },
      null,
      null,
    ]);
  });

  it("writes the PDFs in the farm's language", async () => {
    await generate({ tenant: { tenant_language: "fr" } });

    expect(loadTenantLanguageT).toHaveBeenCalledWith({ tenant_language: "fr" });
    const { t, tierLabels } = documents[0] as {
      t: (key: string) => string;
      tierLabels: string[];
    };
    expect(t("commissioning.offer")).toBe("farm:commissioning.offer");
    expect(tierLabels[0]).toBe("farm:commissioning.tier");
  });

  it("uploads no PDF while the farm's language can't be loaded", async () => {
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));

    await expect(generate()).rejects.toThrow("no farm language");
    expect(api.upload).not.toHaveBeenCalled();
  });

  it("stops at the first PDF that can't be uploaded", async () => {
    api.upload.mockRejectedValue(new Error("offline"));

    await expect(generate()).rejects.toThrow("offline");
    expect(api.upload).toHaveBeenCalledTimes(1);
  });
});
