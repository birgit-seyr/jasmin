/**
 * ``GdprDeletionRequests``: the office rejects a pending deletion request
 * with a reason. The inbox and history tables are stubbed (they have their own
 * tests); the stub inbox offers one row's reject button.
 *
 * Boundary mocked: the generated reject mutation hook, which runs the page's
 * own ``onSuccess`` / ``onError`` callbacks, and ``notify``.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminPendingDeletion } from "@shared/api/generated/models";

interface RejectMutationOptions {
  mutation: { onSuccess: () => void; onError: (error: unknown) => void };
}

const state = vi.hoisted(() => ({
  reject: vi.fn(),
  rejectError: null as unknown,
  isPending: false,
  notify: { success: vi.fn(), error: vi.fn() },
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

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));

vi.mock("@shared/api/generated/gdpr/gdpr", () => ({
  useGdprAdminRejectDeletionCreate: (options: RejectMutationOptions) => ({
    mutate: (variables: unknown) => {
      state.reject(variables);
      if (state.rejectError) options.mutation.onError(state.rejectError);
      else options.mutation.onSuccess();
    },
    isPending: state.isPending,
  }),
  getGdprAdminPendingDeletionsRetrieveQueryKey: () => ["pending"],
  getGdprAdminDecidedDeletionsListQueryKey: () => ["decided"],
}));

vi.mock("@features/members/components/PendingDeletionsTable", () => ({
  default: ({
    onRejectRequested,
  }: {
    onRejectRequested: (row: AdminPendingDeletion) => void;
  }) => (
    <button
      type="button"
      onClick={() =>
        onRejectRequested({ id: "r1" } as AdminPendingDeletion)
      }
    >
      reject r1
    </button>
  ),
}));

vi.mock("@features/members/components/DecidedDeletionsTable", () => ({
  default: () => <div data-testid="decided-table" />,
}));

import GdprDeletionRequests from "../GdprDeletionRequests";

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <GdprDeletionRequests />
    </QueryClientProvider>,
  );
  return { invalidate };
}

async function openRejectDialog() {
  await userEvent.click(screen.getByRole("button", { name: "reject r1" }));
  return screen.getByRole("dialog");
}

function confirmButton(dialog: HTMLElement) {
  return within(dialog).getByRole("button", { name: "gdpr.reject" });
}

beforeEach(() => {
  state.reject.mockReset();
  state.rejectError = null;
  state.isPending = false;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("GdprDeletionRequests", () => {
  it("shows the inbox and the history", () => {
    renderPage();

    expect(screen.getByRole("button", { name: "reject r1" })).toBeInTheDocument();
    expect(screen.getByTestId("decided-table")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("can't reject without a reason, blanks included", async () => {
    renderPage();
    const dialog = await openRejectDialog();

    expect(confirmButton(dialog)).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "   ");

    expect(confirmButton(dialog)).toBeDisabled();
    expect(state.reject).not.toHaveBeenCalled();
  });

  it("sends the trimmed reason, refreshes both lists and closes", async () => {
    const { invalidate } = renderPage();
    const dialog = await openRejectDialog();

    await userEvent.type(
      within(dialog).getByRole("textbox"),
      "  Open invoices must be kept.  ",
    );
    await userEvent.click(confirmButton(dialog));

    expect(state.reject).toHaveBeenCalledWith({
      requestId: "r1",
      data: { reason: "Open invoices must be kept." },
    });
    expect(state.notify.success).toHaveBeenCalledWith("gdpr.rejected");
    expect(
      invalidate.mock.calls.map(
        (call) => (call[0] as { queryKey: unknown }).queryKey,
      ),
    ).toEqual([["pending"], ["decided"]]);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("starts the next rejection with an empty reason after a cancel", async () => {
    renderPage();
    let dialog = await openRejectDialog();
    await userEvent.type(within(dialog).getByRole("textbox"), "draft");
    await userEvent.click(within(dialog).getByRole("button", { name: "common.cancel" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    dialog = await openRejectDialog();

    expect(within(dialog).getByRole("textbox")).toHaveValue("");
    expect(state.reject).not.toHaveBeenCalled();
  });

  it("shows the server's reason and keeps the reason typed when the rejection fails", async () => {
    state.rejectError = {
      isAxiosError: true,
      response: {
        status: 409,
        data: { message: "The request was already decided." },
      },
    };
    renderPage();
    const dialog = await openRejectDialog();

    await userEvent.type(within(dialog).getByRole("textbox"), "Duplicate");
    await userEvent.click(confirmButton(dialog));

    expect(state.notify.error).toHaveBeenCalledWith(
      "The request was already decided.",
    );
    expect(state.notify.success).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox")).toHaveValue("Duplicate");
  });
});
