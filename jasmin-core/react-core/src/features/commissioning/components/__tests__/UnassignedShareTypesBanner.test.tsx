/**
 * UnassignedShareTypesBanner: the banner over the planning pages while share
 * types a host synced in wait for their share option. The generated share
 * type list hook and the host capability are the mocking boundary.
 *
 * The clock is frozen on Monday 9 November 2026, so a share type that ended
 * before it is left out.
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ShareType } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: unknown) =>
      values && typeof values === "object"
        ? `${key} ${Object.values(values).join(" | ")}`
        : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const auth = vi.hoisted(() => ({ roles: ["admin"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

const host = vi.hoisted(() => ({ offersShareTypes: false }));
vi.mock("@shared/hooks/configuration/useCapability", () => ({
  useCapability: () => host.offersShareTypes,
}));

const shareTypes = vi.hoisted(() => ({
  rows: [] as ShareType[],
  enabled: [] as unknown[],
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningShareTypesList: (
    _params: unknown,
    options?: { query?: { enabled?: boolean } },
  ) => {
    shareTypes.enabled.push(options?.query?.enabled);
    return { data: shareTypes.rows };
  },
}));

import UnassignedShareTypesBanner from "../UnassignedShareTypesBanner";

const shareType = (overrides: Partial<ShareType>): ShareType =>
  ({
    id: "share-type-meat",
    name: "Fleischanteil",
    share_option: null,
    valid_from: "2026-01-05",
    valid_until: null,
    ...overrides,
  }) as ShareType;

function renderBanner() {
  render(
    <MemoryRouter>
      <UnassignedShareTypesBanner />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 9, 12, 0));
  auth.roles = ["admin"];
  host.offersShareTypes = false;
  shareTypes.rows = [];
  shareTypes.enabled = [];
});

afterEach(() => {
  vi.useRealTimers();
});

describe("UnassignedShareTypesBanner", () => {
  it("shows nothing and asks for nothing where the farm adds its share types itself", () => {
    host.offersShareTypes = true;
    shareTypes.rows = [shareType({})];
    renderBanner();

    expect(shareTypes.enabled).toEqual([false]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows nothing while every synced share type has its share option", () => {
    shareTypes.rows = [shareType({ share_option: "HARVEST_SHARE" })];
    renderBanner();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("names the synced share types without a share option, ended ones left out", () => {
    shareTypes.rows = [
      shareType({}),
      shareType({ id: "share-type-bread", name: "Brotanteil" }),
      shareType({ id: "share-type-harvest", share_option: "HARVEST_SHARE" }),
      shareType({
        id: "share-type-ended",
        name: "Alter Anteil",
        valid_until: "2026-11-01",
      }),
    ];
    renderBanner();

    const banner = screen.getByRole("alert");
    expect(banner).toHaveTextContent("commissioning.unassigned_share_types.title 2");
    expect(banner).toHaveTextContent("Fleischanteil, Brotanteil.");
    expect(banner).not.toHaveTextContent("Alter Anteil");
  });

  it("links an admin to the share types", () => {
    shareTypes.rows = [shareType({})];
    renderBanner();

    expect(
      screen.getByRole("link", { name: "commissioning.unassigned_share_types.link" }),
    ).toHaveAttribute("href", "/configuration/share-type-variations");
  });

  it("tells everyone else who can pick them", () => {
    auth.roles = ["office"];
    shareTypes.rows = [shareType({})];
    renderBanner();

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "commissioning.unassigned_share_types.ask_admin",
    );
  });
});
