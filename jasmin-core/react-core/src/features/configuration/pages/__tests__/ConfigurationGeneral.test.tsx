// Configuration > General: the farm's address and VAT ID are offered wherever
// something prints them: its reseller documents, its legal notice or its
// data-protection pages. The organic control number and logo share a card,
// shown while the farm keeps its organic documentation. The tenant language is
// set on the app settings, with the date and number formats.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

// Every mocked hook returns a STABLE reference. The page re-seeds its form
// state from a ``useEffect`` keyed on the tenant object, so a fresh object
// literal per render would re-fire that effect on its own setState and spin
// forever (the real TenantContext memoizes its value).
const stable = vi.hoisted(() => {
  const translation = {
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  };
  // The tenant's settings, per test; a key left out falls through to the
  // caller's default.
  const settings: Record<string, unknown> = {};
  const tenant = {
    tenant: {
      id: "tenant-1",
      name: "Test Farm",
      tenant_language: "de",
      app_short_name: "Farm",
    },
    refreshTenant: () => Promise.resolve(),
    getSetting: (key: string, fallback?: unknown) =>
      key in settings ? settings[key] : fallback,
  };
  const autoSave = {
    hasChanges: false,
    saving: false,
    markChanged: () => {},
  };
  const pictureUpload = { uploading: false, uploadPicture: () => {} };
  // What the deployment offers; a name left out is offered.
  const capabilities: Record<string, boolean> = {};
  // The page's autosave callback, captured at render so a test can fire the
  // save the office's next edit would fire and inspect what goes on the wire.
  const saving = { save: null as null | (() => Promise<void>) };
  return {
    translation,
    settings,
    tenant,
    autoSave,
    pictureUpload,
    capabilities,
    saving,
  };
});

vi.mock("react-i18next", () => ({
  useTranslation: () => stable.translation,
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useTenant: () => stable.tenant,
  useAutoSave: (options: { save: () => Promise<void> }) => {
    stable.saving.save = options.save;
    return stable.autoSave;
  },
  useCapability: (name: string) => stable.capabilities[name] ?? true,
}));

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  tenantsTenantsPartialUpdate: vi.fn(),
  useTenantsTenantsPartialUpdate: () => ({ mutate: vi.fn() }),
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  AutoSaveIndicator: () => null,
  PictureUploadField: () => null,
  usePictureUpload: () => stable.pictureUpload,
}));

vi.mock("@shared/utils", () => ({
  notify: { success: vi.fn(), error: vi.fn() },
}));

import { tenantsTenantsPartialUpdate } from "@shared/api/generated/tenants/tenants";
import ConfigurationGeneral from "../ConfigurationGeneral";

describe("ConfigurationGeneral tenant language", () => {
  it("leaves the language to the app settings", () => {
    render(<ConfigurationGeneral />);

    expect(
      screen.queryByText("tenant.organization.tenant_language"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("tenant.organization.fiscal_year_start_month"),
    ).toBeInTheDocument();
  });

  it("sends no language with its save, so a stale copy can't undo one changed on the app settings", async () => {
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
    render(<ConfigurationGeneral />);

    await act(async () => {
      await stable.saving.save?.();
    });

    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).toMatchObject({ name: "Test Farm" });
    expect(body).not.toHaveProperty("tenant_language");
  });
});

describe("ConfigurationGeneral organic documentation, VAT ID and order email", () => {
  beforeEach(() => {
    for (const key of Object.keys(stable.settings)) delete stable.settings[key];
  });

  it("leaves them to the app settings and the documents, and sends none of them with its save", async () => {
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
    render(<ConfigurationGeneral />);

    expect(screen.queryByText("tenant.organic.title")).not.toBeInTheDocument();
    expect(
      screen.queryByText("tenant.files.current_bio_logo"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("tenant.organization.uid")).not.toBeInTheDocument();
    expect(screen.queryByText("tenant.email_for_orders")).not.toBeInTheDocument();
    expect(screen.getByText("tenant.files.current_logo")).toBeInTheDocument();
    await act(async () => {
      await stable.saving.save?.();
    });
    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).not.toHaveProperty("organic_control_number");
    expect(body).not.toHaveProperty("uid");
    expect(body).not.toHaveProperty("email_for_orders");
  });

  it("offers the VAT ID where the farm sells to no reseller, as there are no reseller documents then", () => {
    stable.settings.sells_to_resellers = false;
    render(<ConfigurationGeneral />);

    expect(screen.getByText("tenant.organization.uid")).toBeInTheDocument();
  });
});

describe("ConfigurationGeneral by what the farm does", () => {
  const FISCAL_YEAR = "tenant.organization.fiscal_year_start_month";

  beforeEach(() => {
    for (const key of Object.keys(stable.settings)) delete stable.settings[key];
  });

  it("offers the farm's email and the start of the fiscal year by default", () => {
    render(<ConfigurationGeneral />);

    expect(screen.getByText("tenant.email")).toBeInTheDocument();
    expect(screen.getByText(FISCAL_YEAR)).toBeInTheDocument();
  });

  it("explains the farm's email by its documents and the members' notices by default", () => {
    render(<ConfigurationGeneral />);

    expect(
      screen.getByText("tenant.email_desc tenant.email_notices_desc"),
    ).toBeInTheDocument();
  });

  it("explains the farm's email without reseller documents or members' notices where the farm has neither", () => {
    stable.settings.sells_to_resellers = false;
    stable.settings.uploads_weekly_share_amount = true;
    render(<ConfigurationGeneral />);

    expect(
      screen.getByText(
        "tenant.email_desc_without_documents tenant.email_notices_imported_desc",
      ),
    ).toBeInTheDocument();
  });

  it("offers the start of the fiscal year without the economics module, as the dashboards and statistics count from it", () => {
    stable.settings["navigation.show_economics"] = false;
    render(<ConfigurationGeneral />);

    expect(screen.getByText(FISCAL_YEAR)).toBeInTheDocument();
  });
});

describe("ConfigurationGeneral inside a host application", () => {
  beforeEach(() => {
    for (const name of Object.keys(stable.capabilities)) {
      delete stable.capabilities[name];
    }
  });

  it("offers the legal notice on its own", () => {
    render(<ConfigurationGeneral />);

    expect(screen.getByText("tenant.legal_notice.title")).toBeInTheDocument();
  });

  it("explains the legal notice's fields below them", () => {
    render(<ConfigurationGeneral />);

    expect(
      screen.getByText("tenant.legal_notice.legal_form_desc"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("tenant.legal_notice.auditing_association_desc"),
    ).toBeInTheDocument();
  });

  it("leaves out the legal notice where the host publishes its own", () => {
    stable.capabilities.legal_notice = false;
    render(<ConfigurationGeneral />);

    expect(screen.queryByText("tenant.legal_notice.title")).not.toBeInTheDocument();
    expect(screen.getByText("tenant.basic_info.title")).toBeInTheDocument();
  });

  describe("the farm's address", () => {
    const ADDRESS = [
      "tenant.address.address",
      "tenant.address.zip_code",
      "tenant.address.city",
      "tenant.address.country",
    ];
    const shown = () =>
      ADDRESS.filter((label) => screen.queryByText(label) !== null);

    beforeEach(() => {
      for (const key of Object.keys(stable.settings)) delete stable.settings[key];
    });

    it("are offered on its own, for the legal notice and the data-protection pages", () => {
      stable.settings.sells_to_resellers = false;
      render(<ConfigurationGeneral />);

      expect(shown()).toEqual(ADDRESS);
    });

    it("are left out where the host publishes those pages and the farm sells to no reseller", () => {
      stable.capabilities.legal_notice = false;
      stable.capabilities.gdpr = false;
      stable.settings.sells_to_resellers = false;
      render(<ConfigurationGeneral />);

      expect(shown()).toEqual([]);
      // The station sheets print the farm's contact details.
      expect(screen.getByText("tenant.email")).toBeInTheDocument();
      expect(screen.getByText("tenant.phone_number")).toBeInTheDocument();
    });

    it("are offered there to a farm that sells to resellers, for its documents", () => {
      stable.capabilities.legal_notice = false;
      stable.capabilities.gdpr = false;
      render(<ConfigurationGeneral />);

      expect(shown()).toEqual(ADDRESS);
    });
  });

  it("offers no description of the farm", () => {
    render(<ConfigurationGeneral />);

    expect(screen.queryByText("tenant.basic_info.description")).not.toBeInTheDocument();
    expect(screen.getByText("tenant.basic_info.name")).toBeInTheDocument();
  });

  it("leaves the app icon and short name to the app settings", async () => {
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
    render(<ConfigurationGeneral />);

    expect(
      screen.queryByText("tenant.files.current_app_icon"),
    ).not.toBeInTheDocument();
    await act(async () => {
      await stable.saving.save?.();
    });
    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).not.toHaveProperty("app_short_name");
  });
});
