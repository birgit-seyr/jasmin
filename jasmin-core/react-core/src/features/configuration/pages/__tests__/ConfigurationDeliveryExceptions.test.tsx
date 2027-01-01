/**
 * ConfigurationDeliveryExceptions: the sizes a delivery pause is picked for,
 * and what the page tells its table about a failed load. The table is stubbed
 * to capture its props.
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

const periods = vi.hoisted(() => ({ isError: false, refetch: vi.fn() }));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningDeliveryExceptionPeriodsList: () => ({
    data: periods.isError ? undefined : [],
    refetch: periods.refetch,
    isLoading: false,
    isError: periods.isError,
  }),
  commissioningDeliveryExceptionPeriodsCreate: vi.fn(),
  commissioningDeliveryExceptionPeriodsDestroy: vi.fn(),
  commissioningDeliveryExceptionPeriodsPartialUpdate: vi.fn(),
}));

vi.mock("@shared/auth", () => ({ useRoles: () => ({ isOffice: true }) }));

interface TableProps {
  columns: EditableColumnConfig[];
  loadError?: boolean;
  onRetry?: () => void;
}
let tableProps: TableProps = { columns: [] };
vi.mock("@shared/tables", () => ({
  EditableTable: (props: TableProps) => {
    tableProps = props;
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
  tableProps.columns.find((column) => column.key === "share_type_variation_string");

const sizeOptionLabels = () => {
  const options = sizeColumn()?.options;
  return Array.isArray(options) ? options.map((option) => option.label) : undefined;
};

beforeEach(() => {
  tableProps = { columns: [] };
  periods.isError = false;
  periods.refetch.mockReset();
});

describe("ConfigurationDeliveryExceptions load", () => {
  it("tells the table a failed load and loads again on its retry", () => {
    periods.isError = true;

    render(<ConfigurationDeliveryExceptions />);

    expect(tableProps.loadError).toBe(true);
    tableProps.onRetry!();
    expect(periods.refetch).toHaveBeenCalledTimes(1);
  });

  it("reports no failure for a farm without delivery pauses", () => {
    render(<ConfigurationDeliveryExceptions />);

    expect(tableProps.loadError).toBe(false);
  });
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
