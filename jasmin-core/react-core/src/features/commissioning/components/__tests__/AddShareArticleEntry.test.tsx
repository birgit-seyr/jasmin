/**
 * AddShareArticleEntry: the button that adds an article from a planning or
 * documentation page. A saved article is read into every article list on
 * screen, whatever filters a list was loaded with.
 */

import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningShareArticlesListQueryKey: (params?: unknown) => [
    "/api/commissioning/share_articles/",
    ...(params ? [params] : []),
  ],
}));

vi.mock("@features/commissioning/modals", () => ({
  ShareArticleModal: ({
    open,
    onClose,
    onSuccess,
  }: {
    open: boolean;
    onClose: () => void;
    onSuccess: () => void;
  }) =>
    open ? (
      <div role="dialog">
        <button type="button" onClick={onSuccess}>
          save
        </button>
        <button type="button" onClick={onClose}>
          close
        </button>
      </div>
    ) : null,
}));

import { getCommissioningShareArticlesListQueryKey } from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningShareArticlesListParams } from "@shared/api/generated/models";
import AddShareArticleEntry from "../AddShareArticleEntry";

const HARVESTED = { is_harvest_share_article: true };
const PURCHASED = { is_purchased: true };
const readArticles = vi.fn<(filters: object) => Promise<unknown[]>>();

function ArticleList({ filters }: { filters: CommissioningShareArticlesListParams }) {
  useQuery({
    queryKey: getCommissioningShareArticlesListQueryKey(filters),
    queryFn: async () => readArticles(filters),
  });
  return null;
}

/** The open dialog beside two article lists, each read once. */
async function openDialog() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ArticleList filters={HARVESTED} />
      <ArticleList filters={PURCHASED} />
      <AddShareArticleEntry />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(readArticles).toHaveBeenCalledTimes(2));
  await userEvent.click(
    screen.getByRole("button", { name: /commissioning\.add_share_article/ }),
  );
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  readArticles.mockClear();
}

beforeEach(() => {
  readArticles.mockReset().mockResolvedValue([]);
});

describe("AddShareArticleEntry", () => {
  it("closes on save and reads every article list on screen again", async () => {
    await openDialog();

    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(readArticles).toHaveBeenCalledTimes(2));
    expect(readArticles).toHaveBeenCalledWith(HARVESTED);
    expect(readArticles).toHaveBeenCalledWith(PURCHASED);
  });

  it("reads nothing again when closed without saving", async () => {
    await openDialog();

    await userEvent.click(screen.getByRole("button", { name: "close" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(readArticles).not.toHaveBeenCalled();
  });
});
