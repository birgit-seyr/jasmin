/**
 * ``ExistingSubscriptionImportModal``: the staged import order an office
 * follows, the columns a subscription import takes, and the upload it offers
 * only where the tenant allows uploads. The template button is stubbed and
 * records the props it got; the column help table renders for real.
 */
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

interface TemplateButtonProps {
  columns: { dataIndex: string; required?: boolean; inputType: string }[];
  filename: string;
  modelName: string;
  onUploadSuccess?: () => void;
  onImported?: () => void;
}

const state = vi.hoisted(() => ({
  buttonProps: null as unknown,
  isAdmin: true,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/auth", () => ({
  useRoles: () => ({ isAdmin: state.isAdmin }),
}));

vi.mock("@shared/ui/DownloadCsvTemplateButton", () => ({
  default: (props: TemplateButtonProps) => {
    state.buttonProps = props;
    return <div data-testid="template-button" />;
  },
}));

import ExistingSubscriptionImportModal from "../ExistingSubscriptionImportModal";

const buttonProps = () => state.buttonProps as TemplateButtonProps;

function renderModal(uploadAllowed: boolean) {
  const onClose = vi.fn();
  const onUploadSuccess = vi.fn();
  render(
    <MemoryRouter>
      <ExistingSubscriptionImportModal
        open
        onClose={onClose}
        uploadAllowed={uploadAllowed}
        onUploadSuccess={onUploadSuccess}
      />
    </MemoryRouter>,
  );
  return { onClose, onUploadSuccess };
}

beforeEach(() => {
  state.buttonProps = null;
  state.isAdmin = true;
});

describe("ExistingSubscriptionImportModal", () => {
  it("leads through reference data and members before the subscriptions", () => {
    renderModal(true);

    expect(
      screen.getByRole("link", { name: "configuration.share_type_variations" }),
    ).toHaveAttribute("href", "/configuration/share-type-variations");
    expect(
      screen.getByRole("link", { name: "configuration.delivery_days" }),
    ).toHaveAttribute("href", "/configuration/time-management");
    expect(
      screen.getByRole("link", { name: "configuration.payments" }),
    ).toHaveAttribute("href", "/configuration/payments");
    expect(
      screen.getByRole("link", { name: "onboarding.stage2.link" }),
    ).toHaveAttribute("href", "/members");
    expect(screen.getByText("onboarding.stage3.drafts_notice")).toBeInTheDocument();
    expect(
      screen.queryByText("onboarding.stage1.ask_admin"),
    ).not.toBeInTheDocument();
  });

  it("points an office user without admin rights to an admin instead of pages closed to them", () => {
    state.isAdmin = false;
    renderModal(true);

    expect(screen.getByText("onboarding.stage1.ask_admin")).toBeInTheDocument();
    expect(
      screen.getAllByRole("link").map((link) => link.getAttribute("href")),
    ).toEqual(["/members"]);
  });

  it("imports subscriptions by natural keys, never by database id", () => {
    renderModal(true);

    expect(buttonProps().modelName).toBe("subscription");
    expect(buttonProps().filename).toBe("subscriptions_template.csv");
    expect(buttonProps().columns.map((column) => column.dataIndex)).toEqual([
      "member_number",
      "share_type",
      "size",
      "payment_cycle",
      "delivery_station",
      "delivery_day",
      "valid_from",
      "valid_until",
      "quantity",
      "price_per_delivery",
      "is_trial",
      "subscription_number",
    ]);
    expect(
      buttonProps()
        .columns.filter((column) => column.required)
        .map((column) => column.dataIndex),
    ).toEqual([
      "member_number",
      "share_type",
      "size",
      "payment_cycle",
      "valid_from",
      "valid_until",
    ]);
    expect(screen.getByText("onboarding.sub_help.price_per_delivery")).toBeInTheDocument();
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
  });
});
