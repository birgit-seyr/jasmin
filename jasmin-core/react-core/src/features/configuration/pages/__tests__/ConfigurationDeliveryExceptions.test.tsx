/**
 * ConfigurationDeliveryExceptions: the sizes a delivery pause is picked for.
 * The table is stubbed to capture its columns; the page's size select is what
 * is under test.
 */

import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { EditableColumnConfig } from "@shared/tables/BasicEditableTable/types";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const variations = vi.hoisted(() => ({ rows: [] as Record<string, unknown>[] }));

vi.mock("@features/commissioning/hooks", () => ({
  useShareTypeVariations: () => ({ shareTypeVariations: variations.rows }),
}));

vi.mock("@features/commissioning/components/OpenShareTypeVariationsButton", () => ({
  default: () => null,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningDeliveryExceptionPeriodsList: () => ({
    data: [],
    refetch: vi.fn(),
    isLoading: false,
  }),
  commissioningDeliveryExceptionPeriodsCreate: vi.fn(),
  commissioningDeliveryExceptionPeriodsDestroy: vi.fn(),
  commissioningDeliveryExceptionPeriodsPartialUpdate: vi.fn(),
}));

vi.mock("@shared/auth", () => ({ useRoles: () => ({ isOffice: true }) }));

let capturedColumns: EditableColumnConfig[] = [];
vi.mock("@shared/tables", () => ({
  EditableTable: (props: { columns: EditableColumnConfig[] }) => {
    capturedColumns = props.columns;
    return null;
  },
  isUnprotectedRow: () => true,
  permissionsWithDeletable: () => ({}),
  wrapApiFunctions: (functions: unknown) => functions,
}));

vi.mock("@shared/ui", () => ({
  DateRangeStatusLegend: () => null,
  ExplainerText: () => null,
  PageHeader: () => null,
}));

vi.mock("@hooks/index", () => ({
  useInvalidateAfterTableMutation: () => ({
    onSaveSuccess: vi.fn(),
    onDeleteSuccess: vi.fn(),
  }),
  useNoteColumn: () => ({ noteColumn: { key: "note", dataIndex: "note" } }),
  useShareTypeVariationSizeOptions: () => ({
    getShareTypeVariationSizeLabel: (size: string, sizeName?: string) =>
      sizeName || `label.${size}`,
  }),
  useVariationLabel: () => (value: string) => value,
}));

vi.mock("@hooks/columns/useActiveStatusColumn", () => ({
  useActiveStatusColumn: () => ({ key: "status", dataIndex: "status" }),
}));

vi.mock("@hooks/columns/useTimeBoundColumns", () => ({
  useTimeBoundColumns: () => ({
    validFromColumn: { key: "valid_from", dataIndex: "valid_from" },
    validUntilColumn: { key: "valid_until", dataIndex: "valid_until" },
  }),
}));

import ConfigurationDeliveryExceptions from "../ConfigurationDeliveryExceptions";

const sizeColumn = () =>
  capturedColumns.find((column) => column.key === "share_type_variation_string");

const sizeOptionLabels = () => {
  const options = sizeColumn()?.options;
  return Array.isArray(options) ? options.map((option) => option.label) : undefined;
};

beforeEach(() => {
  capturedColumns = [];
});

describe("ConfigurationDeliveryExceptions size select", () => {
  it("offers a named size by its name and an unnamed one by its size's label", () => {
    variations.rows = [
      { value: "v-s", share_type_name: "Gemüse", size: "S", size_name: "Familienkiste" },
      { value: "v-m", share_type_name: "Gemüse", size: "M", size_name: "" },
      { value: "v-one", share_type_name: "Brot", size: "ONE_SIZE", size_name: "" },
    ];

    render(<ConfigurationDeliveryExceptions />);

    expect(sizeOptionLabels()).toEqual([
      "Gemüse Familienkiste",
      "Gemüse label.M",
      "Brot label.ONE_SIZE",
    ]);
  });

  it.each([
    ["", false],
    ["Kleiner Anteil ohne Kartoffeln", true],
  ])("widens its column only for a name (named %j)", (sizeName, wider) => {
    variations.rows = [
      { value: "v-s", share_type_name: "Gemüse", size: "S", size_name: sizeName },
    ];

    render(<ConfigurationDeliveryExceptions />);

    expect(parseFloat(String(sizeColumn()?.width)) > 14).toBe(wider);
  });
});
