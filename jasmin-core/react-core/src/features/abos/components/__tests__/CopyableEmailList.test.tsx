/**
 * The copyable address list says "no recipients" only once the server has
 * answered with none: a failed load is named as such, with a retry.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { MemberEmail } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import CopyableEmailList from "../CopyableEmailList";

function renderList(
  props: Partial<Parameters<typeof CopyableEmailList>[0]> = {},
) {
  const onRetry = vi.fn();
  render(
    <CopyableEmailList
      recipients={undefined}
      loading={false}
      onRetry={onRetry}
      enabled
      {...props}
    />,
  );
  return onRetry;
}

describe("CopyableEmailList", () => {
  it("says that loading failed, with a retry, instead of no recipients", async () => {
    const onRetry = renderList();

    expect(
      screen.queryByText("abos.emails_no_recipients"),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("says that nobody matches once the server answers with nobody", () => {
    renderList({ recipients: { count: 0, members: [] } });

    expect(screen.getByText("abos.emails_no_recipients")).toBeInTheDocument();
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });

  it("joins the addresses it got", () => {
    const members = [
      { email: "ada@example.com" },
      { email: "bea@example.com" },
    ] as MemberEmail[];
    renderList({ recipients: { count: 2, members } });

    expect(
      screen.getByDisplayValue("ada@example.com; bea@example.com"),
    ).toBeInTheDocument();
  });

  it("asks for a filter first", () => {
    renderList({ enabled: false });

    expect(
      screen.getByText("abos.emails_select_filter_hint"),
    ).toBeInTheDocument();
  });
});
