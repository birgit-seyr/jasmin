// MemberInvitationModal shows the address the invitation goes to, which is the
// login's own once that login was active, and hands the address the server
// answered with on to the confirmation. Refused because the address has a login
// without a member, it offers to link that login.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

interface InviteUserModalProps {
  open: boolean;
  initialValues?: { first_name?: string; last_name?: string; email?: string };
  submitFn?: (body: Record<string, unknown>) => Promise<unknown>;
  onCreated?: () => void;
}

interface LinkLoginModalProps {
  member: { id?: string | number };
  onClose: () => void;
  onLinked: () => void;
}

// The props the dialogs were last rendered with, and the invitation request.
const modal = vi.hoisted(() => ({
  props: undefined as InviteUserModalProps | undefined,
  linkProps: undefined as LinkLoginModalProps | undefined,
  sendInvitation: vi.fn<(id: string) => Promise<unknown>>(),
}));

vi.mock("@shared/modals", () => ({
  InviteUserModal: (props: InviteUserModalProps) => {
    modal.props = props;
    return props.open ? <div data-testid="invite-user-modal" /> : null;
  },
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningMembersSendInvitationCreate: modal.sendInvitation,
}));
vi.mock("../LinkLoginModal", () => ({
  default: (props: LinkLoginModalProps) => {
    modal.linkProps = props;
    return <div data-testid="link-login-modal">{props.member.id}</div>;
  },
}));

import MemberInvitationModal from "../MemberInvitationModal";
import type { MemberRecord } from "@features/members/pages/types";

const HELD_BY_LOGIN = "member.email_held_by_non_member_login";

const MEMBER = {
  key: "member-1",
  id: "member-1",
  first_name: "Ada",
  last_name: "Lovelace",
  email: "new@example.com",
} as MemberRecord;

function renderModal(member: MemberRecord | null, onSent = vi.fn()) {
  render(
    <MemberInvitationModal member={member} onClose={vi.fn()} onSent={onSent} />,
  );
}

beforeEach(() => {
  modal.props = undefined;
  modal.linkProps = undefined;
  modal.sendInvitation.mockReset();
});

describe("MemberInvitationModal", () => {
  it("opens with the address of a login that was active once", () => {
    renderModal({
      ...MEMBER,
      linked_user_info: {
        id: "user-1",
        email: "old@example.com",
        activated_at: "2026-02-02T09:00:00Z",
      },
    });

    expect(screen.getByTestId("invite-user-modal")).toBeInTheDocument();
    expect(modal.props!.initialValues).toEqual({
      first_name: "Ada",
      last_name: "Lovelace",
      email: "old@example.com",
    });
  });

  it("opens with the member's address while the login was never active", () => {
    renderModal({
      ...MEMBER,
      linked_user_info: {
        id: "user-1",
        email: "typo@example.com",
        activated_at: null,
      },
    });

    expect(modal.props!.initialValues!.email).toBe("new@example.com");
  });

  it("opens with the member's address when there is no login", () => {
    renderModal({ ...MEMBER, linked_user_info: null });

    expect(modal.props!.initialValues!.email).toBe("new@example.com");
  });

  it("stays closed without a member", () => {
    renderModal(null);

    expect(screen.queryByTestId("invite-user-modal")).not.toBeInTheDocument();
  });

  it("answers with the login's address the server sent the invitation to", async () => {
    modal.sendInvitation.mockResolvedValue({
      ...MEMBER,
      linked_user_info: { id: "user-1", email: "old@example.com" },
    });
    renderModal(MEMBER);

    await expect(modal.props!.submitFn!({})).resolves.toEqual({
      email: "old@example.com",
    });
    expect(modal.sendInvitation).toHaveBeenCalledWith("member-1");
  });

  it("names no address when the answer carries no login", async () => {
    modal.sendInvitation.mockResolvedValue({ ...MEMBER, linked_user_info: null });
    renderModal(MEMBER);

    await expect(modal.props!.submitFn!({})).resolves.toEqual({
      email: undefined,
    });
  });

  it("tells the page once the invitation is sent", () => {
    const onSent = vi.fn();
    renderModal(MEMBER, onSent);

    modal.props!.onCreated!();

    expect(onSent).toHaveBeenCalledTimes(1);
  });
});

describe("MemberInvitationModal refused over an existing login", () => {
  /** Sends the invitation, which the server refuses with `code`. */
  async function sendRefused(code: string) {
    const refusal = {
      isAxiosError: true,
      response: { status: 400, data: { code, message: "refused" } },
    };
    modal.sendInvitation.mockRejectedValue(refusal);
    // The invitation dialog gets the refusal either way, to show its reason.
    await act(() => expect(modal.props!.submitFn!({})).rejects.toBe(refusal));
  }

  it("offers to link the login instead", async () => {
    renderModal(MEMBER);

    await sendRefused(HELD_BY_LOGIN);

    expect(screen.getByTestId("link-login-modal")).toHaveTextContent("member-1");
    expect(screen.queryByTestId("invite-user-modal")).not.toBeInTheDocument();
  });

  it("tells the page once the login is linked", async () => {
    const onSent = vi.fn();
    renderModal(MEMBER, onSent);
    await sendRefused(HELD_BY_LOGIN);

    modal.linkProps!.onLinked();

    expect(onSent).toHaveBeenCalledTimes(1);
  });

  it.each([
    [
      "a member with a login of its own",
      { linked_user_info: { id: "user-1", email: "typo@example.com" } },
      HELD_BY_LOGIN,
    ],
    [
      "a rejected member",
      { admin_rejected_at: "2026-02-02T09:00:00Z" },
      HELD_BY_LOGIN,
    ],
    ["any other refusal", {}, "member.email_already_has_user"],
  ])("offers no link for %s", async (_case, fields, code) => {
    renderModal({ ...MEMBER, ...fields } as MemberRecord);

    await sendRefused(code);

    expect(screen.queryByTestId("link-login-modal")).not.toBeInTheDocument();
    expect(screen.getByTestId("invite-user-modal")).toBeInTheDocument();
  });

  it("starts with the invitation again after the offer was closed", async () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <MemberInvitationModal member={MEMBER} onClose={onClose} onSent={vi.fn()} />,
    );
    await sendRefused(HELD_BY_LOGIN);

    act(() => modal.linkProps!.onClose());
    expect(onClose).toHaveBeenCalledTimes(1);
    rerender(
      <MemberInvitationModal member={null} onClose={onClose} onSent={vi.fn()} />,
    );
    rerender(
      <MemberInvitationModal member={MEMBER} onClose={onClose} onSent={vi.fn()} />,
    );

    expect(screen.getByTestId("invite-user-modal")).toBeInTheDocument();
    expect(screen.queryByTestId("link-login-modal")).not.toBeInTheDocument();
  });

  it("offers no link for another member when the refusal comes late", async () => {
    const { rerender } = render(
      <MemberInvitationModal member={MEMBER} onClose={vi.fn()} onSent={vi.fn()} />,
    );
    const submitForFirst = modal.props!.submitFn!;
    rerender(
      <MemberInvitationModal
        member={{ ...MEMBER, key: "member-2", id: "member-2" }}
        onClose={vi.fn()}
        onSent={vi.fn()}
      />,
    );
    modal.sendInvitation.mockRejectedValue({
      isAxiosError: true,
      response: { status: 400, data: { code: HELD_BY_LOGIN, message: "refused" } },
    });

    await act(() => expect(submitForFirst({})).rejects.toBeDefined());

    expect(screen.getByTestId("invite-user-modal")).toBeInTheDocument();
    expect(screen.queryByTestId("link-login-modal")).not.toBeInTheDocument();
  });
});
