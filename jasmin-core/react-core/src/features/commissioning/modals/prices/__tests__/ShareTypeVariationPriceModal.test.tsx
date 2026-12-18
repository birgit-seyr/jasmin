/**
 * Column-gating test for ``ShareTypeVariationPriceModal``.
 *
 * The ``solidarity_min_price_per_delivery`` column is spread into the price
 * grid ONLY when ``allows_solidarity_pricing`` is on. This pins that gate.
 *
 * Strategy: stub ``TimeBoundEditorModal`` (the generic shell that renders the real
 * AntD ``EditableTable`` — which hangs vitest, see the project note) so we can
 * capture the ``columns`` prop the modal builds and assert on its shape WITHOUT
 * mounting a table. Every hook the modal reads is mocked at the ``@hooks/index``
 * boundary; ``useTenant().getSetting`` is the toggle under test.
 */
import { describe, expect, it, vi, afterEach, beforeEach } from "vitest";
import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// ── Tenant setting toggle (the thing under test) ───────────────────────────
const getSettingMock = vi.fn();
// Whether jasmin runs standalone (share types its own) or inside a host.
let offersShareTypes = true;
vi.mock("@hooks/index", () => ({
  useTenant: () => ({ getSetting: getSettingMock, refreshTenant: vi.fn() }),
  useCapability: () => offersShareTypes,
  useCurrency: () => ({ currencySymbol: "€" }),
  useDateFormat: () => ({ dateFormat: "DD.MM.YYYY" }),
  // Only its `shares` rate is read, and only to forward as a prop to the
  // stubbed editor shell — the value is irrelevant to the column assertions.
  useDefaultTaxRates: () => ({ shares: 7 }),
  // Column hooks return inert column stubs — their concrete shape is
  // irrelevant to this test, which only inspects the solidarity column.
  useActiveStatusColumn: () => ({ key: "active", dataIndex: "active" }),
  useTimeBoundColumns: (options: { withinPeriod?: unknown }) => {
    capturedWithinPeriod = options.withinPeriod;
    return {
      validFromColumn: { key: "valid_from", dataIndex: "valid_from" },
      validUntilColumn: { key: "valid_until", dataIndex: "valid_until" },
    };
  },
}));
// The period the modal keeps the price dates in; read lazily by the mock.
let capturedWithinPeriod: unknown = undefined;

// Generated API fns referenced only as props on the shell — inert stubs.
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningShareTypeVariationPriceCreate: vi.fn(),
  commissioningShareTypeVariationPriceDestroy: vi.fn(),
  commissioningShareTypeVariationPricePartialUpdate: vi.fn(),
  getCommissioningShareTypeVariationPriceListQueryKey: vi.fn(),
  useCommissioningShareTypeVariationPriceList: vi.fn(),
}));

// The solidarity toggle persists via this mutation hook — stub it so the modal
// renders without a QueryClientProvider (columns are the thing under test).
vi.mock("@shared/api/generated/tenants/tenants", () => ({
  useTenantsSettingsUpdateCurrentSettingsUpdate: () => ({
    mutate: vi.fn(),
    isPending: false,
  }),
}));

vi.mock("@shared/ui", () => ({
  ToolTipIcon: () => null,
}));

// ── Capture the columns the modal hands the (stubbed) editor shell ─────────
let capturedColumns: EditableColumnConfig[] = [];
let capturedProps: {
  onSave?: () => void;
  api?: unknown;
  editOnly?: boolean;
  intro?: ReactNode;
}[] = [];
vi.mock("../../TimeBoundEditorModal", () => ({
  default: (props: {
    columns: EditableColumnConfig[];
    onSave?: () => void;
    api?: unknown;
    editOnly?: boolean;
    intro?: ReactNode;
  }) => {
    capturedColumns = props.columns;
    capturedProps.push(props);
    return <div data-testid="price-editor-shell" />;
  },
}));

import ShareTypeVariationPriceModal from "../ShareTypeVariationPriceModal";

const SOLIDARITY_COL = "solidarity_min_price_per_delivery";

function modal(onSave?: () => void): ReactElement {
  return (
    <ShareTypeVariationPriceModal
      visible
      onClose={vi.fn()}
      onSave={onSave}
      share_type_variation="stv-1"
      share_type_variation_name="Gemüse M"
      sizeValidity={{ valid_from: "2026-03-02", valid_until: "2026-06-28" }}
    />
  );
}

function renderModal(onSave?: () => void) {
  return render(modal(onSave));
}

beforeEach(() => {
  capturedColumns = [];
  capturedProps = [];
  offersShareTypes = true;
  getSettingMock.mockReset();
});

describe("ShareTypeVariationPriceModal — solidarity column gating", () => {
  it("includes the solidarity_min column when allows_solidarity_pricing is ON", () => {
    getSettingMock.mockImplementation((key: string) =>
      key === "allows_solidarity_pricing" ? true : undefined,
    );

    renderModal();

    const dataIndexes = capturedColumns.map((c) => c.dataIndex);
    expect(dataIndexes).toContain(SOLIDARITY_COL);
    // The reference price column is always present, regardless of the toggle.
    expect(dataIndexes).toContain("price_per_delivery");
  });

  it("omits the solidarity_min column when allows_solidarity_pricing is OFF", () => {
    getSettingMock.mockImplementation((key: string, fallback?: unknown) =>
      // Mirror the component's getSetting(key, false) default.
      key === "allows_solidarity_pricing" ? false : fallback,
    );

    renderModal();

    const dataIndexes = capturedColumns.map((c) => c.dataIndex);
    expect(dataIndexes).not.toContain(SOLIDARITY_COL);
    // The reference price column survives the toggle being off.
    expect(dataIndexes).toContain("price_per_delivery");
  });
});

describe("ShareTypeVariationPriceModal — dates", () => {
  it("keeps the dates of a price within its size's validity", () => {
    renderModal();

    expect(capturedWithinPeriod).toEqual({
      valid_from: "2026-03-02",
      valid_until: "2026-06-28",
    });
  });
});

describe("ShareTypeVariationPriceModal — editor wiring", () => {
  it("hands the caller's onSave to the editor, so the variation list reloads after a price change", () => {
    const onSave = vi.fn();

    renderModal(onSave);

    expect(capturedProps.at(-1)?.onSave).toBe(onSave);
  });

  it("keeps the editor's API functions the same object across renders", () => {
    const { rerender } = renderModal();
    rerender(modal());

    expect(capturedProps.length).toBeGreaterThan(1);
    expect(capturedProps.at(-1)?.api).toBe(capturedProps[0]!.api);
  });
});

describe("ShareTypeVariationPriceModal — prices from a host", () => {
  const disabledOf = (dataIndex: string) =>
    capturedColumns.find((column) => column.dataIndex === dataIndex)?.disabled;

  it("leaves only the sum of article prices to edit, and no rows to add or delete", () => {
    offersShareTypes = false;

    renderModal();

    expect(capturedProps.at(-1)?.editOnly).toBe(true);
    expect(disabledOf("price_sum_articles")).toBeTypeOf("function");
    expect(disabledOf("price_per_delivery")).toBe(true);
    expect(disabledOf("valid_from")).toBe(true);
    expect(disabledOf("tax_rate")).toBe(true);
  });

  it("drops the explanation, the switches and the solidarity prices", () => {
    offersShareTypes = false;
    getSettingMock.mockImplementation(
      (key: string) =>
        key === "allows_solidarity_pricing" ||
        key === "trial_subscriptions_have_different_prices",
    );

    renderModal();

    expect(capturedProps.at(-1)?.intro).toBeUndefined();
    expect(capturedColumns.map((column) => column.dataIndex)).toEqual([
      "active",
      "valid_from",
      "valid_until",
      "price_per_delivery",
      "price_sum_articles",
      "tax_rate",
    ]);
  });

  it.each([
    ["21.40", "7.00", /20[.,]00/],
    // A half cent rounds up, as the backend's net price does.
    ["2.01", "100.00", /1[.,]01/],
  ])("shows %s at %s %% net of its tax rate", (gross, taxRate, net) => {
    offersShareTypes = false;

    renderModal();
    const priceColumn = capturedColumns.find(
      (column) => column.dataIndex === "price_per_delivery",
    )!;
    const { container } = render(
      <>
        {priceColumn.render?.(
          gross,
          { key: "p1", price_per_delivery: gross, tax_rate: taxRate },
          0,
        )}
      </>,
    );

    expect(priceColumn.title).toBe("commissioning.price_netto");
    expect(container.textContent).toMatch(net);
  });

  it("keeps every price editable when jasmin runs on its own", () => {
    renderModal();

    expect(capturedProps.at(-1)?.editOnly).toBe(false);
    expect(disabledOf("price_per_delivery")).not.toBe(true);
  });
});

describe("ShareTypeVariationPriceModal — sum of article prices", () => {
  beforeEach(() => {
    // Wednesday 13 May 2026; the week runs from the 11th to the 17th.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 4, 13, 12));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  // A saved row holds ISO dates; a row in edit holds the display format, where
  // a day of 21 or later must not pass by comparing characters.
  it.each([
    [false, "2026-05-10", true],
    [false, "2026-05-17", false],
    [false, "2026-08-30", false],
    [false, null, false],
    [false, "10.05.2026", true],
    [false, "17.05.2026", false],
    [false, "26.04.2026", true],
    [false, "24.05.2026", false],
    [true, "2026-05-10", true],
    [true, "2026-05-17", false],
    [true, "03.01.2027", false],
  ])(
    "prices from a host %s: a row until %s is locked: %s",
    (fromHost, validUntil, locked) => {
      offersShareTypes = !fromHost;

      renderModal();
      const disabled = capturedColumns.find(
        (column) => column.dataIndex === "price_sum_articles",
      )?.disabled;

      expect(typeof disabled).toBe("function");
      expect(
        (disabled as (record: TableRecord) => boolean)({
          key: "p1",
          valid_until: validUntil,
        }),
      ).toBe(locked);
    },
  );
});
