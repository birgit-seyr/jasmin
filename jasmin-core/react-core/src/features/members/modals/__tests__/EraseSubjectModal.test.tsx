/**
 * ``EraseSubjectModal`` on its own: which endpoint an erasure goes to, how
 * the deletion inbox is refreshed, and what the office sees when the erasure
 * is refused. The channel choice and the blocker wording through the member
 * page are covered in ``GdprSubjectActions.test.tsx``.
 *
 * Boundary mocked: the generated gdpr mutation hooks and ``notify``. The
 * real ``getErrorMessage`` reads the error bodies.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  eraseMember: vi.fn(),
  eraseReseller: vi.fn(),
  eraseUser: vi.fn(),
  pending: false,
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
  useGdprAdminMembersEraseCreate: () => ({
    mutateAsync: state.eraseMember,
    isPending: state.pending,
  }),
  useGdprAdminResellersEraseCreate: () => ({
    mutateAsync: state.eraseReseller,
    isPending: false,
  }),
  useGdprAdminUsersEraseCreate: () => ({
    mutateAsync: state.eraseUser,
    isPending: false,
  }),
  getGdprAdminPendingDeletionsRetrieveQueryKey: () => ["pending"],
  getGdprAdminDecidedDeletionsListQueryKey: () => ["decided"],
}));

import type { GdprSubject } from "../../components/GdprSubjectActions";
import EraseSubjectModal from "../EraseSubjectModal";

function retentionError(details: Record<string, unknown> | undefined) {
  return {
    isAxiosError: true,
    response: {
      status: 409,
      data: {
        code: "gdpr.retention_active",
        message: "Cannot anonymize",
        details,
      },
    },
  };
}

function renderModal(
  subject: GdprSubject = { kind: "member", id: "MeMbEr000001" },
) {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const onClose = vi.fn();
  const onErased = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <EraseSubjectModal
        open
        subject={subject}
        onClose={onClose}
        onErased={onErased}
      />
    </QueryClientProvider>,
  );
  return { invalidate, onClose, onErased };
}

async function chooseChannelAndErase(channelLabel = "gdpr.channel.email") {
  const user = userEvent.setup();
  await user.click(screen.getByLabelText("gdpr.office_actions.channel_label"));
  await user.click(await screen.findByText(channelLabel));
  await user.click(
    screen.getByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
  );
}

function invalidatedKeys(invalidate: { mock: { calls: unknown[][] } }) {
  return invalidate.mock.calls.map(
    (call) => (call[0] as { queryKey: unknown }).queryKey,
  );
}

beforeEach(() => {
  state.eraseMember.mockReset();
  state.eraseReseller.mockReset();
  state.eraseUser.mockReset();
  state.pending = false;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("EraseSubjectModal", () => {
  it("erases a reseller through the reseller endpoint", async () => {
    state.eraseReseller.mockResolvedValue({ request_id: "r", state: "executed" });
    const { onErased } = renderModal({ kind: "reseller", id: "ReSeLlEr0001" });

    await chooseChannelAndErase("gdpr.channel.in_person");

    await waitFor(() => expect(onErased).toHaveBeenCalledOnce());
    expect(state.eraseReseller).toHaveBeenCalledWith({
      resellerId: "ReSeLlEr0001",
      data: { channel: "in_person" },
    });
    expect(state.eraseMember).not.toHaveBeenCalled();
  });

  it("erases a login through the login endpoint", async () => {
    state.eraseUser.mockResolvedValue({ request_id: "r", state: "executed" });
    const { onErased } = renderModal({ kind: "user", id: "LoGiN0000001" });

    await chooseChannelAndErase("gdpr.channel.letter");

    await waitFor(() => expect(onErased).toHaveBeenCalledOnce());
    expect(state.eraseUser).toHaveBeenCalledWith({
      userId: "LoGiN0000001",
      data: { channel: "letter" },
    });
    expect(state.eraseMember).not.toHaveBeenCalled();
    expect(state.eraseReseller).not.toHaveBeenCalled();
  });

  it("refreshes both deletion lists and closes after the erasure", async () => {
    state.eraseMember.mockResolvedValue({ request_id: "r", state: "executed" });
    const { invalidate, onClose, onErased } = renderModal();

    await chooseChannelAndErase();

    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(onErased).toHaveBeenCalledOnce();
    expect(invalidatedKeys(invalidate)).toEqual([["pending"], ["decided"]]);
    expect(state.notify.success).toHaveBeenCalledWith(
      "gdpr.office_actions.erased",
    );
  });

  it("stays open to say that a station host's contact data stays", async () => {
    state.eraseReseller.mockResolvedValue({
      request_id: "r",
      state: "executed",
      contact_kept_for_station: true,
    });
    const { onClose, onErased } = renderModal({
      kind: "reseller",
      id: "ReSeLlEr0001",
    });

    await chooseChannelAndErase();

    expect(
      await screen.findByText("gdpr.contact_kept_for_station"),
    ).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(onErased).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "common.close" }));

    expect(onErased).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
    expect(state.eraseReseller).toHaveBeenCalledOnce();
  });

  it("files a blocked request into the inbox and only lets the office close", async () => {
    state.eraseMember.mockRejectedValue(
      retentionError({
        reasons: ["1 open CoopShare(s)"],
        blocker_codes: [{ code: "open_coop_shares", count: 1 }],
        request_id: "r",
      }),
    );
    const { invalidate, onClose, onErased } = renderModal();

    await chooseChannelAndErase();

    expect(
      await screen.findByText("gdpr.office_actions.blocked_intro"),
    ).toBeInTheDocument();
    expect(invalidatedKeys(invalidate)).toEqual([["pending"], ["decided"]]);
    expect(
      screen.queryByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Cancel").closest("button")).toHaveAttribute("hidden");

    await userEvent.click(screen.getByRole("button", { name: "common.close" }));

    expect(onClose).toHaveBeenCalledOnce();
    expect(onErased).not.toHaveBeenCalled();
    expect(state.eraseMember).toHaveBeenCalledOnce();
    expect(state.notify.success).not.toHaveBeenCalled();
  });

  it("shows any other refusal as an error, keeps the modal open and reloads the inbox", async () => {
    state.eraseMember.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 400,
        data: { message: "One active admin has to remain." },
      },
    });
    const { invalidate, onClose, onErased } = renderModal();

    await chooseChannelAndErase();

    await waitFor(() =>
      expect(state.notify.error).toHaveBeenCalledWith(
        "One active admin has to remain.",
      ),
    );
    // The request was filed before the erasure was refused.
    expect(invalidate).toHaveBeenCalledTimes(2);
    expect(onClose).not.toHaveBeenCalled();
    expect(onErased).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "gdpr.office_actions.erase_confirm" }),
    ).toBeEnabled();
  });

  it("treats a retention refusal without details as a plain error", async () => {
    state.eraseMember.mockRejectedValue(retentionError(undefined));
    renderModal();

    await chooseChannelAndErase();

    await waitFor(() => expect(state.notify.error).toHaveBeenCalledOnce());
    expect(
      screen.queryByText("gdpr.office_actions.blocked_title"),
    ).not.toBeInTheDocument();
  });

  it("shows the erasure in progress on the confirm button", () => {
    state.pending = true;
    renderModal();

    expect(
      screen.getByRole("button", { name: /gdpr.office_actions.erase_confirm/ }),
    ).toHaveClass("ant-btn-loading");
  });
});
