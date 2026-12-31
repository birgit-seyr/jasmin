// The exit notice of CoopSharesCard: the payback line stands only where the
// server answers a payback date, i.e. where a paid share is owed back.

import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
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

vi.mock("@shared/auth", () => ({ useMemberSelfService: () => false }));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningMyMemberDataRetrieve: () => ({ data: undefined }),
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
});
