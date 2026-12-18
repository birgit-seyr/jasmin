/**
 * ShareTypeVariationModal: which sizes can be composed of others, and what a
 * composed size is made of, written in its row. Rendered with the real
 * EditableTable; the generated client is the mocking boundary, answering from
 * an in-memory server, and the sub-dialogs are stubs.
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

vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: () => true,
}));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

const api = vi.hoisted(() => ({ list: vi.fn(), update: vi.fn() }));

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
    commissioningShareTypeVariationsCreate: vi.fn(),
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
  default: () => null,
}));

vi.mock("@features/commissioning/modals/ShareTypeVariationTargetWeightModal", () => ({
  default: () => null,
}));

vi.mock("../VirtualComponentModal", () => ({
  default: (props: { visible: boolean; onSave: () => void }) =>
    props.visible ? (
      <button type="button" onClick={props.onSave}>
        Save components
      </button>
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
    active_target_weight: null,
    description: "",
    picture: null,
    can_be_deleted: true,
    subscriptions_valid_until_max: null,
    has_open_ended_subscription: false,
    is_component: false,
    components: [],
    ...overrides,
  };
}

const SMALL = variation({ id: "v-s", size: "S", sort_order: 1, capacity: 50 });
const MEDIUM = variation({ id: "v-m", size: "M", sort_order: 2, capacity: 100 });
const LARGE = variation({
  id: "v-l",
  size: "L",
  sort_order: 3,
  capacity: 30,
  variation_type: "virtual",
  components: [
    { size: "S", size_name: "", quantity: 1 },
    { size: "M", size_name: "Family box", quantity: 2 },
  ],
});

let serverRows: Variation[] = [];

// ── Helpers ─────────────────────────────────────────────────────────────────

async function renderModal() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ShareTypeVariationModal
        visible
        onClose={vi.fn()}
        share_type="st-veg"
        share_type_name="Vegetables"
      />
    </QueryClientProvider>,
  );
  await waitFor(() => rowWithCapacity(100));
}

/** The saved row of a variation, found by its capacity (unique per fixture). */
function rowWithCapacity(capacity: number): HTMLElement {
  const row = screen
    .getAllByRole("row")
    .find((candidate) => within(candidate).queryByText(String(capacity), { exact: true }));
  if (!row) throw new Error(`No row has capacity ${capacity}`);
  return row;
}

const PHYSICAL_SIZE = "commissioning.virtual_components_button.physical";
const COMPOSED_SIZE = "commissioning.virtual_components_button.virtual";

const composeButton = (capacity: number) =>
  within(rowWithCapacity(capacity)).queryByRole("button", {
    name: /^commissioning\.virtual_components_button\./,
  });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  serverRows = [SMALL, MEDIUM];
  api.list.mockReset().mockImplementation(async () => [...serverRows]);
  api.update.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

// ── Which sizes can be composed ─────────────────────────────────────────────

describe("ShareTypeVariationModal composing sizes", () => {
  it("offers components to every size with another one beside it, the smallest too", async () => {
    await renderModal();

    expect(composeButton(50)).toHaveAccessibleName(PHYSICAL_SIZE);
    expect(composeButton(100)).toHaveAccessibleName(PHYSICAL_SIZE);
  });

  it("offers none to a size whose only other sizes are composed, which keep theirs", async () => {
    serverRows = [MEDIUM, LARGE];
    await renderModal();

    expect(composeButton(100)).toBeNull();
    expect(composeButton(30)).toHaveAccessibleName(COMPOSED_SIZE);
  });

  it("offers none to a size that is part of another, unless it is composed already", async () => {
    serverRows = [
      SMALL,
      { ...MEDIUM, is_component: true },
      { ...LARGE, is_component: true },
    ];
    await renderModal();

    expect(composeButton(100)).toBeNull();
    expect(composeButton(50)).toHaveAccessibleName(PHYSICAL_SIZE);
    expect(composeButton(30)).toHaveAccessibleName(COMPOSED_SIZE);
  });
});

// ── What a composed size is made of ─────────────────────────────────────────

describe("ShareTypeVariationModal compositions", () => {
  it("writes the parts beside the button, by their names where set", async () => {
    serverRows = [SMALL, MEDIUM, LARGE];
    await renderModal();

    expect(composeButton(30)!.closest("td")).toHaveTextContent(
      /^commissioning\.composed_of 1 × commissioning\.S \+ 2 × Family box$/,
    );
    expect(composeButton(100)!.closest("td")).toHaveTextContent(/^$/);
  });

  it("writes a fractional quantity in the tenant's number format", async () => {
    serverRows = [
      MEDIUM,
      { ...LARGE, components: [{ size: "M", size_name: "", quantity: 1.5 }] },
    ];
    await renderModal();

    expect(
      within(rowWithCapacity(30)).getByText("1,50 × commissioning.M"),
    ).toBeInTheDocument();
  });

  it("shows a composition as soon as its components are saved", async () => {
    await renderModal();
    await userEvent.click(composeButton(100)!);
    // What the backend answers once M is packed from two S.
    serverRows = [
      { ...SMALL, is_component: true },
      {
        ...MEDIUM,
        variation_type: "virtual",
        components: [{ size: "S", size_name: "Small box", quantity: 2 }],
      },
    ];

    await userEvent.click(screen.getByRole("button", { name: "Save components" }));

    expect(
      await within(rowWithCapacity(100)).findByText("2 × Small box"),
    ).toBeInTheDocument();
    expect(composeButton(50)).toBeNull();
  });

  it("lets a part be composed once its composed size's row no longer holds it", async () => {
    serverRows = [SMALL, { ...MEDIUM, is_component: true }, LARGE];
    // The backend counts a row as a part by the composed row's period.
    api.update.mockImplementation(async () => {
      serverRows = [SMALL, MEDIUM, LARGE];
      return LARGE;
    });
    await renderModal();
    expect(composeButton(100)).toBeNull();

    await userEvent.click(
      within(rowWithCapacity(30)).getByRole("button", { name: "table.edit" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() =>
      expect(composeButton(100)).toHaveAccessibleName(PHYSICAL_SIZE),
    );
  });

  it("drops a part from its composed size once the part's period is over before it", async () => {
    serverRows = [{ ...MEDIUM, is_component: true }, LARGE];
    api.update.mockImplementation(async () => {
      serverRows = [
        MEDIUM,
        { ...LARGE, components: [{ size: "S", size_name: "", quantity: 1 }] },
      ];
      return MEDIUM;
    });
    await renderModal();
    expect(within(rowWithCapacity(30)).getByText(/Family box/)).toBeInTheDocument();

    await userEvent.click(
      within(rowWithCapacity(100)).getByRole("button", { name: "table.edit" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    await waitFor(() =>
      expect(within(rowWithCapacity(30)).queryByText(/Family box/)).toBeNull(),
    );
  });

  it("names a part anew as soon as its row is renamed", async () => {
    serverRows = [{ ...MEDIUM, size_name: "Family box", is_component: true }, LARGE];
    api.update.mockImplementation(async (_id: string, changes: Variation) => {
      const renamed = { ...serverRows[0], ...changes, id: "v-m" };
      serverRows = [
        renamed,
        {
          ...LARGE,
          components: [{ size: "M", size_name: changes.size_name, quantity: 2 }],
        },
      ];
      return renamed;
    });
    await renderModal();

    await userEvent.click(
      within(rowWithCapacity(100)).getByRole("button", { name: "table.edit" }),
    );
    const name = screen.getByLabelText("commissioning.size_name");
    await userEvent.clear(name);
    await userEvent.type(name, "Party box");
    await userEvent.click(screen.getByRole("button", { name: "table.save" }));

    expect(
      await within(rowWithCapacity(30)).findByText("2 × Party box"),
    ).toBeInTheDocument();
  });
});
