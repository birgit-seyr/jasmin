import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const lists = vi.hoisted(() => ({
  queued: [] as { id: string }[],
  declinedOrExpired: [] as { id: string }[],
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningAbosListQueryKey: (params?: unknown) => ["abos", params],
  getCommissioningDeliveryStationsDaysListQueryKey: () => ["station-days"],
  getCommissioningShareTypeVariationsListQueryKey: () => ["variations"],
  useCommissioningAbosList: (params: { on_waiting_list?: boolean }) => ({
    data: params.on_waiting_list ? lists.queued : lists.declinedOrExpired,
    isLoading: false,
  }),
}));

import { useWaitingListEntries } from "../useWaitingListEntries";

function renderEntries(queryClient = new QueryClient()) {
  return renderHook(() => useWaitingListEntries(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  lists.queued = [];
  lists.declinedOrExpired = [];
});

it("refetches the free places together with the entries", () => {
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const { result } = renderEntries(queryClient);

  result.current.invalidateData();

  const refetched = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
  expect(refetched).toContainEqual(["abos", { on_waiting_list: true }]);
  expect(refetched).toContainEqual(["station-days"]);
  expect(refetched).toContainEqual(["variations"]);
});

it("lists an entry once while both lists hold it", () => {
  lists.queued = [{ id: "a" }];
  lists.declinedOrExpired = [{ id: "a" }, { id: "b" }];
  const { result } = renderEntries();

  expect(result.current.data.map((entry) => entry.id)).toEqual(["a", "b"]);
});
