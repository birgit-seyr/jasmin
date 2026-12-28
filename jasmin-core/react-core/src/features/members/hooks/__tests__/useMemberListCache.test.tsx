import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { expect, it } from "vitest";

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
