/**
 * ``SepaMandateImportModal``: the columns a mandate import takes, and the
 * upload it offers only where the tenant allows uploads. The template button
 * (download, validate, import) is stubbed and records the props it got; the
 * column help table renders for real.
 */
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

interface TemplateButtonProps {
  columns: { dataIndex: string; required?: boolean; inputType: string }[];
  filename: string;
  modelName: string;
  onUploadSuccess?: () => void;
  onImported?: () => void;
}

const state = vi.hoisted(() => ({ buttonProps: null as unknown }));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/ui/DownloadCsvTemplateButton", () => ({
  default: (props: TemplateButtonProps) => {
    state.buttonProps = props;
    return <div data-testid="template-button" />;
  },
}));

import SepaMandateImportModal from "../SepaMandateImportModal";

const buttonProps = () => state.buttonProps as TemplateButtonProps;

function renderModal(uploadAllowed: boolean) {
  const onClose = vi.fn();
  const onUploadSuccess = vi.fn();
  render(
    <SepaMandateImportModal
      open
      onClose={onClose}
      uploadAllowed={uploadAllowed}
      onUploadSuccess={onUploadSuccess}
    />,
  );
  return { onClose, onUploadSuccess };
}

beforeEach(() => {
  state.buttonProps = null;
});

describe("SepaMandateImportModal", () => {
  it("imports mandates by member number, never by database id", () => {
    renderModal(true);

    expect(buttonProps().modelName).toBe("sepa_mandate");
    expect(buttonProps().filename).toBe("sepa_mandates_template.csv");
    expect(buttonProps().columns.map((column) => column.dataIndex)).toEqual([
      "member_number",
      "account_holder",
      "iban",
      "sepa_mandate_reference",
      "sepa_mandate_signed_at",
      "sepa_mandate_paper_received_at",
    ]);
    expect(
      buttonProps()
        .columns.filter((column) => column.required)
        .map((column) => column.dataIndex),
    ).toEqual(["member_number", "account_holder", "iban", "sepa_mandate_signed_at"]);
  });

  it("explains every column and that existing mandates stay untouched", () => {
    renderModal(true);

    expect(screen.getByText("onboarding.sepa_create_only_notice")).toBeInTheDocument();
    expect(screen.getByText("iban").closest("tr")).toHaveTextContent(
      "onboarding.sepa_help.iban",
    );
    expect(screen.getByText("sepa_mandate_reference").closest("tr")).toHaveTextContent(
      "common.no",
    );
    expect(screen.getByText("sepa_mandate_signed_at").closest("tr")).toHaveTextContent(
      "common.yes",
    );
  });

  it("refreshes the page after an import and closes once it is done", () => {
    const { onClose, onUploadSuccess } = renderModal(true);

    buttonProps().onUploadSuccess?.();
    buttonProps().onImported?.();

    expect(onUploadSuccess).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("offers no upload where the tenant doesn't allow it", () => {
    renderModal(false);

    expect(screen.queryByTestId("template-button")).not.toBeInTheDocument();
    expect(screen.getByText("onboarding.members_upload_disabled")).toBeInTheDocument();
    expect(screen.getByText("member_number")).toBeInTheDocument();
  });
});
