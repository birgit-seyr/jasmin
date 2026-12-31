/**
 * SellerCertificatesPrint: the supplier list with its organic certificates for
 * the organic inspection, whose certificates are fetched on click.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: unknown) =>
      values && typeof values === "object" && "date" in values
        ? `${key} ${String(values.date)}`
        : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { farm, auth, certificatesList, generator } = vi.hoisted(() => ({
  farm: {
    record: { organic_control_number: "DE-ÖKO-100" },
    settings: {} as Record<string, unknown>,
  },
  auth: { roles: ["office"] },
  certificatesList: vi.fn<() => Promise<unknown>>(),
  generator: { props: null as Record<string, unknown> | null },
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
  getCommissioningOrganicCertificatesListQueryOptions: () => ({
    queryKey: ["/api/commissioning/organic_certificates/"],
    queryFn: async () => certificatesList(),
  }),
}));

vi.mock("@features/commissioning/pdfs/exports/ListPDFGenerator", () => ({
  default: (props: Record<string, unknown>) => {
    generator.props = props;
    return null;
  },
}));

import type { SellerRow } from "@features/commissioning/hooks/columns/useSellerListColumns";
import type { SellerCertificatesPDFProps } from "@features/commissioning/pdfs/exports/SellerCertificatesPDF";
import { makeReseller } from "@/test/modelFixtures";
import SellerCertificatesPrint from "../SellerCertificatesPrint";

const seller = (overrides: Partial<SellerRow> & { id: string }): SellerRow => ({
  ...makeReseller({
    is_seller: true, is_active_seller: true,
    name_for_member_pages: null, company_name: null, first_name: null, last_name: null,
    address: "Feldweg 4", zip_code: "04109", city: "Leipzig",
    email: null, phone: null, phone_2: null, organic_control_number: null,
    ...overrides,
  }),
  key: overrides.id,
});

const certificate = (id: string, reseller: string, valid_from: string, valid_until: string | null) => ({
  id, reseller, valid_from, valid_until, certificate_number: `No. ${id}`, link: null,
});

const SELLERS = [
  seller({ id: "zander", company_name: "Zander", organic_control_number: " DE-ÖKO-006 " }),
  seller({
    id: "oertel", company_name: "Örtel GmbH", first_name: "Eva", last_name: "Örtel",
    email: "eva@oertel.example", phone: "0341 1", phone_2: "0170 2", is_active_seller: false,
  }),
  seller({ id: "abel", first_name: "Jana", last_name: "Abel" }),
];

function renderButton(searchText = "") {
  generator.props = null;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SellerCertificatesPrint
        rows={SELLERS}
        columns={[{ dataIndex: "company_name", key: "company_name", title: "Company", inputType: "text" }]}
        searchText={searchText}
      />
    </QueryClientProvider>,
  );
}

function load() {
  return (generator.props?.documentProps as () => Promise<SellerCertificatesPDFProps>)();
}

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 5, 15, 12, 0), toFake: ["Date"] });
  auth.roles = ["office"];
  farm.record.organic_control_number = "DE-ÖKO-100";
  farm.settings = {};
  certificatesList.mockReset().mockResolvedValue([]);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("SellerCertificatesPrint", () => {
  it("fetches no certificate until the list is printed", () => {
    renderButton();

    expect(generator.props?.buttonText).toBe("resellers.certificates_pdf.button");
    expect(certificatesList).not.toHaveBeenCalled();
  });

  it("isn't offered on a farm without an organic control number", () => {
    farm.record.organic_control_number = "";
    renderButton();

    expect(generator.props).toBeNull();
  });

  it("isn't offered on a farm that switched its organic documentation off", () => {
    farm.settings = { uses_organic_documentation: false };
    renderButton();

    expect(generator.props).toBeNull();
  });

  it("isn't offered to the crew", () => {
    auth.roles = ["staff"];
    renderButton();

    expect(generator.props).toBeNull();
  });

  it("lists the organic suppliers by name with how to reach them, for the farm and the day", async () => {
    // Örtel has a certificate but no control number, Abel neither.
    certificatesList.mockResolvedValue([certificate("open", "oertel", "2026-01-05", null)]);
    renderButton();

    const loaded = await load();

    expect(loaded.asOf).toBe("15.06.2026");
    expect(loaded.tenant).toEqual({ name: "Sunny Acre Farm", logoUrl: null });
    expect(loaded.sellers).toEqual([
      {
        id: "oertel", name: "Örtel GmbH", isActive: false, controlNumber: "",
        certificate: {
          number: "No. open", link: "", state: "valid",
          validity: "resellers.certificates_pdf.open_ended 05.01.2026",
        },
        details: ["Eva Örtel", "Feldweg 4, 04109 Leipzig", "eva@oertel.example", "0341 1 · 0170 2"],
      },
      {
        id: "zander", name: "Zander", isActive: true, controlNumber: "DE-ÖKO-006", certificate: null,
        details: ["Feldweg 4, 04109 Leipzig"],
      },
    ]);
  });

  it("prints only the suppliers the table's search leaves", async () => {
    renderButton("zan");

    expect((await load()).sellers.map(({ id }) => id)).toEqual(["zander"]);
  });

  it.each([
    {
      name: "the running one, from its first day and before a renewal entered ahead",
      periods: [["2026-12-14", null], ["2026-06-15", "2026-12-13"], ["2025-06-16", "2026-06-14"]],
      shown: ["15.06.2026 – 13.12.2026", "valid"],
    },
    {
      name: "the running one on its last day",
      periods: [["2025-06-16", "2026-06-15"], ["2024-06-17", "2025-06-15"]],
      shown: ["16.06.2025 – 15.06.2026", "valid"],
    },
    {
      name: "the last one to have run out where none runs",
      periods: [["2024-06-17", "2025-06-15"], ["2025-06-16", "2026-06-14"], ["2026-12-14", null]],
      shown: ["16.06.2025 – 14.06.2026", "expired"],
    },
    {
      name: "the first one to come where none has started",
      periods: [["2027-06-14", null], ["2026-12-14", "2027-06-13"]],
      shown: ["14.12.2026 – 13.06.2027", "upcoming"],
    },
  ] as { name: string; periods: [string, string | null][]; shown: string[] }[])(
    "shows only a supplier's most recent certificate: $name",
    async ({ periods, shown }) => {
      certificatesList.mockResolvedValue([
        certificate("other", "oertel", "2026-06-15", "2026-06-21"),
        ...periods.map(([from, until], index) => certificate(`z-${index}`, "zander", from, until)),
      ]);
      renderButton("zan");

      const [zander] = (await load()).sellers;

      expect([zander?.certificate?.validity, zander?.certificate?.state]).toEqual(shown);
    },
  );
});

