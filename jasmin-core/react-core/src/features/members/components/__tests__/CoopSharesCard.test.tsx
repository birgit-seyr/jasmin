// The exit notice of CoopSharesCard: the payback line stands only where the
// server answers a payback date, i.e. where a paid share is owed back. And the
// member's own view, which names a number of shares only once it has them.

import React from "react";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Member } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (k: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : k,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({ formatDate: (d: unknown) => String(d) }),
  useCurrency: () => ({ formatCurrency: (n: number) => `${n} €` }),
}));

const viewer = vi.hoisted(() => ({
  selfService: false,
  myData: { data: undefined, isError: false } as Record<string, unknown>,
}));

vi.mock("@shared/auth", () => ({
  useMemberSelfService: () => viewer.selfService,
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMyMemberDataRetrieve: () => viewer.myData,
}));

import CoopSharesCard from "../CoopSharesCard";

const renderDeparted = (paybackDueDate: string | null) =>
  render(
    <CoopSharesCard
      member={
        {
          id: "m1",
          cancelled_effective_at: "2026-03-31",
          payback_due_date: paybackDueDate,
        } as unknown as Member
      }
      onManage={() => {}}
    />,
  );

beforeEach(() => {
  viewer.selfService = false;
  viewer.myData = { data: undefined, isError: false };
});

describe("CoopSharesCard", () => {
  it("shows a departed member's exit date and payback date", () => {
    renderDeparted("2026-09-30");
    expect(screen.getByText("2026-03-31")).toBeInTheDocument();
    expect(screen.getByText(/members\.payback_due_date/)).toBeInTheDocument();
    expect(screen.getByText("2026-09-30")).toBeInTheDocument();
  });

  it("shows only the exit date where no payback is due", () => {
    renderDeparted(null);
    expect(screen.getByText("2026-03-31")).toBeInTheDocument();
    expect(
      screen.queryByText(/members\.payback_due_date/),
    ).not.toBeInTheDocument();
  });

  describe("in the member's own view", () => {
    const renderOwn = (myData: Record<string, unknown>) => {
      viewer.selfService = true;
      viewer.myData = myData;
      render(
        <CoopSharesCard
          member={{ id: "m1" } as unknown as Member}
          onManage={() => {}}
        />,
      );
    };
    const headline = () => screen.queryByText("members.coop_shares_headline");

    it("shows a spinner instead of zero shares while they load", () => {
      renderOwn({ data: undefined, isError: false });

      expect(headline()).not.toBeInTheDocument();
      expect(document.querySelector(".ant-spin")).not.toBeNull();
    });

    it("says that loading failed, with a retry, instead of zero shares", async () => {
      const refetch = vi.fn();
      renderOwn({ data: undefined, isError: true, refetch });

      expect(headline()).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
      expect(refetch).toHaveBeenCalledOnce();
    });

    it("keeps the shares it has when a refetch fails", () => {
      renderOwn({ data: { coop_shares: [] }, isError: true });

      expect(headline()).toBeInTheDocument();
      expect(
        screen.queryByText("table.load_failed_title"),
      ).not.toBeInTheDocument();
    });
  });

  it("shows the office the server's total without the member's own data", () => {
    renderDeparted(null);

    expect(
      screen.getByText("members.coop_shares_headline"),
    ).toBeInTheDocument();
  });
});
