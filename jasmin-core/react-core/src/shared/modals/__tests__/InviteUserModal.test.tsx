import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const notify = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

// ``t`` appends an interpolated address, so a toast shows which one it names.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) => {
      if (typeof fallback === "string") return fallback;
      const email = (fallback as { email?: string } | undefined)?.email;
      return email ? `${key} ${email}` : key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));
vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify,
}));
vi.mock("@shared/auth/useRoleOptions", () => ({
  useRoleOptions: () => [
    { value: "member", label: "member" },
    { value: "office", label: "office" },
  ],
}));
vi.mock("@shared/selectors/ResellerSelector", () => ({
  default: () => null,
}));
vi.mock("@shared/api/generated/auth/auth", () => ({
  authAdminUsersCreate: vi.fn(),
}));

import InviteUserModal from "../InviteUserModal";

const member = {
  first_name: "Ada",
  last_name: "",
  email: "ada@example.com",
};

beforeEach(() => {
  notify.success.mockReset();
  notify.error.mockReset();
});

describe("InviteUserModal", () => {
  it("shows a member's name and address without letting them be changed", async () => {
    const submitFn = vi.fn().mockResolvedValue(undefined);
    const onCreated = vi.fn();
    render(
      <InviteUserModal
        open
        onClose={() => {}}
        identityReadOnly
        lockedRoles={["member"]}
        allowedRoles={["member"]}
        initialValues={member}
        submitFn={submitFn}
        onCreated={onCreated}
      />,
    );

    expect(screen.getByDisplayValue("Ada")).toBeDisabled();
    expect(screen.getByDisplayValue("ada@example.com")).toBeDisabled();

    // A member without a last name can still be invited: the server takes
    // the name from the member.
    await userEvent.click(
      screen.getByRole("button", { name: "users.send_invitation" }),
    );

    await waitFor(() => expect(submitFn).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(onCreated.mock.calls[0]![0]).toMatchObject({
        email: "ada@example.com",
      }),
    );
  });

  it("lets the server say that a record has no address", async () => {
    const submitFn = vi.fn().mockRejectedValue({
      isAxiosError: true,
      response: { data: { code: "member.no_email", message: "No address." } },
    });
    render(
      <InviteUserModal
        open
        onClose={() => {}}
        identityReadOnly
        lockedRoles={["member"]}
        allowedRoles={["member"]}
        initialValues={{ ...member, email: "" }}
        submitFn={submitFn}
      />,
    );

    await userEvent.click(
      screen.getByRole("button", { name: "users.send_invitation" }),
    );

    await waitFor(() => expect(submitFn).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(notify.error).toHaveBeenCalledTimes(1));
  });

  it("asks for a name where it is typed in", async () => {
    const submitFn = vi.fn().mockResolvedValue(undefined);
    render(<InviteUserModal open onClose={() => {}} submitFn={submitFn} />);

    await userEvent.click(
      screen.getByRole("button", { name: "users.send_invitation" }),
    );

    expect(await screen.findAllByText("validation.required")).not.toHaveLength(0);
    expect(submitFn).not.toHaveBeenCalled();
  });

  it("confirms with the address the invitation went to", async () => {
    const submitFn = vi.fn().mockResolvedValue({ email: "old@example.com" });
    render(
      <InviteUserModal
        open
        onClose={() => {}}
        identityReadOnly
        lockedRoles={["member"]}
        allowedRoles={["member"]}
        initialValues={{ ...member, email: "new@example.com" }}
        submitFn={submitFn}
      />,
    );

    await userEvent.click(
      screen.getByRole("button", { name: "users.send_invitation" }),
    );

    await waitFor(() =>
      expect(notify.success).toHaveBeenCalledWith(
        "users.invitation_sent_to old@example.com",
      ),
    );
  });

  it("confirms with the form's address when the answer names none", async () => {
    const submitFn = vi.fn().mockResolvedValue(undefined);
    render(
      <InviteUserModal
        open
        onClose={() => {}}
        identityReadOnly
        lockedRoles={["member"]}
        allowedRoles={["member"]}
        initialValues={member}
        submitFn={submitFn}
      />,
    );

    await userEvent.click(
      screen.getByRole("button", { name: "users.send_invitation" }),
    );

    await waitFor(() =>
      expect(notify.success).toHaveBeenCalledWith(
        "users.invitation_sent_to ada@example.com",
      ),
    );
  });
});
