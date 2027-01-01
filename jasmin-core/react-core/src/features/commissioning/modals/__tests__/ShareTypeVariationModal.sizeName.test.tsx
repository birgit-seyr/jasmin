/**
 * ShareTypeVariationModal: the name a size's row may carry, shown in place of
 * the size. Where jasmin offers the share types the office picks the size and
 * names the row, and a new row starts with its size's latest name; where a
 * host brings the sizes, the table shows the host's name read-only, or the
 * size where there is none. Rendered with the real EditableTable; the
 * generated client is the mocking boundary, and the sub-dialogs are stubs.
 *
 * The clock is frozen on Monday 5 October 2026.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/richText/RichTextEditor", () => ({ default: () => null }));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
    refreshTenant: async () => {},
  });
  return { useTenant: () => tenant };
});

const capabilities = vi.hoisted(() => ({
  withheld: {} as Record<string, boolean>,
}));
vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: (name: string) => !capabilities.withheld[name],
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

const api = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const listKey = (params?: unknown) => [
    "/api/commissioning/share_type_variations/",
    ...(params ? [params] : []),
  ];
  return {
    getCommissioningShareTypeVariationsListQueryKey: listKey,
    useCommissioningShareTypeVariationsList: (
      params: unknown,
      options?: { query?: { enabled?: boolean } },
    ) =>
      useQuery({
        queryKey: listKey(params),
        queryFn: () => api.list(params),
        enabled: options?.query?.enabled,
      }),
    commissioningShareTypeVariationsCreate: (data: unknown) => api.create(data),
    commissioningShareTypeVariationsPartialUpdate: (id: string, data: unknown) =>
      api.update(id, data),
    commissioningShareTypeVariationsDestroy: vi.fn(),
    getCommissioningShareTypesRetrieveQueryOptions: (id: string) => ({
      queryKey: ["/api/commissioning/share_types/", id],
      queryFn: async () => ({ id, amount_of_jokers: 0, amount_of_donation_jokers: 0 }),
    }),
    useCommissioningCratesList: (params: unknown) =>
      useQuery({
        queryKey: ["/api/commissioning/crates/", params],
        queryFn: async () => [],
      }),
  };
});

vi.mock("@features/commissioning/modals/prices/ShareTypeVariationPriceModal", () => ({
  default: (props: { open: boolean; share_type_variation_name: string }) =>
    props.open ? <div data-testid="price-modal">{props.share_type_variation_name}</div> : null,
}));

vi.mock("@features/commissioning/modals/ShareTypeVariationTargetWeightModal", () => ({
  default: (props: { open: boolean; share_type_variation_name: string }) =>
    props.open ? (
      <div data-testid="target-weight-modal">{props.share_type_variation_name}</div>
    ) : null,
}));

vi.mock("../VirtualComponentModal", () => ({
  default: (props: {
    open: boolean;
    share_type_variation_size: string | null;
    share_type_variation_size_name: string | null;
  }) =>
    props.open ? (
      <div
        data-testid="components-modal"
        data-size={props.share_type_variation_size}
        data-size-name={props.share_type_variation_size_name}
      />
    ) : null,
}));

import ShareTypeVariationModal from "../ShareTypeVariationModal";

// ── Fixtures ────────────────────────────────────────────────────────────────

const NOW = new Date(2026, 9, 5, 12, 0);

type Variation = Record<string, unknown> & { id: string };

function variation(overrides: Partial<Variation> & { id: string }): Variation {
  return {
    share_type: "st-veg",
    variation_type: "physical",
    size: "M",
    size_name: "",
    sort_order: 2,
    valid_from: "2026-01-05",
    valid_until: null,
    capacity: 100,
    active_target_weight: "2.500",
    description: "",
    picture: null,
    can_be_deleted: true,
    subscriptions_valid_until_max: null,
    has_open_ended_subscription: false,
    ...overrides,
  };
}

// M runs all year under a name of its own.
const MEDIUM = variation({ id: "v-m", size_name: "Familienkiste", can_be_deleted: false });
// S changed its name for the autumn.
const SMALL_SPRING = variation({
  id: "v-s-spring",
  size: "S",
  size_name: "Kleine Kiste",
  sort_order: 1,
  valid_until: "2026-10-11",
  capacity: 60,
});
const SMALL_AUTUMN = variation({
  id: "v-s-autumn",
  size: "S",
  size_name: "Herbstkiste",
  sort_order: 1,
  valid_from: "2026-10-19",
  capacity: 50,
});
// L has no name.
const LARGE = variation({ id: "v-l", size: "L", sort_order: 3, capacity: 40 });

let serverRows: Variation[] = [];

// ── Helpers ─────────────────────────────────────────────────────────────────

function renderModal() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ShareTypeVariationModal
        open
        onClose={vi.fn()}
        share_type="st-veg"
        share_type_name="Vegetables"
      />
    </QueryClientProvider>,
  );
}

const table = () => {
  const element = document.querySelector<HTMLElement>(".ant-table-tbody");
  if (!element) throw new Error("No table is shown");
  return element;
};

/** The saved row of a variation, found by its capacity (unique per fixture). */
function rowWithCapacity(capacity: number): HTMLElement {
  const row = within(table())
    .getAllByRole("row")
    .find((candidate) => within(candidate).queryByText(String(capacity), { exact: true }));
  if (!row) throw new Error(`No row has capacity ${capacity}`);
  return row;
}

function editingRow(): HTMLElement {
  const row = screen.getByRole("button", { name: "table.save" }).closest("tr");
  if (!row) throw new Error("No row is being edited");
  return row;
}

async function pickSize(size: string) {
  await userEvent.click(within(editingRow()).getByRole("combobox", { name: "commissioning.size" }));
  const option = await waitFor(() => {
    const match = Array.from(
      document.querySelectorAll<HTMLElement>(
        ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option",
      ),
    ).find((item) => item.getAttribute("title") === `commissioning.${size}`);
    if (!match) throw new Error(`No ${size} is offered`);
    return match;
  });
  await userEvent.click(option);
}

async function pickValidFrom(isoDate: string) {
  await userEvent.click(within(editingRow()).getByLabelText("configuration.valid_from"));
  const open = Array.from(document.querySelectorAll<HTMLElement>(".ant-picker-dropdown")).filter(
    (dropdown) => !dropdown.classList.contains("ant-picker-dropdown-hidden"),
  );
  const cell = open[open.length - 1]?.querySelector<HTMLElement>(`td[title="${isoDate}"]`);
  if (!cell) throw new Error(`No calendar cell for ${isoDate}`);
  await userEvent.click(cell);
}

const nameInput = () => within(editingRow()).getByLabelText("commissioning.size_name");

async function typeInto(label: string, text: string) {
  const input = within(editingRow()).getByLabelText(label);
  await userEvent.clear(input);
  await userEvent.type(input, text);
}

const headers = () =>
  screen.getAllByRole("columnheader").map((header) => header.textContent ?? "");

async function loaded() {
  await waitFor(() => rowWithCapacity(100));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  capabilities.withheld = {};
  serverRows = [MEDIUM, SMALL_SPRING, SMALL_AUTUMN, LARGE];
  api.list.mockReset().mockImplementation(async () => [...serverRows]);
  api.create.mockReset().mockImplementation(async (data: Variation) => {
    const saved = { ...variation({ id: "v-new" }), ...data, id: "v-new" };
    serverRows = [saved, ...serverRows];
    return saved;
  });
  api.update.mockReset().mockImplementation(async (id: string, data: Variation) => {
    serverRows = serverRows.map((row) => (row.id === id ? { ...row, ...data, id } : row));
    return serverRows.find((row) => row.id === id);
  });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("ShareTypeVariationModal failed load", () => {
  it("says the sizes could not be loaded and loads them again", async () => {
    api.list.mockRejectedValueOnce(new Error("offline"));
    renderModal();

    await screen.findByText("table.load_failed_title");
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    await loaded();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });
});

// ── Standalone ──────────────────────────────────────────────────────────────

describe("ShareTypeVariationModal size names where jasmin offers the share types", () => {
  it("shows the size and, beside it, the row's name where it has one", async () => {
    renderModal();
    await loaded();

    expect(headers()).toEqual(
      expect.arrayContaining(["commissioning.size", "commissioning.size_name"]),
    );
    const medium = rowWithCapacity(100);
    expect(within(medium).getByText("commissioning.M")).toBeInTheDocument();
    expect(within(medium).getByText("Familienkiste")).toBeInTheDocument();
    const large = rowWithCapacity(40);
    expect(within(large).getByText("commissioning.L")).toBeInTheDocument();
    expect(within(large).queryByText("Familienkiste")).not.toBeInTheDocument();
  });

  it("saves a row's new name", async () => {
    renderModal();
    await loaded();

    await userEvent.click(within(rowWithCapacity(40)).getByRole("button", { name: "table.edit" }));
    await typeInto("commissioning.size_name", "Großfamilie");
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
    expect(api.update.mock.calls[0]).toEqual([
      "v-l",
      expect.objectContaining({ size_name: "Großfamilie" }),
    ]);
    await waitFor(() =>
      expect(within(rowWithCapacity(40)).getByText("Großfamilie")).toBeInTheDocument(),
    );
  });

  it("starts a new row with the name of its size's latest row, and saves it", async () => {
    renderModal();
    await loaded();

    await userEvent.click(screen.getByRole("button", { name: /table\.add_record/ }));
    await pickSize("S");
    expect(nameInput()).toHaveValue("Herbstkiste");
    await pickSize("M");
    expect(nameInput()).toHaveValue("Familienkiste");
    await pickSize("L");
    expect(nameInput()).toHaveValue("");

    await pickSize("M");
    await pickValidFrom("2026-11-02");
    await typeInto("commissioning.sort_order", "2");
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() => expect(api.create).toHaveBeenCalledTimes(1));
    expect(api.create.mock.calls[0]![0]).toEqual(
      expect.objectContaining({ size: "M", size_name: "Familienkiste" }),
    );
  });

  it("keeps a name the office typed when it picks another size", async () => {
    renderModal();
    await loaded();

    await userEvent.click(screen.getByRole("button", { name: /table\.add_record/ }));
    await pickSize("S");
    await typeInto("commissioning.size_name", "Wochenkiste");
    await pickSize("M");

    expect(nameInput()).toHaveValue("Wochenkiste");
  });

  it("titles the sub-dialogs of a size by its name, or by the size without one", async () => {
    renderModal();
    await loaded();

    await userEvent.click(
      within(rowWithCapacity(100)).getByRole("button", { name: "commissioning.configure_prices" }),
    );
    expect(screen.getByTestId("price-modal")).toHaveTextContent("Familienkiste");

    await userEvent.click(
      within(rowWithCapacity(40)).getByRole("button", {
        name: "commissioning.configure_target_weights",
      }),
    );
    expect(screen.getByTestId("target-weight-modal")).toHaveTextContent("commissioning.L");

    await userEvent.click(
      within(rowWithCapacity(100)).getByRole("button", {
        name: "commissioning.virtual_components_button.physical",
      }),
    );
    const components = screen.getByTestId("components-modal");
    expect(components).toHaveAttribute("data-size", "M");
    expect(components).toHaveAttribute("data-size-name", "Familienkiste");
  });
});

// ── Inside a host ───────────────────────────────────────────────────────────

describe("ShareTypeVariationModal size names where a host brings the sizes", () => {
  beforeEach(() => {
    capabilities.withheld = { share_types: true };
  });

  it("shows the host's name in place of the size, and the size where there is none", async () => {
    renderModal();
    await loaded();

    expect(headers()).toContain("commissioning.size_name");
    expect(headers()).not.toContain("commissioning.size");
    const medium = rowWithCapacity(100);
    expect(within(medium).getByText("Familienkiste")).toBeInTheDocument();
    expect(within(medium).queryByText("commissioning.M")).not.toBeInTheDocument();
    expect(within(rowWithCapacity(40)).getByText("commissioning.L")).toBeInTheDocument();
  });

  it("leaves the name to the host when the office edits a size", async () => {
    renderModal();
    await loaded();

    await userEvent.click(within(rowWithCapacity(100)).getByRole("button", { name: "table.edit" }));
    expect(within(editingRow()).queryByLabelText("commissioning.size_name")).toBeNull();
    expect(within(editingRow()).queryByRole("combobox", { name: "commissioning.size" })).toBeNull();
    await typeInto("commissioning.capacity", "120");
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
    expect(api.update.mock.calls[0]![1]).not.toHaveProperty("size_name");
    expect(within(rowWithCapacity(120)).getByText("Familienkiste")).toBeInTheDocument();
  });
});
