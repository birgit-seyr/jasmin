// LinkLoginModal links a member to the login that has its address, tells the
// page, and stays open with the server's reason when the link is refused.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

interface MutationOptions {
  meta?: { silent?: boolean };
  onSuccess: () => void;
  onError: (error: unknown) => void;
}

const state = vi.hoisted(() => ({
  mutate: vi.fn(),
  options: undefined as MutationOptions | undefined,
  notify: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: state.notify,
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMembersLinkLoginCreate: (options: {
    mutation: MutationOptions;
  }) => {
    state.options = options.mutation;
    return { mutate: state.mutate, isPending: false };
  },
}));

import LinkLoginModal from "../LinkLoginModal";
import type { MemberRecord } from "@features/members/pages/types";

const MEMBER = {
  key: "member-1",
  id: "member-1",
  email: "ada@example.com",
} as MemberRecord;

async function confirmLink() {
  const onClose = vi.fn();
  const onLinked = vi.fn();
  render(<LinkLoginModal member={MEMBER} onClose={onClose} onLinked={onLinked} />);
  await userEvent.click(
    screen.getByRole("button", { name: "members.link_login" }),
  );
  return { onClose, onLinked };
}

beforeEach(() => {
  state.mutate.mockReset();
  state.options = undefined;
  state.notify.success.mockReset();
  state.notify.error.mockReset();
});

describe("LinkLoginModal", () => {
  it("links the member, says so and closes", async () => {
    state.mutate.mockImplementation(
      (_variables: unknown, call: { onSuccess: () => void }) => {
        state.options!.onSuccess();
        call.onSuccess();
      },
    );

    const { onClose, onLinked } = await confirmLink();

    expect(state.mutate).toHaveBeenCalledExactlyOnceWith(
      { id: "member-1" },
      { onSuccess: onClose },
    );
    expect(state.notify.success).toHaveBeenCalledWith("members.login_linked");
    expect(onLinked).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("leaves closing to the call, which a cancelled dialog no longer hears", async () => {
    // TanStack runs the hook's onSuccess after an unmount too, the call's not.
    state.mutate.mockImplementation(() => state.options!.onSuccess());

    const { onClose, onLinked } = await confirmLink();

    expect(onLinked).toHaveBeenCalledOnce();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("shows the server's reason once and stays open when refused", async () => {
    state.mutate.mockImplementation(() =>
      state.options!.onError({
        isAxiosError: true,
        response: { status: 409, data: { message: "Only an admin may link it." } },
      }),
    );

    const { onClose, onLinked } = await confirmLink();

    expect(state.notify.error).toHaveBeenCalledExactlyOnceWith(
      "Only an admin may link it.",
    );
    // Without it the app-wide mutation handler shows the refusal again.
    expect(state.options!.meta).toEqual({ silent: true });
    expect(onLinked).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "members.link_login" }),
    ).toBeInTheDocument();
  });

  it("closes without linking on cancel", async () => {
    const onClose = vi.fn();
    render(<LinkLoginModal member={MEMBER} onClose={onClose} onLinked={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalledOnce();
    expect(state.mutate).not.toHaveBeenCalled();
  });
});
