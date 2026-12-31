// The office corrects the exit date of a cancelled membership. AntD's
// DatePicker is stubbed to a plain date input; the generated API function and
// ``notify`` are the mocked boundary.

import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import dayjs from "dayjs";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({ dateFormat: "DD.MM.YYYY" }),
}));

const correctMock = vi.fn<(...args: unknown[]) => unknown>();
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningMembersCorrectExitDateCreate: (...args: unknown[]) =>
    correctMock(...args),
}));

const notifySuccessMock = vi.fn<(...args: unknown[]) => unknown>();
const notifyErrorMock = vi.fn<(...args: unknown[]) => unknown>();
vi.mock("@shared/utils", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shared/utils")>();
  return {
    ...actual,
    notify: {
      success: (...args: unknown[]) => notifySuccessMock(...args),
      error: (...args: unknown[]) => notifyErrorMock(...args),
    },
  };
});

vi.mock("antd", async (importOriginal) => {
  const actual = await importOriginal<typeof import("antd")>();
  const StubPicker = ({
    value,
    onChange,
  }: {
    value: dayjs.Dayjs | null;
    onChange: (date: dayjs.Dayjs | null) => void;
  }) => (
    <input
      data-testid="exit-date"
      value={value ? value.format("YYYY-MM-DD") : ""}
      onChange={(event) =>
        onChange(event.target.value ? dayjs(event.target.value) : null)
      }
    />
  );
  return { ...actual, DatePicker: StubPicker };
});

import CorrectExitDateModal from "../CorrectExitDateModal";

function renderModal() {
  const onClose = vi.fn();
  const onCorrected = vi.fn();
  const modal = (open: boolean) => (
    <CorrectExitDateModal
      open={open}
      onClose={onClose}
      memberId="member-1"
      memberName="Ada Lovelace"
      exitDate="2026-12-31"
      onCorrected={onCorrected}
    />
  );
  const { rerender } = render(modal(true));
  return {
    onClose,
    onCorrected,
    setOpen: (open: boolean) => rerender(modal(open)),
  };
}

function forceCheckbox() {
  return screen.getByRole("checkbox", {
    name: "members.correct_exit_date_force",
  });
}

function setDate(value: string) {
  fireEvent.change(screen.getByTestId("exit-date"), { target: { value } });
}

function saveButton() {
  return screen.getByRole("button", { name: "common.save" });
}

function refusal(code: string, message: string) {
  return {
    isAxiosError: true,
    response: { status: 400, data: { code, message } },
  };
}

beforeEach(() => {
  correctMock.mockReset();
  notifySuccessMock.mockReset();
  notifyErrorMock.mockReset();
});

describe("CorrectExitDateModal", () => {
  it("starts from the recorded date, saves the new one and closes", async () => {
    const updated = { id: "member-1", cancelled_effective_at: "2027-12-31" };
    correctMock.mockResolvedValue(updated);
    const { onClose, onCorrected } = renderModal();
    expect(screen.getByTestId("exit-date")).toHaveValue("2026-12-31");

    setDate("2027-12-31");
    fireEvent.click(saveButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(correctMock).toHaveBeenCalledWith("member-1", {
      effective_at: "2027-12-31",
      force: false,
    });
    expect(onCorrected).toHaveBeenCalledWith(updated);
    expect(notifySuccessMock).toHaveBeenCalledWith(
      "members.correct_exit_date_success",
    );
  });

  it("ends the subscriptions too when the box is ticked", async () => {
    correctMock.mockResolvedValue({ id: "member-1" });
    const { onClose } = renderModal();

    setDate("2026-05-31");
    fireEvent.click(forceCheckbox());
    fireEvent.click(saveButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(correctMock).toHaveBeenCalledWith("member-1", {
      effective_at: "2026-05-31",
      force: true,
    });
  });

  it("opens again with the recorded date and the box unticked", () => {
    const { setOpen } = renderModal();
    setDate("2026-05-31");
    fireEvent.click(forceCheckbox());
    expect(forceCheckbox()).toBeChecked();

    setOpen(false);
    setOpen(true);

    expect(screen.getByTestId("exit-date")).toHaveValue("2026-12-31");
    expect(forceCheckbox()).not.toBeChecked();
  });

  it("can't be saved without a date", () => {
    renderModal();

    setDate("");

    expect(saveButton()).toBeDisabled();
  });

  it.each([
    ["member.has_active_subscriptions", "members.correct_exit_date_subs_error"],
    [
      "member.subscription_under_notice",
      "members.correct_exit_date_notice_error",
    ],
  ])("stays open and explains %s in its own words", async (code, text) => {
    correctMock.mockRejectedValue(refusal(code, "Force-cancel instead."));
    const { onClose, onCorrected } = renderModal();

    setDate("2026-05-31");
    fireEvent.click(saveButton());

    await waitFor(() => expect(notifyErrorMock).toHaveBeenCalledWith(text));
    expect(onCorrected).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("stays open and reports any other refusal", async () => {
    correctMock.mockRejectedValue(
      refusal("member.exit_shares_paid_back", "Already paid back."),
    );
    const { onClose } = renderModal();

    fireEvent.click(saveButton());

    await waitFor(() => expect(notifyErrorMock).toHaveBeenCalledTimes(1));
    expect(notifyErrorMock).not.toHaveBeenCalledWith(
      "members.correct_exit_date_subs_error",
    );
    expect(onClose).not.toHaveBeenCalled();
  });
});
