// MemberInvitationModal shows the address the invitation goes to, which is the
// login's own once that login was active, and hands the address the server
// answered with on to the confirmation.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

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

// The props the dialog was last rendered with, and the invitation request.
const modal = vi.hoisted(() => ({
  props: undefined as InviteUserModalProps | undefined,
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

import MemberInvitationModal from "../MemberInvitationModal";
import type { MemberRecord } from "@features/members/pages/types";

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
