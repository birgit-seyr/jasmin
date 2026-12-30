import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const notifyInfo = vi.hoisted(() => vi.fn());

vi.mock("@shared/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/utils")>()),
  notify: { info: notifyInfo },
}));

import type { MemberRecord } from "@features/members/pages/types";
import {
  getCommissioningMemberDashboardStatisticsRetrieveQueryKey,
  getCommissioningMembersListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  Member,
  MemberDashboardStatistics,
} from "@shared/api/generated/models";
import { useMemberListCache } from "../useMemberListCache";

const row = (fields: Record<string, unknown>) => fields as unknown as MemberRecord;

function renderCache() {
  const queryClient = new QueryClient();
  const queryKey = getCommissioningMembersListQueryKey();
  queryClient.setQueryData(queryKey, [
    { id: "m-1", first_name: "Ada", admin_confirmed: true } as Member,
  ]);
  const { result } = renderHook(() => useMemberListCache(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
  return {
    cache: result.current,
    rows: () => queryClient.getQueryData(queryKey),
    queryClient,
  };
}

beforeEach(() => {
  notifyInfo.mockReset();
});

it("reloads the tiles when a member is saved", () => {
  const { cache, queryClient } = renderCache();
  const statisticsKey = getCommissioningMemberDashboardStatisticsRetrieveQueryKey();
  queryClient.setQueryData(statisticsKey, {
    total_members: 1,
  } as MemberDashboardStatistics);

  cache.writeSavedMember(row({ id: "m-2", first_name: "Grace" }), "create");

  expect(queryClient.getQueryState(statisticsKey)?.isInvalidated).toBe(true);
});

it("patches a member added in the same visit", () => {
  const { cache, rows } = renderCache();

  cache.writeSavedMember(
    row({ id: "m-2", first_name: "Grace", admin_confirmed: false }),
    "create",
  );
  cache.patchRowById("m-2", { admin_confirmed: true, member_number: 17 });

  expect(rows()).toEqual([
    { id: "m-2", first_name: "Grace", admin_confirmed: true, member_number: 17 },
    { id: "m-1", first_name: "Ada", admin_confirmed: true },
  ]);
});

it("replaces an edited member in place", () => {
  const { cache, rows } = renderCache();

  cache.writeSavedMember(row({ id: "m-1", first_name: "Augusta" }), "update");

  expect(rows()).toEqual([
    { id: "m-1", first_name: "Augusta", admin_confirmed: true },
  ]);
});

it("says when a new member shares its address with another member's login", () => {
  const { cache, rows } = renderCache();
  const added = { id: "m-2", email_has_login_of_other_member: true };

  cache.writeSavedMember(row(added), "create");

  expect(notifyInfo).toHaveBeenCalledExactlyOnceWith(
    "members.created_without_login",
  );
  expect(rows()).toEqual([
    added,
    { id: "m-1", first_name: "Ada", admin_confirmed: true },
  ]);
});

it.each([
  ["a new member whose address no other member's login has", false, "create"],
  ["an edit of a member that was saved without a login", true, "update"],
] as const)("says nothing for %s", (_case, flag, action) => {
  const { cache } = renderCache();

  cache.writeSavedMember(
    row({ id: "m-1", email_has_login_of_other_member: flag }),
    action,
  );

  expect(notifyInfo).not.toHaveBeenCalled();
});
