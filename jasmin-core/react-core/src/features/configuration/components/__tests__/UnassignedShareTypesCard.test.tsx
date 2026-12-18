/**
 * UnassignedShareTypesCard: the office picks a share option for each share
 * type a host synced in without one, and saves them together. The generated
 * client is the mocking boundary.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ShareType } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: unknown) =>
      values && typeof values === "object"
        ? `${key} ${Object.values(values).join(" | ")}`
        : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const api = vi.hoisted(() => ({ partialUpdate: vi.fn() }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningShareTypesPartialUpdate: api.partialUpdate,
  getCommissioningShareTypesListQueryKey: () => ["share_types"],
  getCommissioningShareOptionsActiveRetrieveQueryKey: () => ["share_options_active"],
}));

const notifyError = vi.hoisted(() => vi.fn());
vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: { error: notifyError },
}));

import UnassignedShareTypesCard from "../UnassignedShareTypesCard";

const shareTypes = [
  { id: "share-type-meat", name: "Fleischanteil", share_option: null },
  { id: "share-type-bread", name: "Brotanteil", share_option: null },
] as ShareType[];

function renderCard() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <UnassignedShareTypesCard shareTypes={shareTypes} />
    </QueryClientProvider>,
  );
}

async function pick(shareTypeName: string, option: string) {
  fireEvent.mouseDown(
    screen.getByRole("combobox", {
      name: `configuration.unassigned_share_types.option_for ${shareTypeName}`,
    }),
  );
  const choices = await screen.findAllByText(`commissioning.share_option.${option}`, {
    selector: ".ant-select-item-option-content",
  });
  fireEvent.click(choices[choices.length - 1]!);
}

beforeEach(() => {
  api.partialUpdate.mockReset();
  api.partialUpdate.mockResolvedValue({});
  notifyError.mockReset();
});

describe("UnassignedShareTypesCard", () => {
  it("lists the share types and saves nothing before a share option is picked", () => {
    renderCard();

    expect(screen.getByText("Fleischanteil")).toBeInTheDocument();
    expect(screen.getByText("Brotanteil")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "common.save" })).toBeDisabled();
  });

  it("saves the picked share options", async () => {
    renderCard();

    await pick("Brotanteil", "BREAD_SHARE");
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() =>
      expect(api.partialUpdate).toHaveBeenCalledWith("share-type-bread", {
        share_option: "BREAD_SHARE",
      }),
    );
    expect(api.partialUpdate).toHaveBeenCalledTimes(1);
  });

  it("names a refused save", async () => {
    api.partialUpdate.mockRejectedValue(new Error("refused"));
    renderCard();

    await pick("Fleischanteil", "HONEY_SHARE");
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));

    await waitFor(() => expect(notifyError).toHaveBeenCalledTimes(1));
  });
});
