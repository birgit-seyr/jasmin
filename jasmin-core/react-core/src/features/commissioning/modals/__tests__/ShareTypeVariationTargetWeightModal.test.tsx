/**
 * ShareTypeVariationTargetWeightModal: the target weights of one size, edited
 * in the time-bound editor shell. The shell is stubbed to capture what the
 * modal hands it; the shell itself is tested in TimeBoundEditorModal.test.
 */
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import type { ValidityWindow } from "@shared/utils/validityRange";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The options the modal hands the date columns.
const timeBound = vi.hoisted(() => ({
  options: null as { withinPeriod?: ValidityWindow | null } | null,
}));
vi.mock("@hooks/index", () => ({
  useNumberFormat: () => ({
    format: (value: number, decimals: number) =>
      value.toFixed(decimals).replace(".", ","),
  }),
  useActiveStatusColumn: () => ({ key: "active", dataIndex: "active" }),
  useTimeBoundColumns: (options: typeof timeBound.options) => {
    timeBound.options = options;
    return {
      validFromColumn: { key: "valid_from", dataIndex: "valid_from" },
      validUntilColumn: { key: "valid_until", dataIndex: "valid_until" },
    };
  },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningShareTypeVariationTargetWeightsCreate: vi.fn(),
  commissioningShareTypeVariationTargetWeightsDestroy: vi.fn(),
  commissioningShareTypeVariationTargetWeightsPartialUpdate: vi.fn(),
  getCommissioningShareTypeVariationTargetWeightsListQueryKey: vi.fn(),
  useCommissioningShareTypeVariationTargetWeightsList: vi.fn(),
}));

type ShellProps = {
  fkField: string;
  fkValue: string | null;
  intro: ReactNode;
  columns: EditableColumnConfig<TableRecord>[];
  onSave?: () => void;
};
let shell: ShellProps | null = null;
vi.mock("../TimeBoundEditorModal", () => ({
  default: (props: ShellProps) => {
    shell = props;
    return null;
  },
}));

import ShareTypeVariationTargetWeightModal from "../ShareTypeVariationTargetWeightModal";

function renderModal(
  onSave?: () => void,
  sizeValidity: { valid_from?: string; valid_until?: string } = {},
) {
  render(
    <ShareTypeVariationTargetWeightModal
      open
      onClose={vi.fn()}
      share_type_variation="stv-1"
      share_type_variation_name="Gemüse M"
      sizeValidity={sizeValidity}
      onSave={onSave}
    />,
  );
  return shell!;
}

const weightColumn = (props: ShellProps) =>
  props.columns.find((column) => column.dataIndex === "target_weight")!;

beforeEach(() => {
  shell = null;
});

describe("ShareTypeVariationTargetWeightModal", () => {
  it("edits the time-bound target weights of the size it is opened for", () => {
    const props = renderModal();

    expect(props.fkField).toBe("share_type_variation");
    expect(props.fkValue).toBe("stv-1");
    expect(props.columns.map((column) => column.dataIndex)).toEqual([
      "active",
      "valid_from",
      "valid_until",
      "target_weight",
    ]);
    expect(weightColumn(props).required).toBe(true);
  });

  it("shows a target weight in kg, and nothing for none", () => {
    const render = weightColumn(renderModal()).render!;

    expect(render("2.125", {} as TableRecord, 0)).toBe("2,125 kg");
    expect(render(null, {} as TableRecord, 0)).toBeNull();
  });

  it("keeps the dates of a target weight within its size's validity", () => {
    const sizeValidity = { valid_from: "2026-03-02", valid_until: "2026-06-28" };
    renderModal(undefined, sizeValidity);

    expect(timeBound.options?.withinPeriod).toBe(sizeValidity);
  });

  it("hands the caller's onSave to the editor, so the size list reloads", () => {
    const onSave = vi.fn();

    renderModal(onSave).onSave?.();

    expect(onSave).toHaveBeenCalledTimes(1);
  });
});
