/**
 * ConfigurationShareTypeVariations: the farm's share types, one card per
 * share option. Rendered through the real EditableTable and column hooks; the
 * generated commissioning client is the mocking boundary, its list hooks real
 * TanStack queries around spies. The sizes modal is a stub.
 *
 * Nothing these tests check depends on today's date, so the clock runs free.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ShareType } from "@shared/api/generated/models";
import { TenantContext } from "@shared/contexts/TenantContext";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The tenant's settings, per test; a key left out falls through to the
// caller's default.
const tenantSettings = vi.hoisted(() => ({
  values: {} as Record<string, unknown>,
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key in tenantSettings.values ? tenantSettings.values[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

// What the deployment offers, per test; a capability left unset is offered.
const deployment = { capabilities: {} as Record<string, boolean> };

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

vi.mock("@features/commissioning/modals", () => ({
  ShareTypeVariationModal: (props: {
    open: boolean;
    share_type_name: string;
  }) =>
    props.open ? (
      <div data-testid="sizes-modal">{props.share_type_name}</div>
    ) : null,
}));

const api = vi.hoisted(() => ({
  listShareTypes: vi.fn(),
  updateShareType: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const shareTypesKey = (params?: unknown) => [
    "/api/commissioning/share_types/",
    ...(params ? [params] : []),
  ];
  return {
    getCommissioningShareTypesListQueryKey: shareTypesKey,
    useCommissioningShareTypesList: (
      params?: unknown,
      options?: { query?: { enabled?: boolean } },
    ) =>
      useQuery({
        queryKey: shareTypesKey(params),
        queryFn: () => api.listShareTypes(params),
        enabled: options?.query?.enabled,
      }),
    useCommissioningShareOptionsActiveRetrieve: () =>
      useQuery({
        queryKey: ["/api/commissioning/share_options/active/"],
        queryFn: async () => ({}),
      }),
    commissioningShareTypesCreate: vi.fn(),
    commissioningShareTypesPartialUpdate: api.updateShareType,
    commissioningShareTypesDestroy: vi.fn(),
  };
});

import ConfigurationShareTypeVariations from "../ConfigurationShareTypeVariations";

const VEGETABLES = {
  id: "st-vegetables",
  name: "Vegetables",
  short_name: "Veg",
  share_option: "HARVEST_SHARE",
  delivery_cycle: "WEEKLY",
  valid_from: "2026-01-05",
  valid_until: null,
  can_be_deleted: true,
} as ShareType;

const EGGS = {
  ...VEGETABLES,
  id: "st-eggs",
  name: "Eggs",
  short_name: "Eggs",
  share_option: "CHICKEN_SHARE",
} as ShareType;

const SHARE_OPTIONS = [
  "HARVEST_SHARE",
  "HARVEST_SHARE_FRUIT",
  "CHICKEN_SHARE",
  "HONEY_SHARE",
  "OIL_SHARE",
  "GRAIN_SHARE",
  "BREAD_SHARE",
];

const sectionTitle = (shareOption: string) =>
  `commissioning.share_option.${shareOption}`;

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  const tenantContext = { tenant: deployment } as unknown as Parameters<
    typeof TenantContext.Provider
  >[0]["value"];
  render(
    <QueryClientProvider client={queryClient}>
      <TenantContext.Provider value={tenantContext}>
        <ConfigurationShareTypeVariations />
      </TenantContext.Provider>
    </QueryClientProvider>,
  );
}

/** The card of a share option, once it shows. */
async function card(shareOption: string): Promise<HTMLElement> {
  const title = await screen.findByText(sectionTitle(shareOption), {
    selector: ".ant-card-head-title",
  });
  const shareOptionCard = title.closest<HTMLElement>(".ant-card");
  if (!shareOptionCard) throw new Error(`${shareOption} has no card`);
  return shareOptionCard;
}

/** Waits for the harvest share card's share type; returns its row. */
async function openVegetables(): Promise<HTMLElement> {
  const name = await screen.findByText("Vegetables");
  const row = name.closest("tr");
  if (!row) throw new Error("The vegetables are not listed");
  return row;
}

beforeEach(() => {
  deployment.capabilities = {};
  tenantSettings.values = {};
  api.listShareTypes
    .mockReset()
    .mockImplementation(async (params?: { share_option?: string }) =>
      [VEGETABLES, EGGS].filter(
        (shareType) =>
          !params?.share_option || shareType.share_option === params.share_option,
      ),
    );
});

describe("ConfigurationShareTypeVariations where the farm keeps its share types", () => {
  it("shows a card for each share option with share types and offers the others", async () => {
    renderPage();

    await card("HARVEST_SHARE");
    await card("CHICKEN_SHARE");
    for (const shareOption of SHARE_OPTIONS.filter(
      (option) => option !== "HARVEST_SHARE" && option !== "CHICKEN_SHARE",
    )) {
      expect(screen.queryByText(sectionTitle(shareOption))).not.toBeInTheDocument();
    }

    await userEvent.click(
      screen.getByRole("combobox", { name: "configuration.add_share_option" }),
    );
    await userEvent.click(
      await screen.findByText(sectionTitle("HONEY_SHARE"), {
        selector: ".ant-select-item-option-content",
      }),
    );

    const honey = await card("HONEY_SHARE");
    expect(
      within(honey).getByRole("button", { name: /table\.add_record/ }),
    ).toBeInTheDocument();
  });

  it("lets the office add and delete share types", async () => {
    renderPage();
    const row = await openVegetables();

    expect(
      within(await card("HARVEST_SHARE")).getByRole("button", {
        name: /table\.add_record/,
      }),
    ).toBeInTheDocument();
    expect(
      within(row).getByRole("button", { name: "table.delete" }),
    ).toBeInTheDocument();
  });

  /** Adds a share type to the harvest share card; returns its edit row. */
  async function addShareType(): Promise<HTMLElement> {
    await openVegetables();
    await userEvent.click(
      within(await card("HARVEST_SHARE")).getByRole("button", {
        name: /table\.add_record/,
      }),
    );
    const editing = screen
      .getByRole("button", { name: "table.save" })
      .closest("tr");
    if (!editing) throw new Error("No row is being edited");
    return editing;
  }

  it("starts a new share type with the farm's default jokers and donation jokers", async () => {
    tenantSettings.values = {
      default_amount_of_jokers: 5,
      uses_donation_jokers: true,
      default_amount_of_additional_donation_jokers: 2,
    };
    renderPage();

    const editing = await addShareType();

    expect(
      within(editing).getByLabelText("commissioning.amount_of_jokers"),
    ).toHaveValue("5");
    expect(
      within(editing).getByLabelText("commissioning.amount_of_donation_jokers"),
    ).toHaveValue("2");
  });

  it("starts a new share type without jokers where the farm uses none", async () => {
    tenantSettings.values = {
      uses_jokers: false,
      default_amount_of_jokers: 5,
      uses_donation_jokers: true,
    };
    renderPage();

    const editing = await addShareType();

    expect(
      within(editing).getByLabelText("commissioning.amount_of_jokers"),
    ).toHaveValue("0");
    expect(
      within(editing).getByLabelText("commissioning.amount_of_donation_jokers"),
    ).toHaveValue("0");
  });

  it("opens a share type's sizes from the button beside its active ones", async () => {
    api.listShareTypes.mockResolvedValue([
      {
        ...EGGS,
        name: "Chicken",
        active_sizes: [
          { size: "S", size_name: "" },
          { size: "M", size_name: "Family box, large" },
        ],
      },
    ]);
    renderPage();
    await screen.findByText("Chicken");

    // Each size is a line of its own: its translated code, or its name.
    const small = screen.getByText("commissioning.S");
    const family = screen.getByText("Family box, large");
    expect(small.parentElement).toBe(family.parentElement);
    expect(small.tagName).toBe("DIV");

    const cell = family.closest("td")!;
    await userEvent.click(
      within(cell).getByRole("button", {
        name: "commissioning.configure_variations",
      }),
    );

    expect(screen.getByTestId("sizes-modal")).toHaveTextContent("Chicken");
  });

  it.each([
    ["", false],
    ["Small share without potatoes", true],
  ])("widens the active sizes only for a name (named %j)", async (sizeName, wider) => {
    api.listShareTypes.mockResolvedValue([
      { ...EGGS, name: "Chicken", active_sizes: [{ size: "S", size_name: sizeName }] },
    ]);
    renderPage();
    const cell = (await screen.findByText(sizeName || "commissioning.S")).closest("td")!;

    const columns = cell.closest("table")!.querySelectorAll("col");
    const width = parseFloat(columns[cell.cellIndex]!.style.width);

    expect(width > 14).toBe(wider);
  });

  it("keeps a share type's active sizes once it is saved and the list reloads", async () => {
    let served = {
      ...EGGS,
      name: "Chicken",
      active_sizes: [
        { size: "S", size_name: "" },
        { size: "M", size_name: "Family box, large" },
      ],
      has_open_ended_variation: true,
    };
    api.listShareTypes.mockImplementation(async () => [served]);
    // Only the list works out the sizes; the update's response has none.
    api.updateShareType.mockImplementation(async (_id: string, changes: ShareType) => {
      served = { ...served, name: changes.name! };
      return { ...served, active_sizes: [], has_open_ended_variation: false };
    });
    renderPage();
    const row = (await screen.findByText("Chicken")).closest("tr")!;

    await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));
    const name = screen.getByLabelText("commissioning.name");
    await userEvent.clear(name);
    await userEvent.type(name, "Free-range eggs");
    const loads = api.listShareTypes.mock.calls.length;
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    const saved = (await screen.findByText("Free-range eggs")).closest("tr")!;
    await waitFor(() =>
      expect(api.listShareTypes.mock.calls.length).toBeGreaterThan(loads),
    );
    expect(within(saved).getByText("commissioning.S")).toBeInTheDocument();
    expect(within(saved).getByText("Family box, large")).toBeInTheDocument();
  });

  it("offers no sizes for a share type before it is saved", async () => {
    renderPage();

    const editing = await addShareType();

    expect(
      within(editing).queryByRole("button", {
        name: "commissioning.configure_variations",
      }),
    ).not.toBeInTheDocument();
  });

  it("lets the office rename a share type", async () => {
    renderPage();
    const row = await openVegetables();

    await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));

    const editing = screen.getByRole("button", { name: "table.save" }).closest("tr");
    if (!editing) throw new Error("No row is being edited");
    expect(within(editing).getByLabelText("commissioning.name")).toHaveValue(
      "Vegetables",
    );
  });

  it("lets the office set a share type's start and end", async () => {
    renderPage();
    const row = await openVegetables();

    await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));

    const editing = screen.getByRole("button", { name: "table.save" }).closest("tr")!;
    expect(within(editing).getByLabelText("configuration.valid_from")).toBeInTheDocument();
    expect(within(editing).getByLabelText("configuration.valid_until")).toBeInTheDocument();
  });

  it.each([
    [false, true],
    [true, false],
  ])(
    "lets the additional share flag change while no subscription holds the sizes (subscribed %s)",
    async (hasSubscriptions, editable) => {
      // The eggs have sizes, so they can't be deleted.
      api.listShareTypes.mockResolvedValue([
        { ...EGGS, can_be_deleted: false, has_subscriptions: hasSubscriptions },
      ]);
      renderPage();
      // Name and short name both read "Eggs".
      const row = (await screen.findAllByText("Eggs"))[0]!.closest("tr")!;

      await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));
      const editing = screen.getByRole("button", { name: "table.save" }).closest("tr")!;
      const flag = within(editing).getByRole<HTMLInputElement>("checkbox", {
        name: "commissioning.is_additional_share_type",
      });

      expect(flag.disabled).toBe(!editable);
    },
  );

  it.each([
    [false, 1],
    [true, 0],
  ])(
    "explains the additional share flag unless the farm imports its share amounts (import %s)",
    async (importsShares, hints) => {
      tenantSettings.values = { uploads_weekly_share_amount: importsShares };
      renderPage();
      await openVegetables();

      expect(
        within(await card("HARVEST_SHARE")).queryAllByRole("img", {
          name: "tooltip.is_additional_share_type",
        }),
      ).toHaveLength(hints);
    },
  );
});

describe("ConfigurationShareTypeVariations failed load", () => {
  const addShareOption = () =>
    screen.queryByRole("combobox", { name: "configuration.add_share_option" });

  it("says so, offers no share option to add, and loads again", async () => {
    api.listShareTypes.mockRejectedValueOnce(new Error("offline"));
    renderPage();

    await screen.findByText("table.load_failed_title");
    expect(addShareOption()).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    await openVegetables();
    expect(addShareOption()).toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });

  it("offers no share option to add while the share types load", async () => {
    api.listShareTypes.mockReturnValue(new Promise(() => {}));
    renderPage();

    await waitFor(() => expect(api.listShareTypes).toHaveBeenCalled());
    expect(addShareOption()).not.toBeInTheDocument();
  });

  it("says which card's share types could not be loaded", async () => {
    api.listShareTypes.mockImplementation(async (params?: { share_option?: string }) => {
      if (params?.share_option === "CHICKEN_SHARE") throw new Error("offline");
      return [VEGETABLES, EGGS].filter(
        (shareType) =>
          !params?.share_option || shareType.share_option === params.share_option,
      );
    });
    renderPage();
    await openVegetables();

    expect(
      await within(await card("CHICKEN_SHARE")).findByText("table.load_failed_title"),
    ).toBeInTheDocument();
    expect(
      within(await card("HARVEST_SHARE")).queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });
});

describe("ConfigurationShareTypeVariations where a host syncs the share types in", () => {
  beforeEach(() => {
    deployment.capabilities = { share_types: false };
  });

  it("shows only the share options that have share types and offers no other", async () => {
    renderPage();

    await card("CHICKEN_SHARE");
    await card("HARVEST_SHARE");
    for (const shareOption of SHARE_OPTIONS.filter(
      (option) => option !== "HARVEST_SHARE" && option !== "CHICKEN_SHARE",
    )) {
      expect(screen.queryByText(sectionTitle(shareOption))).not.toBeInTheDocument();
    }
    expect(
      screen.queryByRole("combobox", { name: "configuration.add_share_option" }),
    ).not.toBeInTheDocument();
  });

  it("lets the office edit share types but add and delete none", async () => {
    renderPage();
    const row = await openVegetables();

    expect(
      screen.queryByRole("button", { name: /table\.add_record/ }),
    ).not.toBeInTheDocument();
    expect(
      within(row).queryByRole("button", { name: "table.delete" }),
    ).not.toBeInTheDocument();
    expect(
      within(row).getByRole("button", { name: "table.edit" }),
    ).toBeInTheDocument();
  });

  it("keeps the synced name while the rest is edited", async () => {
    renderPage();
    const row = await openVegetables();

    await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));

    const editing = screen.getByRole("button", { name: "table.save" }).closest("tr");
    if (!editing) throw new Error("No row is being edited");
    expect(within(editing).getByLabelText("commissioning.short_name")).toHaveValue("Veg");
    expect(
      within(editing).queryByLabelText("commissioning.name"),
    ).not.toBeInTheDocument();
    expect(within(editing).getByText("Vegetables")).toBeInTheDocument();
  });

  it("keeps the synced start and end while the rest is edited", async () => {
    api.listShareTypes.mockResolvedValue([{ ...EGGS, valid_until: "2026-12-27" }]);
    api.updateShareType.mockReset().mockImplementation(async (_id, changes) => changes);
    renderPage();
    // Name and short name both read "Eggs".
    const row = (await screen.findAllByText("Eggs"))[0]!.closest("tr")!;

    await userEvent.click(within(row).getByRole("button", { name: "table.edit" }));
    const editing = screen.getByRole("button", { name: "table.save" }).closest("tr")!;
    expect(
      within(editing).queryByLabelText("configuration.valid_from"),
    ).not.toBeInTheDocument();
    expect(
      within(editing).queryByLabelText("configuration.valid_until"),
    ).not.toBeInTheDocument();
    const shortName = within(editing).getByLabelText("commissioning.short_name");
    await userEvent.clear(shortName);
    await userEvent.type(shortName, "Egg");
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() =>
      expect(api.updateShareType).toHaveBeenCalledWith(
        "st-eggs",
        expect.objectContaining({
          short_name: "Egg",
          valid_from: "2026-01-05",
          valid_until: "2026-12-27",
        }),
      ),
    );
  });
});
