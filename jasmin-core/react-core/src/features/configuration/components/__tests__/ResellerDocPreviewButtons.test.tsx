/**
 * ResellerDocPreviewButtons: the sample invoice gets the farm's own currency
 * and bank details, so it shows the payment block a real invoice has.
 */
import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { documents } = vi.hoisted(() => ({
  documents: {} as Record<string, Record<string, unknown>>,
}));

vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  PDFDownloadLink: ({
    document,
    fileName,
  }: {
    document: ReactElement<Record<string, unknown>>;
    fileName: string;
  }) => {
    documents[fileName] = document.props;
    return null;
  },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenant: { name: "Hof Alpenblick", iban: "CH9300762011623852957" },
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "currency" ? "CHF" : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@hooks/configuration/useTenantLanguageT", () => ({
  useTenantLanguageT: () => (key: string) => key,
}));

import ResellerDocPreviewButtons from "../ResellerDocPreviewButtons";

describe("ResellerDocPreviewButtons", () => {
  it("gives the sample invoice the farm's currency and IBAN", () => {
    render(
      <ResellerDocPreviewButtons
        getSettingValue={(_key, defaultValue) => defaultValue}
      />,
    );

    expect(documents["preview-invoice.pdf"]).toMatchObject({
      currencyCode: "CHF",
      bankDetails: { iban: "CH9300762011623852957" },
    });
  });
});
