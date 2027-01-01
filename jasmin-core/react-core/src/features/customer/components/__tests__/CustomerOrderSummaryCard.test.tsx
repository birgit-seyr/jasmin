/**
 * Tier-4 seam test for ``CustomerOrderSummaryCard``: the order's figures, the
 * unsaved amounts with their buttons, and the documents, which follow an
 * order only.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { count?: number; number?: string }) =>
      options?.number ?? (options?.count != null ? `${key} ${options.count}` : key),
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useCurrency: () => ({ formatCurrency: (n: number) => `${n.toFixed(2)} €` }),
}));

vi.mock("../CustomerOrderDocuments", () => ({
  default: ({ documents }: { documents: unknown }) => (
    <div data-testid="documents" data-documents={JSON.stringify(documents)} />
  ),
}));

import CustomerOrderSummaryCard from "../CustomerOrderSummaryCard";
import type { OrderDocuments } from "@features/customer/utils/orderDocuments";

const DOCUMENTS: OrderDocuments = {
  deliveryNote: { id: "dn-1", number: "LS1", finalized: true },
  invoice: null,
};

function renderCard(
  props: Partial<Parameters<typeof CustomerOrderSummaryCard>[0]> = {},
) {
  const handlers = { onSave: vi.fn(), onDiscard: vi.fn() };
  render(
    <CustomerOrderSummaryCard
      order={{ number: "B-0187" }}
      lineCount={4}
      netTotal={212.2}
      editable
      pendingCount={0}
      saving={false}
      documents={DOCUMENTS}
      {...handlers}
      {...props}
    />,
  );
  return handlers;
}

describe("CustomerOrderSummaryCard", () => {
  it("titles the card with the order number and shows its figures", () => {
    renderCard();

    expect(screen.getByText("B-0187")).toBeInTheDocument();
    expect(screen.getByText("customer.article_count 4")).toBeInTheDocument();
    expect(screen.getByText("212.20 €")).toBeInTheDocument();
  });

  it("says nothing is ordered yet, without figures or documents", () => {
    renderCard({ order: null });

    expect(screen.getByText("customer.my_order")).toBeInTheDocument();
    expect(screen.getByText("customer.no_items")).toBeInTheDocument();
    expect(screen.queryByText("customer.net_total")).not.toBeInTheDocument();
    expect(screen.queryByTestId("documents")).not.toBeInTheDocument();
  });

  it("hands the order's documents on", () => {
    renderCard();

    expect(screen.getByTestId("documents").dataset.documents).toBe(
      JSON.stringify(DOCUMENTS),
    );
  });

  it("counts the unsaved amounts and saves or discards them", async () => {
    const { onSave, onDiscard } = renderCard({ pendingCount: 2 });

    expect(
      screen.getByText("customer.unsaved_changes 2"),
    ).toBeInTheDocument();
    expect(screen.queryByText("customer.all_saved")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledTimes(1);
    await userEvent.click(
      screen.getByRole("button", { name: "customer.discard" }),
    );
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });

  it("names the box with the unsaved amounts, so a screen reader finds it", () => {
    renderCard({ pendingCount: 2 });

    const box = screen.getByRole("region", {
      name: "customer.unsaved_changes 2",
    });
    expect(within(box).getByRole("status")).toHaveTextContent(
      "customer.unsaved_changes 2",
    );
    expect(
      within(box).getByRole("button", { name: "common.save" }),
    ).toBeInTheDocument();
  });

  it("holds the discard button while saving", () => {
    renderCard({ pendingCount: 1, saving: true });

    expect(
      screen.getByRole("button", { name: "customer.discard" }),
    ).toBeDisabled();
  });

  it("confirms the amounts are saved while the order can still change", () => {
    renderCard();

    expect(screen.getByText("customer.all_saved")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "common.save" }),
    ).not.toBeInTheDocument();
  });

  it("no longer mentions saving once the order is closed", () => {
    renderCard({ editable: false });

    expect(screen.queryByText("customer.all_saved")).not.toBeInTheDocument();
  });
});
