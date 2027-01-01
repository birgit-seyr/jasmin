// Configuration > App: a tenant that uploads its weekly share amounts runs no
// subscriptions and keeps no member records, so that switch leads the page and
// the MEMBERS / ABOS module toggles are locked with the reason beside them, and
// shown OFF because the modules are hidden. The lock is cosmetic: no save
// changes the stored preference, so it comes back the moment the flag is
// cleared. Every other module toggle, and the whole page for a tenant without
// the flag, stays exactly as it was. A host that fixes the modules leaves their
// card out, and the stored choice alone. A save sends only what was changed on
// the page.

import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const stable = vi.hoisted(() => ({
  // Mutated per test. ``undefined`` models the key being ABSENT from the
  // tenant's settings, which is what every tenant in production looks like
  // today — the mocked getSetting below then falls through to the caller's
  // default instead of answering with a hardcoded boolean.
  weeklyUpload: undefined as boolean | undefined,
  // What the deployment offers; a name left out is offered.
  capabilities: {} as Record<string, boolean>,
  // The modules in effect, as the merged settings report them; a module left
  // out falls through to the caller's default.
  modulesInEffect: {} as Record<string, boolean>,
  // Other merged settings in effect, by key, as the backend fills them in.
  settingsInEffect: {} as Record<string, unknown>,
  // The tenant row the page reads. ``navigation`` carries the tenant's STORED
  // module preference — both modules on. The weekly-upload lock must never
  // overwrite it.
  tenantRow: {
    id: "tenant-1",
    navigation: { show_members: true, show_abos: true },
  } as Record<string, unknown>,
  // The page's autosave callback, captured at render so a test can fire the
  // save the office's next edit would fire and inspect what goes on the wire.
  save: null as null | (() => Promise<void>),
  // Stable references: the page re-seeds its form state from a useEffect keyed
  // on the tenant object, so a fresh literal per render would spin.
  translation: {
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  },
  autoSave: { hasChanges: false, saving: false, markChanged: () => {} },
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => stable.translation,
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("../../../../test/tenantMock");
  // Built once, outside the useTenant arrow, so the identity is reference-stable.
  const tenant = makeUseTenantMock({
    tenant: stable.tenantRow,
    // Mirrors the real getSetting (TenantContext): a tenant with no settings
    // object, or a missing path segment, yields the CALLER-SUPPLIED default.
    // Flipping the page's ``false`` default to ``true`` therefore changes what
    // these tests see, which is the point.
    getSetting: (key: string, defaultValue?: unknown) => {
      if (key === "uploads_weekly_share_amount" && stable.weeklyUpload !== undefined) {
        return stable.weeklyUpload;
      }
      if (key in stable.settingsInEffect) return stable.settingsInEffect[key];
      const module = key.replace("navigation.", "");
      return key.startsWith("navigation.") && module in stable.modulesInEffect
        ? stable.modulesInEffect[module]
        : defaultValue;
    },
  });
  return {
    useTenant: () => tenant,
    useCapability: (name: string) => stable.capabilities[name] ?? true,
    useAutoSave: (options: { save: () => Promise<void> }) => {
      stable.save = options.save;
      return stable.autoSave;
    },
  };
});

vi.mock("@shared/api/generated/tenants/tenants", () => ({
  tenantsTenantsPartialUpdate: vi.fn(),
  // The tenant as it is stored when the page saves.
  tenantsTenantsRetrieve: () => Promise.resolve(stable.tenantRow),
  tenantsSettingsUpdateCurrentSettingsUpdate: vi.fn(),
  // The HR-system card's own save; its tests live with the card.
  useTenantsTenantsPartialUpdate: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@shared/ui", async () => ({
  PageHeader: (
    await vi.importActual<typeof import("@shared/ui/PageHeader")>(
      "@shared/ui/PageHeader",
    )
  ).default,
  LoadingState: (
    await vi.importActual<typeof import("@shared/ui/LoadingState")>(
      "@shared/ui/LoadingState",
    )
  ).default,
  AutoSaveIndicator: () => null,
  PictureUploadField: () => null,
  usePictureUpload: () => ({ uploading: false, uploadPicture: () => {} }),
}));

vi.mock("@shared/utils", () => ({
  notify: { success: vi.fn(), error: vi.fn() },
  // SettingsRenderer imports this for its date inputs; the App page has none.
  toApiDate: () => null,
}));

import {
  tenantsSettingsUpdateCurrentSettingsUpdate,
  tenantsTenantsPartialUpdate,
} from "@shared/api/generated/tenants/tenants";
import { SettingsRenderer } from "../../components/SettingsRenderer";
import ConfigurationApp from "../ConfigurationApp";

const WEEKLY_UPLOAD = "settings.commissioning.uploads_weekly_amount";
const MEMBERS = "nav.members";
const ABOS = "nav.abos";
const COMMISSIONING = "nav.commissioning";
const STAFF = "nav.staff";
const LOCK_REASON = "settings.navigation.locked_by_weekly_upload";

/** AntD wraps the input in its <label>, so the label text is the a11y name. */
function moduleToggle(label: string): HTMLElement {
  return screen.getByRole("checkbox", { name: label });
}

/** Card titles in DOM order — the order the office reads down the page. */
function cardTitles(): string[] {
  return Array.from(document.querySelectorAll(".ant-card-head-title")).map(
    (title) => title.textContent ?? "",
  );
}

/** ToolTipIcon names itself with its title, so the reason is reachable
 *  without hovering. */
function lockIcons(): HTMLElement[] {
  return screen.queryAllByLabelText(LOCK_REASON);
}

/** The ``navigation`` blob of the Tenant PATCH the page just sent. The backend
 *  replaces the whole JSON field, so whatever is missing here is lost. */
function savedNavigation(): Record<string, unknown> {
  const calls = vi.mocked(tenantsTenantsPartialUpdate).mock.calls;
  expect(calls).toHaveLength(1);
  const body = calls[0]![1] as { navigation?: Record<string, unknown> };
  return body.navigation ?? {};
}

describe("ConfigurationApp modules", () => {
  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.settings;
    delete stable.tenantRow.current_settings;
  });

  it("lists the modules in the top bar's order, under the names of its items", () => {
    render(<ConfigurationApp />);

    const modulesCard = document.querySelectorAll(".ant-card")[0] as HTMLElement;
    const names = within(modulesCard)
      .getAllByRole("checkbox")
      .map((checkbox) => checkbox.closest("label")?.textContent);
    expect(names).toEqual([
      "nav.commissioning",
      "nav.members",
      "nav.abos",
      "nav.staff",
      "nav.warehouse",
      "nav.economics",
      "nav.cultivation",
    ]);
  });
});

describe("ConfigurationApp weekly-upload tenants", () => {
  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.settings;
    delete stable.tenantRow.current_settings;
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockClear();
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("puts the weekly-upload switch in its own card after the modules, the sales channels and the organic documentation", () => {
    render(<ConfigurationApp />);

    expect(cardTitles()[3]).toBe("settings.operating_mode.title");

    const card = document.querySelectorAll(".ant-card")[3] as HTMLElement;
    expect(
      within(card).getByRole("checkbox", { name: WEEKLY_UPLOAD }),
    ).toBeInTheDocument();
  });

  it("leaves the module toggles usable and on when the flag is off", () => {
    stable.weeklyUpload = false;
    render(<ConfigurationApp />);

    expect(moduleToggle(MEMBERS)).toBeEnabled();
    expect(moduleToggle(ABOS)).toBeEnabled();
    expect(moduleToggle(MEMBERS)).toBeChecked();
    expect(moduleToggle(ABOS)).toBeChecked();
    expect(lockIcons()).toHaveLength(0);
  });

  it("reads identically when the flag is absent entirely", () => {
    // ``weeklyUpload`` stays undefined: getSetting answers with the default the
    // page passes, which is how every tenant in production reads today.
    render(<ConfigurationApp />);

    expect(moduleToggle(MEMBERS)).toBeEnabled();
    expect(moduleToggle(ABOS)).toBeEnabled();
    expect(moduleToggle(MEMBERS)).toBeChecked();
    expect(moduleToggle(ABOS)).toBeChecked();
    expect(lockIcons()).toHaveLength(0);
  });

  it("shows the members and abos toggles off and locked when the flag is on", () => {
    stable.weeklyUpload = true;
    render(<ConfigurationApp />);

    expect(moduleToggle(MEMBERS)).toBeDisabled();
    expect(moduleToggle(ABOS)).toBeDisabled();
    expect(moduleToggle(MEMBERS)).not.toBeChecked();
    expect(moduleToggle(ABOS)).not.toBeChecked();
    expect(lockIcons()).toHaveLength(2);
  });

  it("locks only those two — the other modules stay switchable", () => {
    stable.weeklyUpload = true;
    render(<ConfigurationApp />);

    expect(moduleToggle(COMMISSIONING)).toBeEnabled();
    expect(moduleToggle(STAFF)).toBeEnabled();
    expect(moduleToggle(COMMISSIONING)).toBeChecked();
    expect(moduleToggle(STAFF)).toBeChecked();
  });

  it("keeps the stored preference in the saved payload while locked", async () => {
    stable.weeklyUpload = true;
    render(<ConfigurationApp />);

    // The unchecked boxes above must be cosmetic: switching another module has
    // to send the tenant's stored ``true`` for them. A ``false`` here would be
    // permanent: the backend replaces the navigation blob wholesale, so the
    // modules would stay hidden even after the flag is cleared.
    fireEvent.click(moduleToggle(STAFF));
    await act(async () => {
      await stable.save?.();
    });

    expect(savedNavigation()).toEqual({
      show_members: true,
      show_abos: true,
      show_staff: false,
    });
  });

  it("leaves out the operating-mode switch where the host fixes the mode", () => {
    // Inside such a host the payload already reports the import mode.
    stable.weeklyUpload = true;
    stable.capabilities = { operating_mode_choice: false };
    render(<ConfigurationApp />);

    expect(cardTitles()).not.toContain("settings.operating_mode.title");
    expect(
      screen.queryByRole("checkbox", { name: WEEKLY_UPLOAD }),
    ).not.toBeInTheDocument();
    expect(moduleToggle(MEMBERS)).toBeDisabled();
    expect(moduleToggle(COMMISSIONING)).toBeEnabled();
  });

  it("leaves the stored operating mode out of a save where the host fixes it", async () => {
    // The merged settings report the mode in effect (on, fixed by the host);
    // the row underneath still stores off, and a save must leave it so.
    stable.weeklyUpload = true;
    stable.capabilities = { operating_mode_choice: false };
    stable.tenantRow.settings = { uploads_weekly_share_amount: true };
    stable.tenantRow.current_settings = { uploads_weekly_share_amount: false };
    render(<ConfigurationApp />);

    fireEvent.click(moduleToggle("settings.commissioning.has_markets"));
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { has_markets: true },
    });
  });
});

describe("ConfigurationApp sales channels", () => {
  const SELLS_TO_RESELLERS = "settings.commissioning.sells_to_resellers";
  const MARKETS = "settings.commissioning.has_markets";

  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.settings;
    stable.tenantRow.current_settings = {
      sells_to_resellers: true,
      has_markets: false,
    };
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockClear();
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("follows the modules with the stored channels", () => {
    render(<ConfigurationApp />);

    expect(cardTitles().slice(0, 2)).toEqual([
      "settings.navigation.title",
      "settings.commissioning.sales.title",
    ]);
    expect(moduleToggle(SELLS_TO_RESELLERS)).toBeChecked();
    expect(moduleToggle(MARKETS)).not.toBeChecked();
  });

  it("saves a changed channel with the versioned settings, not on the tenant row", async () => {
    render(<ConfigurationApp />);

    fireEvent.click(moduleToggle(SELLS_TO_RESELLERS));
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { sells_to_resellers: false },
    });
    expect(tenantsTenantsPartialUpdate).not.toHaveBeenCalled();
  });

  it("shows the model's defaults to a tenant without stored settings and saves only the channel changed", async () => {
    delete stable.tenantRow.current_settings;
    render(<ConfigurationApp />);

    expect(moduleToggle(SELLS_TO_RESELLERS)).toBeChecked();
    expect(moduleToggle(MARKETS)).not.toBeChecked();

    fireEvent.click(moduleToggle(MARKETS));
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { has_markets: true },
    });
  });

  it("buys in by default and saves the switched-off purchases with the versioned settings", async () => {
    const PURCHASES = "settings.commissioning.has_purchases";
    delete stable.tenantRow.current_settings;
    render(<ConfigurationApp />);

    expect(moduleToggle(PURCHASES)).toBeChecked();

    fireEvent.click(moduleToggle(PURCHASES));
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { has_purchases: false },
    });
    expect(tenantsTenantsPartialUpdate).not.toHaveBeenCalled();
  });
});

describe("ConfigurationApp organic documentation", () => {
  const ORGANIC = "settings.commissioning.uses_organic_documentation";

  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.settings;
    delete stable.tenantRow.current_settings;
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockClear();
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  const organicCard = () =>
    screen.getByText("tenant.organic.title").closest(".ant-card") as HTMLElement;

  it("has a card of its own after the sales channels, on by default, with the control number and the organic logo", () => {
    render(<ConfigurationApp />);

    expect(cardTitles().slice(1, 3)).toEqual([
      "settings.commissioning.sales.title",
      "tenant.organic.title",
    ]);
    const card = organicCard();
    expect(within(card).getByRole("checkbox", { name: ORGANIC })).toBeChecked();
    expect(
      within(card).getByText("tenant.organization.organic_control_number"),
    ).toBeInTheDocument();
    expect(
      within(card).getByText("tenant.organization.organic_control_number_desc"),
    ).toBeInTheDocument();
    expect(
      within(card).getByText("tenant.files.current_bio_logo"),
    ).toBeInTheDocument();
  });

  it("shows a stored off as off, without the control number and the organic logo", () => {
    stable.tenantRow.current_settings = { uses_organic_documentation: false };
    render(<ConfigurationApp />);

    expect(moduleToggle(ORGANIC)).not.toBeChecked();
    expect(
      screen.queryByText("tenant.organization.organic_control_number"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("tenant.files.current_bio_logo"),
    ).not.toBeInTheDocument();
  });

  it("saves the control number on the tenant row", async () => {
    render(<ConfigurationApp />);

    fireEvent.change(within(organicCard()).getByRole("textbox"), {
      target: { value: "AT-BIO-301" },
    });
    await act(async () => {
      await stable.save?.();
    });

    const tenantBody = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(tenantBody).toMatchObject({ organic_control_number: "AT-BIO-301" });
  });

  it("explains each sales switch in a line below it", () => {
    render(<ConfigurationApp />);

    for (const description of [
      "settings.commissioning.sells_to_resellers_desc",
      "settings.commissioning.has_markets_desc",
      "settings.commissioning.has_purchases_desc",
      "settings.commissioning.uses_organic_documentation_desc",
    ]) {
      expect(screen.getByText(description)).toBeInTheDocument();
    }
  });

  it("shows the stored choice and saves a switched-off one with the versioned settings", async () => {
    stable.tenantRow.current_settings = { uses_organic_documentation: true };
    render(<ConfigurationApp />);

    fireEvent.click(moduleToggle(ORGANIC));
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { uses_organic_documentation: false },
    });
    expect(tenantsTenantsPartialUpdate).not.toHaveBeenCalled();
  });
});

describe("ConfigurationApp modules fixed by the host", () => {
  beforeEach(() => {
    stable.weeklyUpload = true;
    stable.save = null;
    stable.capabilities = { operating_mode_choice: false, module_choice: false };
    stable.modulesInEffect = {};
    delete stable.tenantRow.current_settings;
    stable.tenantRow.navigation = { show_staff: true, show_economics: true };
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("leaves out the modules card, so the page opens with the sales channels", () => {
    render(<ConfigurationApp />);

    expect(cardTitles()[0]).toBe("settings.commissioning.sales.title");
    expect(cardTitles()).not.toContain("settings.navigation.title");
    expect(screen.queryByRole("checkbox", { name: COMMISSIONING })).not.toBeInTheDocument();
  });

  it("leaves the stored module choice out of a save", async () => {
    render(<ConfigurationApp />);

    fireEvent.change(screen.getByLabelText("tenant.files.app_short_name"), {
      target: { value: "Hof" },
    });
    await act(async () => {
      await stable.save?.();
    });

    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).toEqual({ app_short_name: "Hof" });
  });
});

describe("ConfigurationApp HR-system card", () => {
  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.current_settings;
    stable.tenantRow.navigation = { show_members: true, show_abos: true };
    delete stable.tenantRow.uses_hr_system;
    delete stable.tenantRow.hr_system_employees_url;
    delete stable.tenantRow.has_hr_system_api_token;
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("comes last, after the interfaces, with the modules on top of the page", () => {
    render(<ConfigurationApp />);

    expect(cardTitles()).toEqual([
      "settings.navigation.title",
      "settings.commissioning.sales.title",
      "tenant.organic.title",
      "settings.operating_mode.title",
      "settings.general.title",
      "settings.web_app.title",
      "settings.terms.title",
      "settings.commissioning.planning.title",
      "settings.hr_system.title",
    ]);
  });

  it("is left out while the staff module is off", () => {
    stable.tenantRow.navigation = {
      show_members: true,
      show_abos: true,
      show_staff: false,
    };
    render(<ConfigurationApp />);

    expect(cardTitles()).not.toContain("settings.hr_system.title");
  });

  it("comes and goes with the staff module's toggle", () => {
    render(<ConfigurationApp />);

    fireEvent.click(moduleToggle(STAFF));
    expect(cardTitles()).not.toContain("settings.hr_system.title");

    fireEvent.click(moduleToggle(STAFF));
    expect(cardTitles()).toContain("settings.hr_system.title");
  });

  it("follows the staff module in effect where the host fixes the modules", () => {
    // The row still stores the staff module on; the host has it off.
    stable.capabilities = { module_choice: false };
    stable.tenantRow.navigation = { show_staff: true };
    stable.modulesInEffect = { show_staff: false };
    render(<ConfigurationApp />);

    expect(cardTitles()).not.toContain("settings.hr_system.title");
  });

  it("leaves the card's fields out of the page's own save", async () => {
    stable.tenantRow.uses_hr_system = true;
    stable.tenantRow.hr_system_employees_url = "https://hr.example.com/staff";
    stable.tenantRow.has_hr_system_api_token = true;
    render(<ConfigurationApp />);

    fireEvent.change(screen.getByLabelText("tenant.files.app_short_name"), {
      target: { value: "Hof" },
    });
    await act(async () => {
      await stable.save?.();
    });

    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).toEqual({ app_short_name: "Hof" });
  });
});

// The serializer constrains the column to ``LanguageChoices`` (en/de), so an
// option beyond those is one the office can pick and the save then rejects.
describe("ConfigurationApp tenant language", () => {
  const LANGUAGE = "tenant.organization.tenant_language";

  /** The renderer puts the label and the Select in one wrapper div. The label
   *  text sits in a <strong> inside AntD's <Text> span, so reach the wrapper by
   *  the nearest enclosing div rather than a single parentElement hop. */
  function languageSelect(): HTMLElement {
    const label = screen.getByText(LANGUAGE);
    return within(label.closest("div") as HTMLElement).getByRole("combobox");
  }

  /** The labels of the open dropdown's options, as the office reads them. */
  async function openOptions(): Promise<HTMLElement[]> {
    const dropdown = await screen.findByRole("listbox");
    return Array.from(
      (dropdown.closest(".ant-select-dropdown") ?? dropdown).querySelectorAll(
        ".ant-select-item-option-content",
      ),
    );
  }

  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.current_settings;
    stable.tenantRow.tenant_language = "en";
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("sits with the date format in the general settings, showing the stored language", () => {
    render(<ConfigurationApp />);

    const generalCard = screen
      .getByText("settings.general.title")
      .closest(".ant-card") as HTMLElement;
    expect(within(generalCard).getByText(LANGUAGE)).toBeInTheDocument();
    expect(
      within(generalCard).getByText("settings.general.dateFormat"),
    ).toBeInTheDocument();
    expect(within(generalCard).getByText("English (EN)")).toBeInTheDocument();
  });

  it("offers only the languages the backend accepts", async () => {
    const user = userEvent.setup();
    render(<ConfigurationApp />);

    // The options only exist in the DOM once the dropdown is open, so this
    // click is what lets the assertion see an extra option at all.
    await user.click(languageSelect());

    const options = (await openOptions()).map((option) => option.textContent);
    expect(options).toEqual(["Deutsch (DE)", "English (EN)"]);
  });

  it("saves a changed language on the tenant row", async () => {
    const user = userEvent.setup();
    render(<ConfigurationApp />);

    await user.click(languageSelect());
    const german = (await openOptions()).find(
      (option) => option.textContent === "Deutsch (DE)",
    );
    await user.click(german as HTMLElement);
    await act(async () => {
      await stable.save?.();
    });

    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).toMatchObject({ tenant_language: "de" });
  });
});

describe("ConfigurationApp installed-app card", () => {
  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    delete stable.tenantRow.current_settings;
    stable.tenantRow.app_short_name = "Farm";
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  it("offers the app icon and short name after the general settings", () => {
    render(<ConfigurationApp />);

    const titles = cardTitles();
    expect(titles.indexOf("settings.web_app.title")).toBe(
      titles.indexOf("settings.general.title") + 1,
    );
    expect(screen.getByText("tenant.files.current_app_icon")).toBeInTheDocument();
    expect(screen.getByLabelText("tenant.files.app_short_name")).toHaveValue("Farm");
  });

  it("leaves the card out where jasmin isn't installed as an app, as in a host application", () => {
    stable.capabilities = { web_app: false };
    render(<ConfigurationApp />);

    expect(cardTitles()).not.toContain("settings.web_app.title");
    expect(
      screen.queryByText("tenant.files.current_app_icon"),
    ).not.toBeInTheDocument();
  });

  it("saves a changed short name on the tenant row", async () => {
    render(<ConfigurationApp />);

    fireEvent.change(screen.getByLabelText("tenant.files.app_short_name"), {
      target: { value: "Hof" },
    });
    await act(async () => {
      await stable.save?.();
    });

    const body = vi.mocked(tenantsTenantsPartialUpdate).mock.calls[0]![1];
    expect(body).toMatchObject({ app_short_name: "Hof" });
  });
});

describe("ConfigurationApp terms card", () => {
  const ORGANIC = "settings.commissioning.uses_organic_documentation";

  const termsCard = () =>
    screen.getByText("settings.terms.title").closest(".ant-card") as HTMLElement;

  function stationSelect(): HTMLElement {
    const label = within(termsCard()).getByText("settings.terms.station_term");
    return within(label.closest("div") as HTMLElement).getByRole("combobox");
  }

  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    // The farm hasn't picked a word; the host's stands in.
    stable.settingsInEffect = { station_term: "pickup_location" };
    stable.tenantRow.current_settings = {
      station_term: null,
      uses_organic_documentation: true,
    };
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockClear();
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  afterEach(() => {
    stable.settingsInEffect = {};
    delete stable.tenantRow.current_settings;
  });

  it("shows the word in effect while the farm hasn't picked one, and never saves it", async () => {
    render(<ConfigurationApp />);

    expect(within(termsCard()).getByText("Abholort")).toBeInTheDocument();

    fireEvent.click(moduleToggle(ORGANIC));
    await act(async () => {
      await stable.save?.();
    });

    const overlay = vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mock
      .calls[0]![0];
    expect(overlay.settings).not.toHaveProperty("station_term");
  });

  it("saves a picked word with the versioned settings", async () => {
    const user = userEvent.setup();
    render(<ConfigurationApp />);

    await user.click(stationSelect());
    const dropdown = await screen.findByRole("listbox");
    const depot = Array.from(
      (dropdown.closest(".ant-select-dropdown") ?? dropdown).querySelectorAll(
        ".ant-select-item-option-content",
      ),
    ).find((option) => option.textContent === "Depot");
    await user.click(depot as HTMLElement);
    expect(within(termsCard()).getAllByText("Depot").length).toBeGreaterThan(0);
    await act(async () => {
      await stable.save?.();
    });

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { station_term: "depot" },
    });
  });
});

describe("ConfigurationApp saves only what was changed on the page", () => {
  const MARKETS = "settings.commissioning.has_markets";
  const PURCHASES = "settings.commissioning.has_purchases";

  const changeShortName = (value: string) =>
    fireEvent.change(screen.getByLabelText("tenant.files.app_short_name"), {
      target: { value },
    });
  const save = () =>
    act(async () => {
      await stable.save?.();
    });

  beforeEach(() => {
    stable.weeklyUpload = undefined;
    stable.save = null;
    stable.capabilities = {};
    stable.modulesInEffect = {};
    stable.tenantRow.app_short_name = "Farm";
    stable.tenantRow.currency = "CHF";
    stable.tenantRow.navigation = { show_members: true, show_economics: true };
    stable.tenantRow.current_settings = {
      sells_to_resellers: true,
      has_markets: false,
      has_purchases: true,
    };
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockClear();
    vi.mocked(tenantsTenantsPartialUpdate).mockClear();
  });

  afterEach(() => {
    delete stable.tenantRow.currency;
    delete stable.tenantRow.current_settings;
  });

  it("leaves out the settings it loaded but nobody touched", async () => {
    render(<ConfigurationApp />);

    changeShortName("Hof");
    fireEvent.click(moduleToggle(MARKETS));
    await save();

    expect(tenantsTenantsPartialUpdate).toHaveBeenCalledWith("tenant-1", {
      app_short_name: "Hof",
    });
    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledWith({
      settings: { has_markets: true },
    });
  });

  it("keeps a module a colleague switched off since the page was opened", async () => {
    render(<ConfigurationApp />);
    stable.tenantRow.navigation = { show_members: true, show_economics: false };

    fireEvent.click(moduleToggle(STAFF));
    await save();

    expect(savedNavigation()).toEqual({
      show_members: true,
      show_economics: false,
      show_staff: false,
    });
  });

  it("sends a saved setting once", async () => {
    render(<ConfigurationApp />);

    fireEvent.click(moduleToggle(MARKETS));
    await save();
    changeShortName("Hof");
    await save();

    expect(tenantsSettingsUpdateCurrentSettingsUpdate).toHaveBeenCalledTimes(1);
    expect(tenantsTenantsPartialUpdate).toHaveBeenCalledTimes(1);
  });

  it("sends what a failed save carried with the next change, without the part that was saved", async () => {
    vi.mocked(tenantsSettingsUpdateCurrentSettingsUpdate).mockRejectedValueOnce(
      new Error("refused"),
    );
    render(<ConfigurationApp />);

    changeShortName("Hof");
    fireEvent.click(moduleToggle(MARKETS));
    await act(async () => {
      await expect(stable.save?.()).rejects.toThrow("refused");
    });
    fireEvent.click(moduleToggle(PURCHASES));
    await save();

    expect(
      tenantsSettingsUpdateCurrentSettingsUpdate,
    ).toHaveBeenLastCalledWith({
      settings: { has_markets: true, has_purchases: false },
    });
    expect(tenantsTenantsPartialUpdate).toHaveBeenCalledTimes(1);
  });
});

describe("SettingsRenderer disabled settings", () => {
  it("keeps showing the real value when a setting is locked for another reason", () => {
    // Server-locked / admin-only settings (SettingsPage's locked_settings) set
    // ``disabled`` without ``disabledDisplayValue``: the office still sees what
    // the value actually is, it just can't change it.
    render(
      <>
        {SettingsRenderer.renderInput(
          {
            key: "navigation.show_staff",
            label: STAFF,
            type: "checkbox",
            disabled: true,
            disabledTooltip: "tooltip.locked_setting_tooltip",
          },
          true,
          () => {},
        )}
      </>,
    );

    expect(moduleToggle(STAFF)).toBeDisabled();
    expect(moduleToggle(STAFF)).toBeChecked();
  });
});
